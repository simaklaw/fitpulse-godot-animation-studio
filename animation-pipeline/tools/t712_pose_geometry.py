"""Pure geometric helpers for static finger-pose comparison."""
import math


def angle_degrees(a, b):
    if len(a) != 3 or len(b) != 3:
        raise ValueError("Expected 3D vectors")
    la = math.sqrt(sum(float(x) * float(x) for x in a))
    lb = math.sqrt(sum(float(x) * float(x) for x in b))
    if la <= 1e-12 or lb <= 1e-12:
        return 0.0
    dot = sum(float(x) * float(y) for x, y in zip(a, b)) / (la * lb)
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))


def distance(a, b):
    if len(a) != 3 or len(b) != 3:
        raise ValueError("Expected 3D points")
    return math.sqrt(sum((float(x) - float(y)) ** 2 for x, y in zip(a, b)))
