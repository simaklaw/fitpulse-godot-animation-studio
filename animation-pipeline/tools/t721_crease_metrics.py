"""Pure helpers for exact crease-attribute analysis."""

def summarize(values):
    values = [float(v) for v in values]
    if not values:
        return {"count": 0, "min": None, "max": None, "mean": None, "nonzero": 0}
    return {"count": len(values), "min": min(values), "max": max(values),
            "mean": sum(values) / len(values), "nonzero": sum(abs(v) > 1e-8 for v in values)}


def pearson_correlation(xs, ys):
    xs, ys = [float(v) for v in xs], [float(v) for v in ys]
    if len(xs) != len(ys):
        raise ValueError("arrays must have equal lengths")
    if len(xs) < 2:
        return None
    mx, my = sum(xs)/len(xs), sum(ys)/len(ys)
    dx, dy = [v-mx for v in xs], [v-my for v in ys]
    sx, sy = sum(v*v for v in dx), sum(v*v for v in dy)
    if sx <= 1e-20 or sy <= 1e-20:
        return None
    return sum(dx[i]*dy[i] for i in range(len(xs))) / (sx*sy) ** 0.5
