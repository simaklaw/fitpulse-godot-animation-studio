"""Robust statistics for local wrist cross-section profiles."""
def percentile(values, fraction):
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be in [0, 1]")
    values = sorted(float(v) for v in values)
    if not values:
        return None
    position = (len(values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    blend = position - lower
    return values[lower] * (1.0 - blend) + values[upper] * blend


def profile_summary(values):
    values = [float(v) for v in values]
    if not values:
        return {"count": 0, "p50": None, "p90": None, "p95": None, "max": None}
    return {
        "count": len(values),
        "p50": percentile(values, 0.50),
        "p90": percentile(values, 0.90),
        "p95": percentile(values, 0.95),
        "max": max(values),
    }
