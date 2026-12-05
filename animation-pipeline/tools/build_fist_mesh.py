#!/usr/bin/env python3
"""Build a closed-fist hand mesh (SDF -> marching cubes -> quadric decimation).

Build-time geometry tooling for characters that ship without finger bones
(Meshy v2: 24 joints, fused mitten hands). Produces a single watertight fist
shell in canonical hand space: +Y distal (wrist -> knuckles), +Z palm normal,
X across (thumb side negative), origin at the wrist joint centre.

No project assets are read or written here.
"""
import sys, json
import numpy as np
from skimage import measure
import pyfqmr

# ---------------------------------------------------------------- SDF helpers
def sd_capsule(p, a, b, r):
    a = np.asarray(a, float); b = np.asarray(b, float)
    pa = p - a
    ba = b - a
    h = np.clip((pa @ ba) / (ba @ ba), 0.0, 1.0)[:, None]
    return np.linalg.norm(pa - h * ba, axis=1) - r

def sd_roundbox(p, c, half, r):
    q = np.abs(p - np.asarray(c, float)) - (np.asarray(half, float) - r)
    outside = np.linalg.norm(np.maximum(q, 0.0), axis=1)
    inside = np.minimum(np.max(q, axis=1), 0.0)
    return outside + inside - r

def smin(a, b, k):
    if k <= 0:
        return np.minimum(a, b)
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1 - h) + a * h - k * h * (1 - h)

FINGERS = [
    # x centre, radius, curl scale
    (-0.0278, 0.0098, 1.00),   # index (thumb side, -X)
    (-0.0092, 0.0100, 1.06),   # middle
    ( 0.0092, 0.0098, 1.00),   # ring
    ( 0.0276, 0.0088, 0.92),   # little
]

def finger_chain(x, r, L):
    """Curled phalanx path: knuckle -> PIP -> DIP -> tip, wrapped toward the palm."""
    K  = (x, 0.0880, 0.0000)
    P1 = (x, 0.0995 * L + 0.0005, 0.0205)
    P2 = (x, 0.0885 * L, 0.0385)
    T  = (x, 0.0475 * L + 0.0040, 0.0272)
    return [(K, P1, r, r * 0.95), (P1, P2, r * 0.95, r * 0.87),
            (P2, T, r * 0.87, r * 0.74)], T

def build_sdf(p, wrist_r):
    # back of the hand / palm mass
    d = sd_roundbox(p, (0.0, 0.0455, -0.0012), (0.0462, 0.0420, 0.0192), 0.016)
    # knuckle ridge: four bumps plus a continuous bar
    d = smin(d, sd_capsule(p, (-0.0335, 0.0870, -0.0010), (0.0335, 0.0870, -0.0010), 0.0098), 0.009)
    # thenar pad (thumb side) and hypothenar pad (little-finger side)
    d = smin(d, sd_capsule(p, (-0.0345, 0.0260, 0.0125), (-0.0155, 0.0620, 0.0265), 0.0172), 0.008)
    d = smin(d, sd_capsule(p, ( 0.0345, 0.0300, 0.0085), ( 0.0240, 0.0620, 0.0205), 0.0150), 0.008)
    # wrist sleeve: elliptical tube matched to the forearm cross-section and
    # blended into the palm, so the forearm cut stays hidden inside it
    sleeve = None
    for k in range(16):
        u = k / 15.0
        yy = -0.0480 + u * 0.0700
        ax = (1.0 - u) * 0.0420 + u * 0.0345
        az = (1.0 - u) * 0.0345 + u * 0.0250
        q = np.sqrt((p[:, 0] / ax) ** 2 + ((p[:, 2] + 0.0012) / az) ** 2)
        dy = (p[:, 1] - yy) / 0.0130
        s_ = (np.sqrt(q ** 2 + dy ** 2) - 1.0) * min(ax, az, 0.014)
        sleeve = s_ if sleeve is None else np.minimum(sleeve, s_)
    d = smin(d, sleeve, 0.013)
    # four curled fingers
    fingers_union = None
    for x, r, L in FINGERS:
        segs, tip = finger_chain(x, r, L)
        fd = None
        for (a, b, ra, rb) in segs:
            seg = sd_capsule(p, a, b, 0.5 * (ra + rb))
            fd = seg if fd is None else smin(fd, seg, 0.0025)
        fd = smin(fd, np.linalg.norm(p - np.array(segs[0][0]), axis=1) - r * 1.10, 0.006)
        fingers_union = fd if fingers_union is None else smin(fingers_union, fd, 0.0015)
    d = smin(d, fingers_union, 0.0070)
    # thumb laid across the front of the curled fingers
    th = None
    for a, b, ra, rb in [
        ((-0.0380, 0.0260, 0.0125), (-0.0300, 0.0570, 0.0355), 0.0145, 0.0122),
        ((-0.0300, 0.0570, 0.0355), (-0.0080, 0.0720, 0.0490), 0.0122, 0.0108),
        ((-0.0080, 0.0720, 0.0490), ( 0.0115, 0.0700, 0.0475), 0.0108, 0.0092),
    ]:
        seg = sd_capsule(p, a, b, 0.5 * (ra + rb))
        th = seg if th is None else smin(th, seg, 0.004)
    d = smin(d, th, 0.0070)
    return d

def main():
    out = sys.argv[1] if len(sys.argv) > 1 else 'out/fist.obj'
    res = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0011
    target_faces = int(sys.argv[3]) if len(sys.argv) > 3 else 1500
    wrist_r = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0255

    lo = np.array([-0.080, -0.100, -0.050]); hi = np.array([0.080, 0.130, 0.090])
    xs = np.arange(lo[0], hi[0], res); ys = np.arange(lo[1], hi[1], res); zs = np.arange(lo[2], hi[2], res)
    G = np.stack(np.meshgrid(xs, ys, zs, indexing='ij'), -1).reshape(-1, 3)
    vol = np.empty(len(G), np.float32)
    for i in range(0, len(G), 400000):
        vol[i:i + 400000] = build_sdf(G[i:i + 400000], wrist_r)
    vol = vol.reshape(len(xs), len(ys), len(zs))

    verts, faces, normals, _ = measure.marching_cubes(vol, level=0.0, spacing=(res, res, res))
    verts = verts + lo
    print('marching cubes verts=%d faces=%d' % (len(verts), len(faces)))

    mesh = pyfqmr.Simplify()
    mid = max(6000, min(20000, target_faces * 6))
    mesh.setMesh(verts.astype(np.float64), faces.astype(np.int32))
    mesh.simplify_mesh(target_count=mid, update_rate=1, aggressiveness=6.0, max_iterations=300, verbose=False)
    v1, f1, _ = mesh.getMesh()
    mesh2 = pyfqmr.Simplify()
    mesh2.setMesh(np.asarray(v1, np.float64), np.asarray(f1, np.int32))
    mesh2.simplify_mesh(target_count=target_faces, update_rate=1, aggressiveness=4.0, max_iterations=400, verbose=False)
    v2, f2, _ = mesh2.getMesh()
    v2 = np.asarray(v2, float); f2 = np.asarray(f2, np.int64)
    print('decimated verts=%d faces=%d' % (len(v2), len(f2)))

    with open(out, 'w') as fh:
        for v in v2:
            fh.write('v %.6f %.6f %.6f\n' % tuple(v))
        for f in f2:
            fh.write('f %d %d %d\n' % (f[0] + 1, f[1] + 1, f[2] + 1))
    import trimesh
    m = trimesh.Trimesh(v2, f2, process=True)
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())
    parts = m.split(only_watertight=False)
    if len(parts) > 1:
        parts.sort(key=lambda x: -abs(x.volume))
        m = parts[0]
    if not m.is_watertight:
        trimesh.repair.fill_holes(m)
        trimesh.repair.fix_normals(m)
    v2, f2 = np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)
    print('watertight=%s components=%d faces=%d volume_cm3=%.0f extent_cm=%s' % (
        m.is_watertight, len(m.split(only_watertight=False)), len(f2),
        abs(m.volume) * 1e6, np.round(m.extents * 100, 1)))
    if not m.is_watertight or len(m.split(only_watertight=False)) != 1:
        raise SystemExit('ERROR: fist mesh is not a single watertight shell')
    print('wrote', out, 'bbox', np.round(v2.min(0), 3), np.round(v2.max(0), 3))

if __name__ == '__main__':
    main()
