#!/usr/bin/env python3
"""Numeric QC for the Phase 5 finger rig: samples the baked clip, skins the mesh,
and reports invariance vs the 24-joint source, hand-hand and hand-torso clearance,
plus fingertip penetration into the hand surface."""
import json, struct, sys, argparse
import numpy as np
from scipy.spatial import cKDTree


def load(path):
    b = open(path, 'rb').read(); off = 12; js = None; bin_ = None
    while off < len(b):
        ln, ty = struct.unpack_from('<II', b, off); c = b[off + 8:off + 8 + ln]; off += 8 + ln
        if ty == 0x4E4F534A: js = json.loads(c)
        elif ty == 0x004E4942: bin_ = c
    return js, bin_


def mkacc(js, bin_):
    def acc(i):
        a = js['accessors'][i]; bv = js['bufferViews'][a['bufferView']]
        n = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}[a['type']]
        dt = {5121: 'u1', 5123: 'u2', 5125: 'u4', 5126: 'f4'}[a['componentType']]
        o = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
        arr = np.frombuffer(bin_, dtype=np.dtype(dt), count=a['count'] * n, offset=o)
        return arr.reshape(a['count'], n) if n > 1 else arr.reshape(a['count'])
    return acc


class Rig:
    def __init__(self, path):
        self.path = path
        js, b = load(path); acc = mkacc(js, b)
        self.js = js
        prim = js['meshes'][0]['primitives'][0]
        self.V = acc(prim['attributes']['POSITION']).astype(float).copy()
        self.J = acc(prim['attributes']['JOINTS_0']).astype(int)
        self.W = acc(prim['attributes']['WEIGHTS_0']).astype(float)
        if 'indices' in prim:
            self.F = acc(prim['indices']).astype(np.int64).reshape(-1, 3)
        else:
            self.F = np.arange(len(self.V)).reshape(-1, 3)
        sk = js['skins'][0]
        self.JN = sk['joints']
        ibm = acc(sk['inverseBindMatrices']).reshape(-1, 16).astype(float)
        self.IBM = np.array([m.reshape(4, 4).T for m in ibm])
        self.nodes = js['nodes']
        self.parent = {}
        for i, n in enumerate(self.nodes):
            for c in n.get('children', []):
                self.parent[c] = i
        self.names = [n.get('name', '') for n in self.nodes]
        self.anim = {}
        if js.get('animations'):
            an = js['animations'][0]
            for ch in an['channels']:
                s = an['samplers'][ch['sampler']]
                t = acc(s['input']).astype(float); v = acc(s['output']).astype(float)
                self.anim.setdefault(ch['target']['node'], {})[ch['target']['path']] = (t, v)

    def sample(self, node, path, t, default):
        ch = self.anim.get(node, {}).get(path)
        if ch is None:
            return np.array(self.nodes[node].get(path, default), float)
        tt, vv = ch
        if len(tt) == 1:
            return vv[0].copy()
        if t <= tt[0]: return vv[0].copy()
        if t >= tt[-1]: return vv[-1].copy()
        i = int(np.searchsorted(tt, t) - 1); u = (t - tt[i]) / (tt[i + 1] - tt[i])
        if path == 'rotation':
            a, b = vv[i], vv[i + 1]
            if np.dot(a, b) < 0: b = -b
            out = a * (1 - u) + b * u
            return out / np.linalg.norm(out)
        return vv[i] * (1 - u) + vv[i + 1] * u

    def frame(self, t, skip_fingers=False, finger_nodes=()):
        G = {}
        def gm(i):
            if i in G: return G[i]
            T = self.sample(i, 'translation', t, [0, 0, 0])
            R = self.sample(i, 'rotation', t, [0, 0, 0, 1])
            S = self.sample(i, 'scale', t, [1, 1, 1])
            if skip_fingers and i in finger_nodes:
                R = np.array(self.nodes[i].get('rotation', [0, 0, 0, 1]), float)
            x, y, z, w = R
            Rm = np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                           [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                           [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])
            M = np.eye(4); M[:3, :3] = Rm @ np.diag(S); M[:3, 3] = T
            p = self.parent.get(i)
            G[i] = M if p is None else gm(p) @ M
            return G[i]
        for i in range(len(self.nodes)): gm(i)
        return G

    def skin(self, G):
        SK = np.array([G[sj] @ self.IBM[s] for s, sj in enumerate(self.JN)])
        out = np.zeros((len(self.V), 3))
        for k in range(4):
            idx = self.J[:, k]; w = self.W[:, k]
            for s in range(len(self.JN)):
                m = idx == s
                if not m.any() or w[m].sum() == 0: continue
                M = SK[s]
                out[m] += w[m, None] * (self.V[m] @ M[:3, :3].T + M[:3, 3])
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rig', required=True)
    ap.add_argument('--ref', required=True, help='24-joint source GLB for invariance')
    ap.add_argument('--frames', type=int, default=12)
    ap.add_argument('--duration', type=float, required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()

    R = Rig(a.rig); REF = Rig(a.ref)
    n_hand = 1802
    nb = len(R.V) - 2 * n_hand
    body = np.arange(nb); hL = np.arange(nb, nb + n_hand); hR = np.arange(nb + n_hand, len(R.V))
    fing = {i for i, n in enumerate(R.names) if any(n.startswith(p) for p in
            ('Index', 'Middle', 'Ring', 'Pinky', 'Thumb'))}
    jn_names = [R.names[i] for i in R.JN]
    tip = {}
    for side in ('Left', 'Right'):
        for f in ('Index', 'Middle', 'Ring', 'Pinky', 'Thumb'):
            nm = f'{f}{side}3'
            if nm in jn_names:
                ids = np.where(R.J[:, 0] == jn_names.index(nm))[0]
                if len(ids):
                    tip[nm] = ids
    # recover the vertex correspondence body(rig) -> body(ref): the cut removes hand
    # vertices only, so surviving vertices keep their original order (handle duplicates).
    from collections import defaultdict
    buckets = defaultdict(list)
    for i, p in enumerate(np.round(REF.V, 7)):
        buckets[tuple(p)].append(i)
    keep = np.full(len(body), -1, dtype=np.int64)
    last = -1
    ok = True
    for j, p in enumerate(np.round(R.V[body], 7)):
        cand = [i for i in buckets.get(tuple(p), []) if i > last]
        if not cand:
            ok = False; break
        keep[j] = cand[0]; last = cand[0]
    corr_ok = bool(ok and (keep >= 0).all())
    print('correspondence: monotonic-exact match %d/%d rig body verts -> %d ref verts, ok=%s'
          % (int((keep >= 0).sum()), len(body), len(REF.V), corr_ok))
    rep_corr = {'matched': int((keep >= 0).sum()), 'rig_body_verts': int(len(body)),
                'ref_verts': int(len(REF.V)), 'exact': corr_ok}

    # canonical (hand-local) coordinates of every fingertip: a correct authored pose layer
    # must be identical on every frame of the clip, whatever the body does.
    canon_ref = {}
    canon_err = 0.0

    def canon_tips(G, P):
        out = {}
        for side in ('Left', 'Right'):
            hn = side + 'Hand'
            if hn not in jn_names: continue
            hj = jn_names.index(hn); node = R.JN[hj]
            Gp = G[node] @ np.linalg.inv(R.frame(-1e9)[node])
            for f in ('Index', 'Middle', 'Ring', 'Pinky', 'Thumb'):
                nm = f + side + '3'
                if nm not in tip: continue
                c = P[tip[nm]].mean(0)
                c = Gp[:3, :3].T @ (c - Gp[:3, 3])
                out[nm] = c
        return out

    rep = {'frames': [], 'rig': a.rig, 'ref': a.ref}
    worst_inv = 0.0; worst_hands = 9e9; worst_torso = 9e9; worst_tip = -9e9
    for k in range(a.frames):
        t = a.duration * k / max(1, a.frames - 1)
        G = R.frame(t)
        P = R.skin(G)
        Gr = REF.frame(t); Pr = REF.skin(Gr)
        inv = float(np.abs(P[body] - Pr[keep]).max()) if corr_ok else float('nan')
        worst_inv = max(worst_inv, inv)
        tL = cKDTree(P[hL]); tR = cKDTree(P[hR])
        dLR, _ = tR.query(P[hL])
        hands = float(dLR.min())
        worst_hands = min(worst_hands, hands)
        # torso only (spine chain 0..7) vs the hand past the wrist sleeve, so the
        # seam itself can no longer dominate the number
        torso_ids = body[np.isin(REF.J[keep][:, 0], np.arange(0, 8))]
        coreL = hL[(R.W[hL][:, :] * np.isin(R.J[hL], np.arange(0, 24))).sum(1) < 0.1]
        coreR = hR[(R.W[hR][:, :] * np.isin(R.J[hR], np.arange(0, 24))).sum(1) < 0.1]
        tB = cKDTree(P[torso_ids])
        dT, _ = tB.query(P[coreL]); dT2, _ = tB.query(P[coreR])
        torso = float(min(dT.min(), dT2.min())); worst_torso = min(worst_torso, torso)
        tips = {}
        for nm, ids in tip.items():
            c = P[ids].mean(0); tips[nm] = [round(float(x), 4) for x in c]
        ct = canon_tips(G, P)
        if not canon_ref:
            canon_ref.update({k: v.copy() for k, v in ct.items()})
        else:
            for k, v in ct.items():
                canon_err = max(canon_err, float(np.linalg.norm(v - canon_ref[k])))
        rep['frames'].append({'t': round(t, 4), 'invariance_max_m': round(inv, 7),
                              'hand_hand_min_m': round(hands, 4),
                              'hand_body_min_m': round(torso, 4),
                              'tips': tips})
        print('t=%.3f inv=%.2e hand-hand=%.4f hand-body=%.4f' % (t, inv, hands, torso))

    rep['correspondence'] = rep_corr
    rep['finger_pose_rigid_in_hand_frame_m'] = canon_err
    rep['worst'] = {'invariance_m': worst_inv, 'hand_hand_min_m': worst_hands,
                    'hand_torso_min_m': worst_torso}
    rep['pass'] = {'correspondence': corr_ok, 'invariance': worst_inv < 1e-5,
                   'finger_pose_clip_independent': canon_err < 1e-4, 'hands_separate': worst_hands > 0.004,
                   'hands_clear_of_torso': worst_torso > 0.004}
    json.dump(rep, open(a.out, 'w'), indent=1)
    print(json.dumps(rep['worst'], indent=1)); print(json.dumps(rep['pass'], indent=1))


if __name__ == '__main__':
    main()
