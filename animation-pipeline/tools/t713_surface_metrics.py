"""Pure helpers for conservative per-finger surface diagnostics."""
import math


def face_belongs_to_group(vertex_weights, threshold=0.1, required_vertices=2):
    """Select a triangle only when enough corners carry meaningful group weight."""
    if len(vertex_weights) != 3:
        raise ValueError("A triangle must have exactly three vertex weights")
    if required_vertices < 1 or required_vertices > 3:
        raise ValueError("required_vertices must be between 1 and 3")
    return sum(float(weight) >= float(threshold) for weight in vertex_weights) >= required_vertices


def distance_summary(values):
    """Summarize finite, non-negative surface-distance samples in metres."""
    clean = sorted(float(value) for value in values if math.isfinite(float(value)) and float(value) >= 0.0)
    if not clean:
        return {"sample_count": 0, "minimum_m": None, "p05_m": None, "median_m": None, "maximum_m": None}
    def percentile(p):
        if len(clean) == 1:
            return clean[0]
        position = (len(clean) - 1) * p
        low = int(math.floor(position))
        high = int(math.ceil(position))
        fraction = position - low
        return clean[low] * (1.0 - fraction) + clean[high] * fraction
    return {
        "sample_count": len(clean),
        "minimum_m": clean[0],
        "p05_m": percentile(0.05),
        "median_m": percentile(0.5),
        "maximum_m": clean[-1],
    }


def aggregate_segment_weights(segment_weights):
    """Combine segment vertex weights into one conservative digit-region weight."""
    if not segment_weights:
        return []
    size = len(segment_weights[0])
    if any(len(row) != size for row in segment_weights):
        raise ValueError("All segment weight arrays must have matching lengths")
    return [max(float(row[index]) for row in segment_weights) for index in range(size)]
