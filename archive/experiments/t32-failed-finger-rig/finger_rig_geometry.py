"""Pure geometry helpers for preview-only Meshy finger-rig candidates."""
from __future__ import annotations

from math import sqrt
from typing import Iterable, Mapping, Sequence


DIGIT_CHAINS = {
    "thumb": ("thumb_01", "thumb_02", "thumb_03"),
    "index": ("index_metacarpal", "index_01", "index_02", "index_03"),
    "middle": ("middle_metacarpal", "middle_01", "middle_02", "middle_03"),
    "ring": ("ring_metacarpal", "ring_01", "ring_02", "ring_03"),
    "pinky": ("pinky_metacarpal", "pinky_01", "pinky_02", "pinky_03"),
}


def finger_bone_names(side: str) -> list[str]:
    """Return the 19 expected source-compatible bone names for one hand."""
    if side not in ("l", "r"):
        raise ValueError("side must be 'l' or 'r'")
    return [f"{stem}_{side}" for chain in DIGIT_CHAINS.values() for stem in chain]


def point_segment_distance(
    point: Sequence[float],
    start: Sequence[float],
    end: Sequence[float],
) -> tuple[float, float]:
    """Return Euclidean distance and clamped [0, 1] position on a 3D segment."""
    if len(point) != 3 or len(start) != 3 or len(end) != 3:
        raise ValueError("point and segment endpoints must be 3D")
    direction = [float(end[i]) - float(start[i]) for i in range(3)]
    denominator = sum(value * value for value in direction)
    if denominator <= 1e-12:
        distance = sqrt(sum((float(point[i]) - float(start[i])) ** 2 for i in range(3)))
        return distance, 0.0
    ratio = sum(
        (float(point[i]) - float(start[i])) * direction[i] for i in range(3)
    ) / denominator
    ratio = max(0.0, min(1.0, ratio))
    closest = [float(start[i]) + direction[i] * ratio for i in range(3)]
    distance = sqrt(sum((float(point[i]) - closest[i]) ** 2 for i in range(3)))
    return distance, ratio


def weight_for_group(assignments: Iterable[tuple[int, float]], group_index: int) -> float:
    """Return one vertex's weight for a group without probing absent group memberships."""
    for assigned_group, weight in assignments:
        if int(assigned_group) == int(group_index):
            return max(0.0, float(weight))
    return 0.0


def nearest_digit_segment(
    point: Sequence[float],
    segments: Iterable[tuple[str, str, Sequence[float], Sequence[float]]],
) -> dict | None:
    """Find the nearest (digit, bone) segment; ties retain input order."""
    best = None
    for digit, bone_name, start, end in segments:
        distance, ratio = point_segment_distance(point, start, end)
        if best is None or distance < best["distance"]:
            best = {
                "digit": digit,
                "bone": bone_name,
                "distance": distance,
                "ratio": ratio,
            }
    return best


def hand_weight_for_finger(
    hand_weight: float,
    distance: float,
    max_distance: float,
) -> float:
    """Replace the hand-bone weight only for vertices within the trusted radius."""
    weight = max(0.0, min(1.0, float(hand_weight)))
    radius = float(max_distance)
    if radius <= 0.0 or float(distance) > radius:
        return 0.0
    return weight
