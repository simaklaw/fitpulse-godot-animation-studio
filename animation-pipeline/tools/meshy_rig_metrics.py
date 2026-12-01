"""Small pure-Python measurements shared by the Meshy Blender audit and tests."""
from __future__ import annotations


def distance3(a, b):
    return sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)) ** 0.5


def summarize_weighted_points(rows):
    """Summarize (world_position, weight) rows with positive weights."""
    selected = [(tuple(float(v) for v in point), float(weight))
                for point, weight in rows if float(weight) > 1e-6]
    if not selected:
        return {
            "vertex_count": 0,
            "weight_sum": 0.0,
            "bounds_min": None,
            "bounds_max": None,
            "weighted_centroid": None,
        }
    points = [point for point, _ in selected]
    total = sum(weight for _, weight in selected)
    centroid = [
        sum(point[axis] * weight for point, weight in selected) / total
        for axis in range(3)
    ]
    return {
        "vertex_count": len(selected),
        "weight_sum": round(total, 6),
        "bounds_min": [round(min(p[i] for p in points), 6) for i in range(3)],
        "bounds_max": [round(max(p[i] for p in points), 6) for i in range(3)],
        "weighted_centroid": [round(v, 6) for v in centroid],
    }


def connected_component_membership(vertex_count, edges):
    """Return connected vertex-index groups, largest first, including isolated vertices."""
    adjacency = [[] for _ in range(vertex_count)]
    for a, b in edges:
        a, b = int(a), int(b)
        adjacency[a].append(b)
        adjacency[b].append(a)
    seen = set()
    components = []
    for start in range(vertex_count):
        if start in seen:
            continue
        queue = [start]
        seen.add(start)
        members = []
        while queue:
            vertex = queue.pop()
            members.append(vertex)
            for neighbor in adjacency[vertex]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    queue.append(neighbor)
        components.append(sorted(members))
    components.sort(key=lambda group: (-len(group), group[0] if group else -1))
    return components
