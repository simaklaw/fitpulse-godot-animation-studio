"""Pure helpers for wrist transition diagnostics."""
from math import sqrt


def distance(a, b):
    if len(a) != 3 or len(b) != 3:
        raise ValueError("points must be 3D")
    return sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)))


def summarize(values):
    values = [float(v) for v in values]
    if not values:
        return {"count": 0, "min": None, "mean": None, "max": None}
    return {
        "count": len(values),
        "min": min(values),
        "mean": sum(values) / len(values),
        "max": max(values),
    }


def classify_weights(forearm, hand, fingers, threshold=0.05):
    if min(forearm, hand, fingers) < 0:
        raise ValueError("weights cannot be negative")
    return {
        "forearm_dominant": forearm >= threshold and forearm >= hand and forearm >= fingers,
        "hand_dominant": hand >= threshold and hand > forearm and hand >= fingers,
        "finger_dominant": fingers >= threshold and fingers > forearm and fingers > hand,
        "mixed_forearm_hand": forearm >= threshold and hand >= threshold,
    }
