"""Small pure-vector helpers for stable hand-local diagnostic camera views."""
import math


def normalize(vector, epsilon=1e-10):
    values = tuple(float(value) for value in vector)
    if len(values) != 3:
        raise ValueError("A 3D vector must contain exactly three values")
    length = math.sqrt(sum(value * value for value in values))
    if length <= epsilon:
        raise ValueError("Cannot normalize a zero-length vector")
    return tuple(value / length for value in values)


def orthogonalize(primary, secondary, epsilon=1e-10):
    """Return unit primary and unit secondary projected off primary."""
    first = normalize(primary, epsilon)
    second_values = tuple(float(value) for value in secondary)
    if len(second_values) != 3:
        raise ValueError("A 3D vector must contain exactly three values")
    projection = sum(first[i] * second_values[i] for i in range(3))
    residual = tuple(second_values[i] - projection * first[i] for i in range(3))
    return first, normalize(residual, epsilon)
