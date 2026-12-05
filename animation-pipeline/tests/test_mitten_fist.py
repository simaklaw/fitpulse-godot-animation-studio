#!/usr/bin/env python3
"""Phase 6 self-test for the two-segment fist fold (no licensed assets).

Проверяет математику сгиба на синтетической варежке: лицензионные GLB в
репозиторий не попадают, поэтому CI проверяет свойства самого закона сгиба.
"""
from __future__ import annotations

import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))

import mitten_fist as mf  # noqa: E402

Y_K = 0.085
LEN = 0.070
ZC = 0.0


def mitten(n: int = 120):
    """Плоская варежка: полоса по Y, толщина по Z, ширина по X."""
    y = np.linspace(Y_K - 0.02, Y_K + LEN, n)
    z = np.full(n, -0.005)
    x = np.linspace(-0.04, 0.04, n)
    return np.stack([x, y, z], 1)


# углы соответствуют реальному подбору на варежке Meshy v2
TH1, TH2, R1 = 129, 74, 0.35


def fold(t1=TH1, t2=TH2, r1=R1, sz=-1.0):
    return mf.fist_local(mitten(), Y_K, LEN, t1, t2, 0.012, ZC, sz, r1)


def test_below_knuckle_untouched():
    Q = mitten()
    Qf, m = mf.fist_local(Q, Y_K, LEN, TH1, TH2, 0.012, ZC, -1.0, R1)
    below = Q[:, 1] <= Y_K
    assert np.allclose(Qf[below], Q[below]), "вершины ниже костяшек сдвинулись"
    assert m.sum() > 0


def test_no_step_at_knuckle():
    Q = mitten()
    Qf, _ = mf.fist_local(Q, Y_K, LEN, TH1, TH2, 0.012, ZC, -1.0, R1)
    step = np.linalg.norm(Qf - Q, axis=1)[Q[:, 1] <= Y_K + 0.002].max()
    assert step <= 3e-3, f"скачок на границе изгиба {step * 1e3:.2f} мм"


def test_tip_curls_back_behind_knuckles():
    Qf, _ = fold()
    tip = Qf[-1]
    retraction = Y_K - tip[1]
    assert retraction >= 0.008, f"кончик не загнут назад: {retraction * 1e3:.1f} мм"


def test_tip_lands_on_palmar_side():
    Qf, _ = fold()
    # sz=-1 -> сгиб в сторону +Z; кончик должен уйти на ладонную сторону
    assert Qf[-1][2] > Qf[0][2], "кончик ушёл на тыл кисти"


def test_thickness_is_fist_like():
    Qf, m = fold()
    thickness = Qf[m][:, 2].max() - Qf[m][:, 2].min()
    assert 0.030 <= thickness <= 0.075, f"толщина кулака {thickness * 1e3:.1f} мм"


def test_fold_is_smooth_and_finite():
    Qf, _ = fold()
    assert np.isfinite(Qf).all()
    # никаких разрывов: соседние точки остаются рядом
    step = np.linalg.norm(np.diff(Qf, axis=0), axis=1).max()
    assert step <= 0.01, f"разрыв геометрии {step * 1e3:.1f} мм"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK", name)
