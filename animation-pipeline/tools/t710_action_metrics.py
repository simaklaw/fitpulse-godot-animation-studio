"""Pure helpers for fractional-frame animation diagnostics."""
import math


def split_frame_coordinate(value):
    value = float(value)
    whole = math.floor(value)
    return int(whole), float(round(value - whole, 7))


def summarize_value_deltas(pairs, epsilon=1e-8):
    deltas = [abs(float(end) - float(start)) for start, end in pairs]
    changed = [delta for delta in deltas if delta > float(epsilon)]
    return {
        "sample_count": len(deltas),
        "changed_count": len(changed),
        "max_abs_delta": max(deltas, default=0.0),
        "mean_abs_delta": (sum(deltas) / len(deltas)) if deltas else 0.0,
        "epsilon": float(epsilon),
    }
