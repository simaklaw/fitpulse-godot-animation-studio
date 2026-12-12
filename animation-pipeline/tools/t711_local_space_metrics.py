"""Pure point-cloud metrics used by T7.11 hand-local deformation proof."""
import math


def weighted_displacement_metrics(start_points, end_points, weights):
    if len(start_points) != len(end_points) or len(start_points) != len(weights):
        raise ValueError("Point and weight arrays must have matching lengths")
    distances = [
        math.sqrt(sum((float(b) - float(a)) ** 2 for a, b in zip(start, end)))
        for start, end in zip(start_points, end_points)
    ]
    total = sum(float(w) for w in weights)
    if not distances or total <= 0.0:
        return {
            "sample_count": len(distances),
            "mean_weighted_m": 0.0,
            "max_m": 0.0,
        }
    mean = sum(distance * float(weight) for distance, weight in zip(distances, weights)) / total
    return {
        "sample_count": len(distances),
        "mean_weighted_m": mean,
        "max_m": max(distances, default=0.0),
    }
