#!/usr/bin/env python3
"""UV-island-aware decimation of the Meshy rigged GLB.

The Meshy UV atlas is fragmented (~1400 islands), so naive global decimation
collapses triangles across UV seams and tears the texture. This script:
1. detects UV islands (connected triangle components joined only across
   UV-continuous edges),
2. decimates each island separately with fast-simplification
   (preserve_border=True), proportionally to its triangle count,
3. transfers UVs barycentrically within the same island only,
4. writes an .npz consumed by build_decimated_meshy_glb.py.

Result: 295334 -> ~38k tris (small islands keep a floor), clean texture.
Requires /home/ubuntu/decim-venv (numpy/scipy/fast-simplification).
"""
import argparse, json, struct, time
from collections import defaultdict
import numpy as np
from scipy.spatial import cKDTree
from fast_simplification import simplify


def load_glb_prim(path):
    raw = open(path, 'rb').read()
    ln = struct.unpack('<I', raw[12:16])[0]
    js = json.loads(raw[20:20 + ln])
    off = 20 + ln
    blen = struct.unpack('<I', raw[off:off + 4])[0]
    bin_data = raw[off + 8:off + 8 + blen]

    def acc(ai):
        a = js['accessors'][ai]
        bv = js['bufferViews'][a['bufferView']]
        o = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
        comp = {5126: 'f', 5123: 'H', 5121: 'B', 5125: 'I'}[a['componentType']]
        n = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}[a['type']]
        return np.frombuffer(bin_data, dtype=np.dtype(comp),
                             count=a['count'] * n, offset=o).reshape(a['count'], n).copy()

    prim = js['meshes'][0]['primitives'][0]
    at = prim['attributes']
    pos = acc(at['POSITION']).astype(np.float64)
    uv = acc(at['TEXCOORD_0']).astype(np.float64)
    idx = acc(prim['indices']).ravel().reshape(-1, 3).astype(np.int64)
    return pos, uv, idx


def detect_islands(pos, uv, idx):
    pk = np.round(pos * 2000).astype(np.int64)
    key2id = {}
    pid = np.empty(len(pos), dtype=np.int64)
    for i, k in enumerate(map(tuple, pk)):
        pid[i] = key2id.setdefault(k, len(key2id))
    edge_tris = defaultdict(list)
    for ti, t in enumerate(idx):
        a, b, c = (int(pid[v]) for v in t)
        for e in ((a, b), (b, c), (c, a)):
            edge_tris[tuple(sorted(e))].append(ti)
    parent = list(range(len(idx)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e, tris in edge_tris.items():
        if len(tris) < 2:
            continue
        ok = True
        for wp in e:
            vals = set()
            for ti in tris:
                for v in idx[ti]:
                    if pid[v] == wp:
                        vals.add(tuple(np.round(uv[v], 4)))
            if len(vals) > 1:
                ok = False
                break
        if ok:
            r0 = find(tris[0])
            for ti in tris[1:]:
                r = find(ti)
                if r != r0:
                    parent[r] = r0
    return np.array([find(ti) for ti in range(len(idx))])


def island_uv_transfer(lp, luv, lf, nv):
    tree = cKDTree(lp)
    _, nn = tree.query(nv, workers=-1)
    vt = defaultdict(list)
    for ti, t in enumerate(lf):
        for v in t:
            vt[int(v)].append(ti)
    tp = lp[lf]
    nuv = np.zeros((len(nv), 2))
    for i, p in enumerate(nv):
        best = None
        for ti in vt[int(nn[i])]:
            A, B, C = tp[ti]
            AB, AC, AP = B - A, C - A, p - A
            d00, d01, d11 = AB @ AB, AB @ AC, AC @ AC
            d20, d21 = AP @ AB, AP @ AC
            den = d00 * d11 - d01 * d01
            if abs(den) < 1e-14:
                continue
            vv = (d11 * d20 - d01 * d21) / den
            ww = (d00 * d21 - d01 * d20) / den
            uu = 1 - vv - ww
            dist = np.linalg.norm(p - (uu * A + vv * B + ww * C))
            if best is None or dist < best[0]:
                best = (dist, uu, vv, ww, ti)
        if best is None:
            nuv[i] = luv[nn[i]]
        else:
            _, uu, vv, ww, ti = best
            nuv[i] = uu * luv[lf[ti, 0]] + vv * luv[lf[ti, 1]] + ww * luv[lf[ti, 2]]
    return nuv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='characters/meshy/meshy_rigged.glb')
    ap.add_argument('--out', default='out/decimation/meshy_25k_island.npz')
    ap.add_argument('--target', type=int, default=25000)
    args = ap.parse_args()
    t0 = time.time()
    pos, uv, idx = load_glb_prim(args.src)
    print('in verts', pos.shape, 'tris', idx.shape)
    isl = detect_islands(pos, uv, idx)
    roots = defaultdict(list)
    for ti, r in enumerate(isl):
        roots[int(r)].append(ti)
    print('islands', len(roots))
    total = len(idx)
    out_v, out_f, out_uv = [], [], []
    for r, tris in roots.items():
        tris = np.array(tris)
        sub = idx[tris]
        verts = np.unique(sub)
        remap = {int(v): i for i, v in enumerate(verts)}
        lp, luv = pos[verts], uv[verts]
        lf = np.array([[remap[int(a)], remap[int(b)], remap[int(c)]]
                       for a, b, c in sub], dtype=np.int32)
        tgt = max(4, int(round(args.target * len(tris) / total)))
        if len(lf) <= 12 or tgt >= len(lf):
            nv, nf, nuv = lp, lf, luv
        else:
            try:
                nv, nf = simplify(lp, lf, target_count=tgt, agg=7.0,
                                  verbose=False, preserve_border=True)
            except Exception:
                nv, nf = lp, lf
            nuv = island_uv_transfer(lp, luv, lf, nv)
        out_v.append(nv)
        out_uv.append(nuv)
        out_f.append(nf)
    offs = np.cumsum([0] + [v.shape[0] for v in out_v])
    faces = np.concatenate([f + offs[i] for i, f in enumerate(out_f)]).astype(np.int64)
    verts_all = np.concatenate(out_v)
    uv_all = np.concatenate(out_uv)
    print('result verts', verts_all.shape, 'tris', faces.shape,
          'time', round(time.time() - t0, 1))
    np.savez(args.out, v=verts_all, f=faces, uv=uv_all)
    print('saved', args.out)


if __name__ == '__main__':
    main()
