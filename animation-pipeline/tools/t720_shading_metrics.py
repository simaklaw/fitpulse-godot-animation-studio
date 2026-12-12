"""Pure summary helpers for T7.20 edge and face shading metadata."""

def summarize_edge_flags(rows):
    keys = ("sharp", "seam", "bevel_weight_nonzero", "crease_nonzero")
    result = {"count": len(rows)}
    for key in keys:
        result[key] = sum(1 for row in rows if row.get(key))
    result["smooth_face_mismatch"] = sum(1 for row in rows if row.get("smooth_face_mismatch"))
    result["material_boundary"] = sum(1 for row in rows if row.get("material_boundary"))
    return result


def summarize_smooth_flags(values):
    return {"count": len(values), "smooth": sum(bool(v) for v in values),
            "flat": sum(not bool(v) for v in values)}
