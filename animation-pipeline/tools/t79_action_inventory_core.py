"""Pure helpers for T7.9 read-only Blender action/NLA inventory."""


def bone_name_from_path(data_path):
    """Return a pose-bone name from a Blender RNA data path, or None."""
    marker = 'pose.bones["'
    start = data_path.find(marker)
    if start < 0:
        return None
    start += len(marker)
    end = data_path.find('"]', start)
    return data_path[start:end] if end >= 0 else None


def summarize_curves(curves):
    """Summarize keyframe coverage across serialized F-curve rows.

    A pose with one keyframe per channel at the same frame is static pose data,
    not time-varying animation. Multiple channels at the same frame are
    deliberately deduplicated for the time-coverage test.
    """
    rows = list(curves or [])
    frame_values = set()
    keyframe_count = 0

    for curve in rows:
        for key in curve.get("keyframes", []) or []:
            if "frame" not in key:
                continue
            frame = round(float(key["frame"]), 5)
            frame_values.add(frame)
            keyframe_count += 1

    unique_frames = sorted(frame_values)
    frame_range = [unique_frames[0], unique_frames[-1]] if unique_frames else None

    return {
        "curve_count": len(rows),
        "keyframe_count": keyframe_count,
        "unique_key_frames": unique_frames,
        "frame_range": frame_range,
        "has_time_varying_keys": len(unique_frames) >= 2,
    }
