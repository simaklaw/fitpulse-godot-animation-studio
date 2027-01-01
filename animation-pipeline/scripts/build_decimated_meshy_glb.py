#!/usr/bin/env python3
"""Build decimated Meshy GLB preserving skin, joints, animations, materials.

Geometry simplified externally (pyvista decimate -> npz with v/f). Skin weights,
normals, UVs, tangents transferred from nearest original vertex. Animations,
skin joints, nodes and materials copied unchanged from source GLB; only the
single primitive's attribute accessors and index accessor are replaced.

Requires: numpy, scipy (decim venv). Usage:
  decim-venv/bin/python animation-pipeline/scripts/build_decimated_meshy_glb.py \
      --src characters/meshy/meshy_rigged.glb \
      --npz out/decimation/meshy_25k.npz \
      --out out/decimation/meshy_rigged_25k.glb
"""
import argparse, copy, json, struct
import numpy as np
from scipy.spatial import cKDTree


def read_glb(path):
    raw = open(path, 'rb').read()
    assert raw[:4] == b'glTF'
    ln = struct.unpack('<I', raw[12:16])[0]
    js = json.loads(raw[20:20 + ln])
    off = 20 + ln
    blen = struct.unpack('<I', raw[off:off + 4])[0]
    bin_data = raw[off + 8:off + 8 + blen]
    return js, bin_data


def acc_data(js, bin_data, ai):
    a = js['accessors'][ai]
    bv = js['bufferViews'][a['bufferView']]
    off = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    comp = {5120: 'b', 5121: 'B', 5122: 'h', 5123: 'H', 5125: 'I', 5126: 'f'}[a['componentType']]
    ncomp = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}[a['type']]
    stride = bv.get('byteStride')
    dt = np.dtype(comp)
    if stride and stride != dt.itemsize * ncomp:
        rows = []
        for i in range(a['count']):
            rows.append(np.frombuffer(bin_data, dtype=dt, count=ncomp, offset=off + i * stride))
        return np.array(rows)
    return np.frombuffer(bin_data, dtype=dt, count=a['count'] * ncomp, offset=off).reshape(a['count'], ncomp).copy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True)
    ap.add_argument('--npz', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()

    js, bin_data = read_glb(args.src)
    assert len(js['meshes']) == 1 and len(js['meshes'][0]['primitives']) == 1, 'expected single primitive'
    prim = js['meshes'][0]['primitives'][0]
    at = prim['attributes']
    pos = acc_data(js, bin_data, at['POSITION']).astype(np.float64)
    nor = acc_data(js, bin_data, at['NORMAL']).astype(np.float64)
    uv = acc_data(js, bin_data, at['TEXCOORD_0']).astype(np.float64) if 'TEXCOORD_0' in at else None
    tan = acc_data(js, bin_data, at['TANGENT']).astype(np.float64) if 'TANGENT' in at else None
    jnt = acc_data(js, bin_data, at['JOINTS_0'])
    wgt = acc_data(js, bin_data, at['WEIGHTS_0']).astype(np.float64)
    jnt_dt = jnt.dtype

    d = np.load(args.npz)
    nv = d['v'].astype(np.float64)
    nf = d['f'].astype(np.uint32)
    print(f"src verts={len(pos)} tris={js['accessors'][prim['indices']]['count']//3} -> decim verts={len(nv)} tris={len(nf)}")

    dist, idx = cKDTree(pos).query(nv, workers=-1)
    print(f"nn dist mean={dist.mean():.5f} max={dist.max():.5f}")

    new_j = jnt[idx]
    new_w = wgt[idx]
    s = new_w.sum(axis=1, keepdims=True); s[s == 0] = 1
    new_w = new_w / s
    new_n = nor[idx]
    if 'uv' in d and d['uv'].shape[0] == len(nv):
        new_uv = d['uv'].astype(np.float64)
    else:
        new_uv = uv[idx] if uv is not None else None
    new_t = tan[idx] if tan is not None else None

    chunks, meta = [], []
    def add(b, target):
        off = sum(len(c) for c in chunks)
        pad = (4 - len(b) % 4) % 4
        chunks.append(b + b'\x00' * pad)
        meta.append((off, len(b), target))
        return len(meta) - 1

    i_pos = add(nv.astype(np.float32).tobytes(), 34962)
    i_nor = add(new_n.astype(np.float32).tobytes(), 34962)
    i_uv = add(new_uv.astype(np.float32).tobytes(), 34962) if new_uv is not None else None
    i_tan = add(new_t.astype(np.float32).tobytes(), 34962) if new_t is not None else None
    jdt, jcomp = (np.uint8, 5121) if jnt_dt == np.uint8 else (np.uint16, 5123)
    i_j = add(new_j.astype(jdt).tobytes(), 34962)
    i_w = add(new_w.astype(np.float32).tobytes(), 34962)
    i_idx = add(nf.ravel().astype(np.uint32).tobytes(), 34963)
    newbin = b''.join(chunks)

    out = copy.deepcopy(js)
    out['buffers'] = [{'byteLength': len(newbin)}]
    out['bufferViews'] = [{'buffer': 0, 'byteOffset': o, 'byteLength': l, 'target': t} for o, l, t in meta]
    def acc(count, typ, comp, bv, mn=None, mx=None):
        a = {'bufferView': bv, 'byteOffset': 0, 'componentType': comp, 'count': int(count), 'type': typ}
        if mn is not None:
            a['min'] = [float(x) for x in mn]; a['max'] = [float(x) for x in mx]
        return a
    accessors = [
        acc(len(nv), 'VEC3', 5126, i_pos, nv.min(axis=0), nv.max(axis=0)),
        acc(len(nv), 'VEC3', 5126, i_nor),
    ]
    attrs = {'POSITION': 0, 'NORMAL': 1}
    nxt = 2
    if i_uv is not None:
        accessors.append(acc(len(nv), 'VEC2', 5126, i_uv)); attrs['TEXCOORD_0'] = nxt; nxt += 1
    if i_tan is not None:
        accessors.append(acc(len(nv), 'VEC4', 5126, i_tan)); attrs['TANGENT'] = nxt; nxt += 1
    accessors.append(acc(len(nv), 'VEC4', jcomp, i_j)); attrs['JOINTS_0'] = nxt; nxt += 1
    accessors.append(acc(len(nv), 'VEC4', 5126, i_w)); attrs['WEIGHTS_0'] = nxt; nxt += 1
    accessors.append(acc(len(nf) * 3, 'SCALAR', 5125, i_idx))
    idx_accessor = len(accessors) - 1
    out['accessors'] = accessors

    # Animations and skin (inverse bind matrices) reference accessor indices >= 7
    # in the source. Re-append those accessors with their data copied into the new
    # binary so indices stay valid (remap animation/skin sampler references).
    old_acc = js['accessors']
    remap = {}
    keep = set()
    for anim in out.get('animations', []):
        for s in anim.get('samplers', []):
            keep.add(s['input']); keep.add(s['output'])
    for sk in out.get('skins', []):
        if 'inverseBindMatrices' in sk:
            keep.add(sk['inverseBindMatrices'])
    for ai in sorted(keep):
        if ai < len(accessors):
            continue
        a = old_acc[ai]
        raw = acc_data(js, bin_data, ai)
        comp = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}[a['componentType']]
        bv = add(raw.astype(comp).tobytes(), None)
        na = copy.deepcopy(a)
        na['bufferView'] = bv
        na['byteOffset'] = 0
        na.pop('byteStride', None)
        remap[ai] = len(accessors)
        accessors.append(na)
    for anim in out.get('animations', []):
        for s in anim.get('samplers', []):
            s['input'] = remap.get(s['input'], s['input'])
            s['output'] = remap.get(s['output'], s['output'])
    for sk in out.get('skins', []):
        if 'inverseBindMatrices' in sk:
            sk['inverseBindMatrices'] = remap.get(sk['inverseBindMatrices'], sk['inverseBindMatrices'])

    # Preserve embedded images (textures): append their bytes after geometry buffers.
    img_map = {}
    for ii, img in enumerate(out.get('images', [])):
        if 'bufferView' in img:
            ob = js['bufferViews'][img['bufferView']]
            raw_img = bin_data[ob.get('byteOffset', 0):ob.get('byteOffset', 0) + ob['byteLength']]
            img_map[ii] = add(raw_img, None)
    if meta:
        out['bufferViews'] = [{'buffer': 0, 'byteOffset': o, 'byteLength': l, **({'target': t} if t else {})} for o, l, t in meta]
        newbin = b''.join(chunks)
        out['buffers'] = [{'byteLength': len(newbin)}]
    for ii, bv_idx in img_map.items():
        out['images'][ii]['bufferView'] = bv_idx
    out['meshes'][0]['primitives'][0]['attributes'] = attrs
    out['meshes'][0]['primitives'][0]['indices'] = idx_accessor

    js_bytes = json.dumps(out, separators=(',', ':')).encode()
    js_bytes += b' ' * ((4 - len(js_bytes) % 4) % 4)
    newbin_p = newbin + b'\x00' * ((4 - len(newbin) % 4) % 4)
    total = 12 + 8 + len(js_bytes) + 8 + len(newbin_p)
    with open(args.out, 'wb') as f:
        f.write(struct.pack('<III', 0x46546C67, 2, total))
        f.write(struct.pack('<I4s', len(js_bytes), b'JSON')); f.write(js_bytes)
        f.write(struct.pack('<I4s', len(newbin_p), b'BIN\x00')); f.write(newbin_p)
    print(f"written {args.out} total={total} bytes ({total/1e6:.1f} MB)")


if __name__ == '__main__':
    main()
