"""Small, testable helpers for the read-only wrist topology audit."""

def classify_polygon(vertex_count):
    if vertex_count == 3:
        return "triangles"
    if vertex_count == 4:
        return "quads"
    if vertex_count > 4:
        return "ngons"
    raise ValueError("a polygon must have at least three vertices")


def classify_edge_alignment(alignment):
    """Classify abs(dot(edge_direction, forearm_axis)) in [0, 1]."""
    value = float(alignment)
    if not 0.0 <= value <= 1.0:
        raise ValueError("alignment must be in [0, 1]")
    if value >= 0.75:
        return "longitudinal"
    if value <= 0.25:
        return "transverse"
    return "oblique"


def summarize_counts(values):
    result = {"count": len(values), "triangles": 0, "quads": 0, "ngons": 0}
    for value in values:
        result[value] += 1
    return result


def summarize_edge_classes(values):
    result = {"count": len(values), "longitudinal": 0, "transverse": 0, "oblique": 0}
    for value in values:
        result[value] += 1
    return result
