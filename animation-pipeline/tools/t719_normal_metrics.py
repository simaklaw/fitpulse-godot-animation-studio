"""Pure helpers for the T7.19 wrist-normal localization report."""
import math


def angle_degrees(a, b):
    av = tuple(float(v) for v in a)
    bv = tuple(float(v) for v in b)
    if len(av) != 3 or len(bv) != 3:
        raise ValueError("normals must be 3D vectors")
    al = math.sqrt(sum(v * v for v in av))
    bl = math.sqrt(sum(v * v for v in bv))
    if al < 1e-12 or bl < 1e-12:
        raise ValueError("normal vectors must be non-zero")
    dot = sum(av[i] * bv[i] for i in range(3)) / (al * bl)
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))


def project(point, axes):
    if len(point) != 3 or len(axes) != 2:
        raise ValueError("expected a 3D point and two axis indices")
    if any(axis not in (0, 1, 2) for axis in axes) or axes[0] == axes[1]:
        raise ValueError("projection axes must be two distinct indices in [0, 2]")
    return (float(point[axes[0]]), float(point[axes[1]]))


def is_flagged(angle, threshold=35.0):
    return float(angle) >= float(threshold)
