#!/usr/bin/env python3
"""Read-only topology measurements for existing hand-weighted mesh regions."""
from __future__ import annotations

from math import sqrt
from statistics import median
from typing import Iterable


def _vec(value: Iterable[float], name: str) -> tuple[float, float, float]:
    result = tuple(float(v) for v in value)
    if len(result) != 3:
        raise ValueError(f"{name} must contain exactly 3 coordinates")
    return result  # type: ignore[return-value]


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _normalize(value: Iterable[float], name: str) -> tuple[float, float, float]:
    vector = _vec(value, name)
    length = sqrt(_dot(vector, vector))
    if length <= 1e-8:
        raise ValueError(f"{name} must be non-zero")
    return tuple(component / length for component in vector)  # type: ignore[return-value]


def connected_component_sizes(
    vertex_count: int,
    edges: Iterable[tuple[int, int]],
    selected_vertices: set[int],
) -> list[int]:
    """Return descending component sizes in the selected vertex subgraph."""
    if vertex_count < 0:
        raise ValueError("vertex_count must be non-negative")
    selected = {int(index) for index in selected_vertices}
    if any(index < 0 or index >= vertex_count for index in selected):
        raise ValueError("selected vertex index is outside vertex_count")
    adjacency = {index: set() for index in selected}
    for left, right in edges:
        if left in selected and right in selected:
            adjacency[left].add(right)
            adjacency[right].add(left)
    components: list[int] = []
    unseen = set(selected)
    while unseen:
        root = unseen.pop()
        stack = [root]
        size = 0
        while stack:
            current = stack.pop()
            size += 1
            neighbors = adjacency[current] & unseen
            unseen.difference_update(neighbors)
            stack.extend(neighbors)
        components.append(size)
    return sorted(components, reverse=True)


def _count_lateral_clusters(values: list[float], bins: int) -> int:
    """Count separated lateral bands using local projected-coordinate gaps."""
    unique_values = sorted({round(value, 8) for value in values})
    if len(unique_values) < 2:
        return 1
    gaps = [
        right - left
        for left, right in zip(unique_values, unique_values[1:])
        if right - left > 1e-8
    ]
    if not gaps:
        return 1
    typical_gap = median(gaps)
    span = unique_values[-1] - unique_values[0]
    separation_threshold = max(typical_gap * 2.5, span / bins * 1.5)
    return 1 + sum(gap > separation_threshold for gap in gaps)


def cross_section_run_counts(
    points: Iterable[Iterable[float]],
    longitudinal_axis: Iterable[float],
    lateral_axis: Iterable[float],
    fractions: Iterable[float] = (0.70, 0.80, 0.90),
    bins: int = 80,
    min_occupancy: int = 1,
) -> list[int]:
    """Estimate separated lateral bands at distal longitudinal slices.

    This is a geometric diagnostic, not a finger recognizer. If a requested
    slice has too few samples, the nearest sampled longitudinal plane is used
    in full; selecting an arbitrary subset would bias sparse meshes.
    """
    cloud = [_vec(point, "point") for point in points]
    if len(cloud) < 3:
        raise ValueError("at least 3 points are required")
    if bins < 2 or min_occupancy < 1:
        raise ValueError("bins must be >= 2 and min_occupancy must be >= 1")
    forward = _normalize(longitudinal_axis, "longitudinal_axis")
    lateral = _normalize(lateral_axis, "lateral_axis")
    if abs(_dot(forward, lateral)) > 1e-4:
        raise ValueError("longitudinal_axis and lateral_axis must be perpendicular")

    longitudinal = [_dot(point, forward) for point in cloud]
    lateral_values = [_dot(point, lateral) for point in cloud]
    low_x, high_x = min(longitudinal), max(longitudinal)
    span_x = high_x - low_x
    if span_x <= 1e-8:
        raise ValueError("point cloud must have non-zero longitudinal span")

    counts: list[int] = []
    for fraction in fractions:
        if not 0.0 <= float(fraction) <= 1.0:
            raise ValueError("slice fractions must be between 0 and 1")
        target = low_x + span_x * float(fraction)
        tolerance = max(span_x * 0.08, 1e-8)
        slice_values = [
            y for x, y in zip(longitudinal, lateral_values)
            if abs(x - target) <= tolerance
        ]
        if len(slice_values) < 2:
            nearest_distance = min(abs(x - target) for x in longitudinal)
            nearest_tolerance = max(1e-8, span_x * 1e-6)
            slice_values = [
                y for x, y in zip(longitudinal, lateral_values)
                if abs(abs(x - target) - nearest_distance) <= nearest_tolerance
            ]
        counts.append(_count_lateral_clusters(slice_values, bins))
    return counts
