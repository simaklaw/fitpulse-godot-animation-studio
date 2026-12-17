#!/usr/bin/env python3
"""Pure-Python placement helpers for the Meshy finger-rig sandbox.

The functions operate on 3D tuples so they can be unit-tested without Blender.
They do not edit assets, meshes, weights, or armatures.
"""
from __future__ import annotations

from math import sqrt
from typing import Iterable

Vec3 = tuple[float, float, float]


def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a: Vec3, value: float) -> Vec3:
    return (a[0] * value, a[1] * value, a[2] * value)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _length(a: Vec3) -> float:
    return sqrt(_dot(a, a))


def _normalize(a: Vec3, label: str) -> Vec3:
    length = _length(a)
    if length <= 1e-8:
        raise ValueError(f"{label} must be non-zero")
    return _mul(a, 1.0 / length)


def _as_vec3(value: Iterable[float], label: str) -> Vec3:
    items = tuple(float(v) for v in value)
    if len(items) != 3:
        raise ValueError(f"{label} must contain exactly 3 coordinates")
    return items  # type: ignore[return-value]


def estimate_projected_width(points: Iterable[Iterable[float]], spread_axis: Iterable[float], fallback: float) -> tuple[float, str]:
    """Estimate hand breadth from vertices selected by the hand weight group."""
    axis = _normalize(_as_vec3(spread_axis, "spread_axis"), "spread_axis")
    projections = [_dot(_as_vec3(point, "point"), axis) for point in points]
    if len(projections) < 8:
        return max(float(fallback), 1e-4), "bone_proportion_fallback_insufficient_hand_vertices"
    width = max(projections) - min(projections)
    if width <= 1e-5:
        return max(float(fallback), 1e-4), "bone_proportion_fallback_degenerate_hand_vertices"
    return width, "hand_vertex_group_projection"


def build_digit_chains(
    hand_head: Iterable[float],
    hand_tail: Iterable[float],
    body_up: Iterable[float],
    hand_width: float,
) -> dict:
    """Return 5×3 phalanx chains in armature-local coordinates.

    The hand bone head→tail axis supplies distal direction. Body-up supplies the
    anatomical frame; no global Blender axis or whole-body bounding box is used.
    Placements are approximate starting landmarks, not production-approved data.
    """
    head = _as_vec3(hand_head, "hand_head")
    tail = _as_vec3(hand_tail, "hand_tail")
    up_raw = _normalize(_as_vec3(body_up, "body_up"), "body_up")
    hand_vector = _sub(tail, head)
    hand_length = _length(hand_vector)
    if hand_length <= 1e-5:
        raise ValueError("hand bone length must be greater than 0.00001")
    forward = _normalize(hand_vector, "hand axis")
    up_projected = _sub(up_raw, _mul(forward, _dot(up_raw, forward)))
    up = _normalize(up_projected, "body-up perpendicular to hand axis")
    spread = _normalize(_cross(up, forward), "palm-width axis")

    width = max(float(hand_width), hand_length * 0.30, 1e-4)
    finger_length = hand_length * 0.58
    specs = [
        ("Index", 0.25, 0.08),
        ("Middle", 0.08, 0.025),
        ("Ring", -0.10, -0.025),
        ("Little", -0.29, -0.09),
    ]
    result: dict[str, dict] = {}
    palm_anchor = _sub(tail, _mul(forward, hand_length * 0.04))

    for name, lateral, fan in specs:
        root = _add(palm_anchor, _mul(spread, lateral * width))
        direction = _normalize(_add(forward, _mul(spread, fan)), f"{name} direction")
        total = finger_length * (0.93 if name == "Little" else 1.0)
        points = [
            root,
            _add(root, _mul(direction, total * 0.36)),
            _add(root, _mul(direction, total * 0.70)),
            _add(root, _mul(direction, total)),
        ]
        result[name] = {"points": points, "length": total}

    thumb_root = _add(
        _add(palm_anchor, _mul(spread, width * 0.48)),
        _mul(up, -width * 0.10),
    )
    thumb_direction = _normalize(
        _add(_add(_mul(forward, 0.70), _mul(spread, 0.55)), _mul(up, -0.10)),
        "Thumb direction",
    )
    thumb_length = finger_length * 0.76
    result["Thumb"] = {
        "points": [
            thumb_root,
            _add(thumb_root, _mul(thumb_direction, thumb_length * 0.34)),
            _add(thumb_root, _mul(thumb_direction, thumb_length * 0.68)),
            _add(thumb_root, _mul(thumb_direction, thumb_length)),
        ],
        "length": thumb_length,
    }

    return {
        "forward": forward,
        "up": up,
        "spread": spread,
        "hand_length": hand_length,
        "hand_width": width,
        "digits": result,
        "placement_is_approximate": True,
    }
