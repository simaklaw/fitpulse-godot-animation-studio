"""Тесты инспектора кисти на синтетике: гребёнка из 5 «пальцев» против варежки."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

try:  # в общем workflow каталога numpy/scipy не ставятся — тогда тесты честно пропускаются
    import numpy as np

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import inspect_hand_mesh as ihm  # noqa: E402
except ImportError as exc:  # pragma: no cover
    raise unittest.SkipTest(f"numpy/scipy/PIL not installed: {exc}")


def box(cx, cy, cz, sx, sy, sz):
    h = np.array([sx, sy, sz]) / 2
    V = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float) * h + [cx, cy, cz]
    F = np.array(
        [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]]
    )
    return V, F


def merge(parts):
    V, F, off = [], [], 0
    for v, f in parts:
        V.append(v)
        F.append(f + off)
        off += len(v)
    return np.vstack(V), np.vstack(F)


def comb(n_fingers=5):
    parts = [box(0, 0, 0, 1.0, 1.0, 0.2)]  # ладонь вдоль +y выше
    xs = np.linspace(-0.4, 0.4, n_fingers)
    for x in xs:
        parts.append(box(x, 0.5 + 0.5, 0, 0.1, 1.0, 0.1))  # пальцы к +y с зазорами
    return merge(parts)


def run(V, F):
    Pw, inv, Fw = ihm.weld(V, F, 1e-7)
    nc, lab = ihm.components(Fw, len(Pw))
    axis = np.array([0.0, 1.0, 0.0])
    sec = ihm.analyse_sections(Pw, Fw, axis, steps=60)
    return nc, sec


def sheet(mask_fn, nx=80, ny=100, x0=-1.0, x1=1.0, y0=0.0, y1=2.0):
    """Плоский связный лист по маске — упрощённая «кисть» для проверки подсчёта пальцев."""
    xs = np.linspace(x0, x1, nx)
    ys = np.linspace(y0, y1, ny)
    idx = -np.ones((ny, nx), int)
    V = []
    for j in range(ny):
        for i in range(nx):
            if mask_fn(xs[i], ys[j]):
                idx[j, i] = len(V)
                V.append([xs[i], ys[j], 0.0])
    F = []
    for j in range(ny - 1):
        for i in range(nx - 1):
            a, b, c, d = idx[j, i], idx[j, i + 1], idx[j + 1, i], idx[j + 1, i + 1]
            if min(a, b, c, d) >= 0:
                F += [[a, b, d], [a, d, c]]
    return np.array(V), np.array(F)


def hand_mask(x, y):
    if y < 1.0:  # предплечье + ладонь
        return abs(x) < 0.6 if y > 0.3 else abs(x) < 0.4
    for cx, top in ((-0.5, 1.7), (-0.25, 1.9), (0.0, 2.0), (0.25, 1.9)):  # 4 пальца
        if abs(x - cx) < 0.09 and y < top:
            return True
    if y < 1.15 and abs(x) < 0.6:
        return True
    # большой палец: торчит вбок, короче
    return 0.6 <= x <= 0.95 and abs(y - (0.5 + (x - 0.6) * 2.0)) < 0.09


def mitten_mask(x, y):
    if y < 1.5:
        return abs(x) < 0.6
    return abs(x) < 0.5 and y < 2.0 - 0.8 * abs(x)



class InspectHandMeshTests(unittest.TestCase):
    def test_comb_has_five_lobes_and_gap(self):
        V, F = comb(5)
        nc, sec = run(V, F)
        self.assertEqual(sec["max_lobes"], 5)
        self.assertEqual(sec["fingers_end"], "+axis")
        self.assertEqual(ihm.verdict_from_sections(sec), "FINGERS-SEPARATED")
        # зазор между соседними «пальцами»: шаг 0.2 минус ширина 0.1 = 0.1
        self.assertLess(abs(sec["min_gap_at_best"] - 0.1), 0.02)

    def test_single_box_is_mitten(self):
        V, F = box(0, 0, 0, 1, 2, 0.3)
        nc, sec = run(V, F)
        self.assertEqual(nc, 1)
        self.assertEqual(sec["max_lobes"], 1)
        self.assertEqual(ihm.verdict_from_sections(sec), "MITTEN")

    def test_edge_use_closed_box(self):
        V, F = box(0, 0, 0, 1, 1, 1)
        Pw, inv, Fw = ihm.weld(V, F, 1e-7)
        e = ihm.edge_use(Fw)
        self.assertEqual((e["boundary_edges"], e["nonmanifold_edges"]), (0, 0))

    def test_spatial_weight_crop_includes_unweighted_fingers(self):
        # Only the wrist/palm anchor is assigned to LeftHand. Finger vertices are
        # deliberately weighted to ForeArm; the spatial crop must still include them.
        V, F = sheet(hand_mask)
        J = np.zeros((len(V), 4), dtype=np.int64)
        W = np.zeros((len(V), 4), dtype=np.float64)
        anchor = (V[:, 1] <= 1.0) & (np.abs(V[:, 0]) <= 0.6)
        J[:, 0] = 0  # ForeArm
        W[:, 0] = 1.0
        J[anchor, 0] = 1  # LeftHand
        face_mask, meta = ihm.spatial_crop_face_mask(
            V, F, J, W, ["ForeArm", "LeftHand"], "LeftHand",
            weight_threshold=0.05, padding_ratio=1.0,
        )
        self.assertEqual(meta["mode"], "spatial_crop_from_hand_weight_anchor")
        self.assertLess(meta["anchor_vertices"], len(V))
        self.assertGreater(int(face_mask.sum()), 0)
        Fcrop = F[face_mask]
        Pw, inv, Fw = ihm.weld(V, Fcrop, 1e-7)
        keep = np.unique(Fw)
        remap = -np.ones(len(Pw), dtype=np.int64)
        remap[keep] = np.arange(len(keep))
        Pw, Fw = Pw[keep], remap[Fw]
        sec = ihm.analyse_sections(Pw, Fw, np.array([0.0, 1.0, 0.0]), steps=120)
        digits = ihm.digit_branches(Pw, Fw, np.array([0.0, 1.0, 0.0]), sec["fingers_end"])
        self.assertEqual(digits["max_digits"], 5)

    def test_sections_respect_explicit_finger_end_direction(self):
        V, F = sheet(hand_mask)
        Pw, inv, Fw = ihm.weld(V, F, 1e-7)
        sec = ihm.analyse_sections(
            Pw, Fw, np.array([0.0, 1.0, 0.0]),
            steps=120, fingers_end_override="+axis",
        )
        self.assertEqual(sec["fingers_end"], "+axis")
        self.assertGreaterEqual(sec["max_lobes"], 4)

    def test_digit_count_five_with_short_side_thumb(self):
        V, F = sheet(hand_mask)
        Pw, inv, Fw = ihm.weld(V, F, 1e-7)
        d = ihm.digit_branches(Pw, Fw, np.array([0.0, 1.0, 0.0]), "+axis")
        self.assertEqual(d["max_digits"], 5)

    def test_digit_count_mitten(self):
        V, F = sheet(mitten_mask)
        Pw, inv, Fw = ihm.weld(V, F, 1e-7)
        d = ihm.digit_branches(Pw, Fw, np.array([0.0, 1.0, 0.0]), "+axis")
        self.assertEqual(d["max_digits"], 1)



if __name__ == "__main__":
    unittest.main()
