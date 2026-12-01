"""Non-destructive forearm shape profile for Meshy preview candidates."""

# t is normalized from elbow (0) to wrist (1). The source-vs-target audit
# found the largest proportional deficit in proximal and distal zones, while
# the middle zone was already close. Values are intentionally preview-only.
_PROFILE = (
    (0.00, 0.00),
    (0.08, 0.00),
    (0.16, 0.85),
    (0.28, 1.00),
    (0.40, 0.25),
    (0.60, 0.25),
    (0.72, 0.75),
    (0.86, 1.00),
    (0.94, 0.65),
    (0.99, 0.00),
    (1.00, 0.00),
)


def forearm_profile(t: float) -> float:
    """Return a smooth 0..1 radial-expansion profile along elbow-to-wrist."""
    t = max(0.0, min(1.0, float(t)))
    for index in range(len(_PROFILE) - 1):
        left_t, left_value = _PROFILE[index]
        right_t, right_value = _PROFILE[index + 1]
        if t <= right_t:
            span = right_t - left_t
            u = 0.0 if span <= 0.0 else (t - left_t) / span
            eased = u * u * (3.0 - 2.0 * u)
            return left_value + (right_value - left_value) * eased
    return 0.0


def expansion_factor(t: float, forearm_weight: float, peak_expansion: float = 0.18) -> float:
    """Scale radial distance; preserve unweighted vertices and cap skin weights."""
    weight = max(0.0, min(1.0, float(forearm_weight)))
    return 1.0 + max(0.0, float(peak_expansion)) * forearm_profile(t) * weight
