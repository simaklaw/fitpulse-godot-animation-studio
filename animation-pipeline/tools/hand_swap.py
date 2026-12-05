#!/usr/bin/env python3
"""Replace fused mitten hands with authored closed-fist geometry.

Meshy v2 ships 24 joints with no finger bones, so a fist cannot be made by
rotating bones. This tool cuts the hand region out of the skinned mesh and
seats a watertight fist shell (see build_fist_mesh.py) rigidly weighted to the
existing hand joint. Bind pose and every other vertex are left untouched.
"""
import sys, json, struct
import numpy as np

CT = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}

def read_glb(path):
    b = open(path, 'rb').read()
    jl, = struct.unpack('<I', b[12:16]); j = json.loads(b[20:20 + jl])
    off = 20 + jl
    bl, = struct.unpack('<I', b[off:off + 4])
    return j, b[off + 8: off + 8 + bl]

def read_acc(j, bin_, i):
    a = j['accessors'][i]; bv = j['bufferViews'][a['bufferView']]
    fmt, sz = CT[a['componentType']]; n = NC[a['type']]
    start = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    stride = bv.get('byteStride') or sz * n
    out = np.zeros((a['count'], n), dtype=np.float64)
    for k in range(a['count']):
        o = start + k * stride
        out[k] = struct.unpack_from('<' + fmt * n, bin_, o)
    return out, a['componentType'], a['type']

def load_obj(path):
    V = []; F = []
    for ln in open(path):
        if ln.startswith('v '): V.append([float(x) for x in ln.split()[1:4]])
        elif ln.startswith('f '):
            F.append([int(t.split('/')[0]) - 1 for t in ln.split()[1:4]])
    return np.array(V, float), np.array(F, np.int64)

def main():
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    src = a['--target']; out = a['--out']
    fist_obj = a['--fist']; report_path = a.get('--report')
    palm_sign = float(a.get('--palm-sign', '1'))
    scale_hint = float(a.get('--scale', '1.0'))
    cut_t = float(a.get('--cut', '-0.031'))

    j, bin_ = read_glb(src)
    prim = j['meshes'][0]['primitives'][0]
    P, _, _ = read_acc(j, bin_, prim['attributes']['POSITION'])
    Nn, _, _ = read_acc(j, bin_, prim['attributes']['NORMAL'])
    UV, _, _ = read_acc(j, bin_, prim['attributes']['TEXCOORD_0'])
    J, _, _ = read_acc(j, bin_, prim['attributes']['JOINTS_0'])
    Wt, _, _ = read_acc(j, bin_, prim['attributes']['WEIGHTS_0'])
    IDX, _, _ = read_acc(j, bin_, prim['indices'])
    IDX = IDX.astype(np.int64).ravel()
    skin = j['skins'][0]; joints = skin['joints']
    node_index = {n['name']: joints.index(i) for i, n in enumerate(j['nodes']) if i in joints}

    # rest (bind) origin of each joint in mesh space: node local * parents
    parent = {}
    for i, n in enumerate(j['nodes']):
        for c in n.get('children', []): parent[c] = i
    def world(i):
        M = np.eye(4)
        while True:
            n = j['nodes'][i]
            L = np.eye(4)
            if 'matrix' in n: L = np.array(n['matrix']).reshape(4, 4).T
            else:
                t = n.get('translation', [0, 0, 0]); r = n.get('rotation', [0, 0, 0, 1]); s = n.get('scale', [1, 1, 1])
                x, y, z, w = r
                R = np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                              [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                              [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])
                L[:3, :3] = R @ np.diag(s); L[:3, 3] = t
            M = L @ M
            if i not in parent: break
            i = parent[i]
        return M

    dom = np.array([J[i][np.argmax(Wt[i])] for i in range(len(P))]).astype(int)
    Vf, Ff = load_obj(fist_obj)
    info = {'joints': len(joints), 'finger_bones': [], 'removed_tris': 0, 'added_tris': 0, 'hands': {}}

    # pass 1: per-hand frame, cut mask and fist placement
    placements = []
    keep_total = np.ones(len(P), bool)
    for side, hand_name, fore_name in (('L', 'LeftHand', 'LeftForeArm'), ('R', 'RightHand', 'RightForeArm')):
        hidx = [i for i in joints if j['nodes'][i]['name'] == hand_name][0]
        fidx = [i for i in joints if j['nodes'][i]['name'] == fore_name][0]
        dom_idx = joints.index(hidx)
        fore_dom = joints.index(fidx)
        Wm = world(hidx)[:3, 3]
        hand_pts = P[dom == dom_idx]
        fore_pts = P[dom == fore_dom]
        D = hand_pts.mean(0) - Wm; D /= np.linalg.norm(D)
        rel = hand_pts - Wm
        tmp = np.array([1.0, 0, 0]) if abs(D[0]) < 0.9 else np.array([0, 1.0, 0])
        e1 = np.cross(D, tmp); e1 /= np.linalg.norm(e1); e2 = np.cross(D, e1)
        q = np.stack([rel @ e1, rel @ e2], 1)
        w_, v_ = np.linalg.eigh(np.cov(q.T))
        thin = v_[:, np.argsort(w_)[0]]
        Nax = thin[0] * e1 + thin[1] * e2; Nax /= np.linalg.norm(Nax); Nax *= palm_sign
        Ax = np.cross(D, Nax); Ax /= np.linalg.norm(Ax)
        axis_rel = fore_pts - Wm
        prof = {}
        for sfx in (-0.01, -0.03, -0.05):
            d = (axis_rel @ D) - sfx
            perp = axis_rel - np.outer(axis_rel @ D, D)
            sel = (np.abs(d) < 0.007) & (np.linalg.norm(perp, axis=1) < 0.09)
            if sel.sum() > 8:
                prof[sfx] = float(np.percentile(np.linalg.norm(perp[sel], axis=1), 88))
        distal = float(np.percentile((hand_pts - Wm) @ D, 97.5))
        sc = scale_hint * (distal / 0.1560)
        axis_t = (P - Wm) @ D
        near = np.isin(dom, [dom_idx, fore_dom])
        remove_v = near & (axis_t > cut_t)
        keep_total &= ~remove_v
        info['hands'][side] = {'cut_t': cut_t, 'wrist': Wm.tolist(), 'distal_dir': D.tolist(),
                               'palm_normal': Nax.tolist(), 'across': Ax.tolist(),
                               'mitten_distal_len': distal, 'scale': sc,
                               'forearm_radius': {str(k): v for k, v in prof.items()}}
        placements.append((side, hand_name, fore_name, Wm, D, Nax, Ax, sc, dom_idx, hidx, fidx))

    # body surface, cut once
    tri_keep = keep_total[IDX.reshape(-1, 3)].all(1)
    info['removed_tris'] = int((~tri_keep).sum())
    remap = -np.ones(len(P), int); remap[keep_total] = np.arange(keep_total.sum())
    body_F = remap[IDX.reshape(-1, 3)[tri_keep]]
    V_out = [P[keep_total]]; N_out = [Nn[keep_total]]; UV_out = [UV[keep_total]]
    J_out = [J[keep_total]]; W_out = [Wt[keep_total]]; F_out = [body_F]
    vcount = int(keep_total.sum())

    fist_parts = {}
    # pass 2: append the fist shells
    for (side, hand_name, fore_name, Wm, D, Nax, Ax, sc, dom_idx, hidx, fidx) in placements:
        fv = Vf.copy()
        if side == 'L':
            fv = fv.copy(); fv[:, 0] *= -1
        base = np.array([Ax, D, Nax]).T
        fv_world = Wm + (base @ fv.T).T * sc
        Ff_use = Ff[:, ::-1] if side == 'L' else Ff
        fn = np.zeros_like(fv_world)
        tri = fv_world[Ff_use]
        tn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        for k in range(3):
            np.add.at(fn, Ff_use[:, k], tn)
        fn /= (np.linalg.norm(fn, axis=1)[:, None] + 1e-12)
        if side == 'L':
            fn = -fn  # keep normals outward after the mirror
        palm_c = Wm + D * (0.0700 * sc)
        hand_ids = np.where(dom == dom_idx)[0]
        nearest = int(hand_ids[np.argmin(np.linalg.norm(P[hand_ids] - palm_c, axis=1))])
        uv_src = UV[nearest]
        bind = joints.index(hidx); fbind = joints.index(fidx)
        tt = (fv_world - Wm) @ D
        wh = np.clip((tt + 0.0200) / 0.0300, 0.0, 1.0)
        w4 = np.stack([wh, 1.0 - wh, np.zeros_like(wh), np.zeros_like(wh)], 1)
        j4 = np.zeros((len(fv_world), 4), int); j4[:, 0] = bind; j4[:, 1] = fbind
        V_out.append(fv_world); N_out.append(fn)
        UV_out.append(np.repeat(uv_src[None, :], len(fv_world), 0))
        J_out.append(j4.astype(float)); W_out.append(w4)
        F_out.append(Ff_use + vcount)
        vcount += len(fv_world)
        fist_parts[side] = (fv_world, Ff_use)
        info['added_tris'] += len(Ff_use)
        info['hands'][side]['uv_sample'] = uv_src.tolist()

    V2 = np.concatenate(V_out); N2 = np.concatenate(N_out); UV2 = np.concatenate(UV_out)
    J2 = np.concatenate(J_out).astype(np.uint8); W2 = np.concatenate(W_out)
    F2 = np.concatenate(F_out).astype(np.uint32)
    nv = len(V2)
    info['verts'] = {'before': int(len(P)), 'after': int(nv)}
    info['tris'] = {'before': int(len(IDX) // 3), 'after': int(len(F2))}

    # ---- write glb
    def acc_arr(data, ctype, atype, target=None):
        return data, ctype, atype, target
    bin_out = bytearray(bin_)
    bvs = list(j['bufferViews']); accs = list(j['accessors'])
    DT = {5126: np.float32, 5121: np.uint8, 5125: np.uint32, 5123: np.uint16}
    def add(data, ctype, atype, target=None, minmax=False):
        nonlocal bin_out
        data = np.ascontiguousarray(data, dtype=DT[ctype])
        while len(bin_out) % 4: bin_out.append(0)
        off = len(bin_out)
        raw = data.tobytes()
        bin_out.extend(raw)
        while len(bin_out) % 4: bin_out.append(0)
        bv = {'buffer': 0, 'byteOffset': off, 'byteLength': len(raw)}
        if target: bv['target'] = target
        bvs.append(bv)
        ac = {'bufferView': len(bvs) - 1, 'componentType': ctype, 'count': int(len(data)), 'type': atype}
        if minmax:
            ac['min'] = np.asarray(data.min(0), np.float32).tolist()
            ac['max'] = np.asarray(data.max(0), np.float32).tolist()
        accs.append(ac)
        return len(accs) - 1
    i_pos = add(V2, 5126, 'VEC3', 34962, True)
    i_nrm = add(N2, 5126, 'VEC3', 34962)
    i_uv = add(UV2, 5126, 'VEC2', 34962)
    i_tan = add(np.hstack([np.cross(np.array([0, 1, 0.0]), N2), np.ones((nv, 1))]).astype(np.float32), 5126, 'VEC4', 34962)
    i_j = add(J2, 5121, 'VEC4', 34962)
    i_w = add(W2.astype(np.float32), 5126, 'VEC4', 34962)
    i_idx = add(F2.ravel(), 5125, 'SCALAR', 34963)

    j['bufferViews'] = bvs; j['accessors'] = accs
    prim['attributes'] = {'POSITION': i_pos, 'NORMAL': i_nrm, 'TANGENT': i_tan,
                          'TEXCOORD_0': i_uv, 'JOINTS_0': i_j, 'WEIGHTS_0': i_w}
    prim['indices'] = i_idx
    j['buffers'] = [{'byteLength': len(bin_out)}]
    js = json.dumps(j, separators=(',', ':')).encode()
    while len(js) % 4: js += b' '
    while len(bin_out) % 4: bin_out.append(0)
    total = 12 + 8 + len(js) + 8 + len(bin_out)
    with open(out, 'wb') as fh:
        fh.write(struct.pack('<III', 0x46546C67, 2, total))
        fh.write(struct.pack('<II', len(js), 0x4E4F534A)); fh.write(js)
        fh.write(struct.pack('<II', len(bin_out), 0x004E4942)); fh.write(bytes(bin_out))
    print('wrote %s verts=%d tris=%d removed=%d added=%d' % (out, nv, len(F2), info['removed_tris'], info['added_tris']))
    for s, d in info['hands'].items():
        print(s, 'wrist', np.round(d['wrist'], 3), 'D', np.round(d['distal_dir'], 3),
              'N', np.round(d['palm_normal'], 3), 'len %.3f scale %.3f' % (d['mitten_distal_len'], d['scale']),
              'fore_r', {k: round(vv, 3) for k, vv in d['forearm_radius'].items()})

    # SEAM GATE (hard): every body vertex that survives the cut has to sit inside
    # its fist sleeve. Otherwise the forearm stump is visible through the new hand.
    import trimesh  # optional dependency used only by the seam gate
    body_count = int(keep_total.sum())
    body_dom = dom[keep_total]  # dominant joint node index per surviving body vertex
    gate_failures = []
    for side, hand_name, fore_name in (('L', 'LeftHand', 'LeftForeArm'), ('R', 'RightHand', 'RightForeArm')):
        if side not in fist_parts:
            continue
        d = info['hands'][side]
        Wm = np.array(d['wrist']); D = np.array(d['distal_dir'])
        fore_dom = joints.index([i for i in joints if j['nodes'][i]['name'] == fore_name][0])  # skin joint index
        body_pts = V2[:body_count]
        axis_t = (body_pts - Wm) @ D
        mask = (body_dom == fore_dom) & (axis_t > cut_t - 0.006)
        pts = body_pts[mask]
        fv_world, ff = fist_parts[side]
        entry = {'body_vertices_near_cut': int(len(pts)), 'checked': True}
        if len(pts) == 0:
            entry.update({'inside_fist': 0, 'outside_fist': 0, 'pass': True})
        else:
            mesh = trimesh.Trimesh(fv_world, ff, process=True)
            inside = mesh.contains(pts)
            outside = int((~inside).sum())
            entry.update({'inside_fist': int(inside.sum()), 'outside_fist': outside, 'pass': outside == 0})
            print('seam gate %s: %d/%d body vertices near the cut are inside the fist'
                  % (side, int(inside.sum()), len(pts)))
            if outside:
                gate_failures.append(side)
        info['hands'][side]['seam_gate'] = entry
    info['seam_gate_pass'] = not gate_failures
    if gate_failures:
        print('SEAM GATE FAILED for %s' % ','.join(gate_failures))
    if report_path:
        json.dump(info, open(report_path, 'w'), indent=1)
    if gate_failures:
        raise SystemExit(1)

if __name__ == '__main__':
    main()
