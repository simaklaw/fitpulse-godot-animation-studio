#!/usr/bin/env python3
"""
render_exercise.py — T4.1: Render pipeline for exercise media.

Placeholder for CI where Blender + ffmpeg are available.
Generates render report and contact sheet from frame PNGs.
Actual Blender render (Workbench, film_transparent) runs in CI container.

Usage (CI):
  python3 render_exercise.py --exercise bodyweight_squat --profile male \
    --pack-glb out/retargeted.glb --out-dir out/bodyweight_squat \
    --report out/bodyweight_squat/render_report.json

Usage (local, frames only):
  python3 render_exercise.py --exercise bodyweight_squat --profile male \
    --frames-dir out/frames --out-dir out/bodyweight_squat \
    --report out/bodyweight_squat/render_report.json
"""

import argparse
import json
import os
import sys
import glob


def make_contact_sheet(frames_dir, out_path, cols=4, rows=3):
    """Create a contact sheet from frame PNGs."""
    try:
        from PIL import Image
    except ImportError:
        print("PIL not available — contact sheet skipped", file=sys.stderr)
        return False

    frames = sorted(glob.glob(os.path.join(frames_dir, "*.png")))
    if not frames:
        print("No frames for contact sheet", file=sys.stderr)
        return False

    n = min(cols * rows, len(frames))
    imgs = [Image.open(f) for f in frames[:n]]
    w, h = imgs[0].size
    sheet = Image.new("RGBA", (w * cols, h * rows), (0, 0, 0, 0))
    for i, im in enumerate(imgs):
        r, c = divmod(i, cols)
        sheet.paste(im, (c * w, r * h))
    sheet.save(out_path)
    print(f"Contact sheet: {out_path} ({n} frames)")
    return True


def main():
    parser = argparse.ArgumentParser(description="Render exercise media pipeline")
    parser.add_argument("--exercise", required=True, help="Exercise id")
    parser.add_argument("--profile", default="both", help="male | female | both")
    parser.add_argument("--pack-glb", help="Retargeted GLB (male)")
    parser.add_argument("--pack-glb-female", help="Retargeted GLB (female)")
    parser.add_argument("--frames-dir", help="Directory with rendered frame PNGs")
    parser.add_argument("--out-dir", required=True, help="Output directory")
    parser.add_argument("--report", required=True, help="Render report JSON output")
    args = parser.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)

    report = {
        "task": "T4.1-render-exercise",
        "exercise": args.exercise,
        "profile": args.profile,
        "pack_glb": args.pack_glb,
        "pack_glb_female": args.pack_glb_female,
        "frames_dir": args.frames_dir,
        "gates": [],
        "verdict": "PENDING",
    }

    # Check inputs
    pack_exists = args.pack_glb and os.path.exists(args.pack_glb)
    female_exists = args.pack_glb_female and os.path.exists(args.pack_glb_female)
    frames_dir = args.frames_dir or os.path.join(args.out_dir, "frames")
    frames_exist = os.path.isdir(frames_dir) and len(glob.glob(os.path.join(frames_dir, "*.png"))) > 0

    report["pack_glb_exists"] = pack_exists
    report["pack_glb_female_exists"] = female_exists
    report["frames_exist"] = frames_exist

    gates = [
        {
            "name": "pack_glb_male_provided",
            "pass": pack_exists,
            "value": 1 if pack_exists else 0,
            "note": "Male retargeted GLB available",
        },
    ]
    if args.profile in ("female", "both"):
        gates.append({
            "name": "pack_glb_female_provided",
            "pass": female_exists,
            "value": 1 if female_exists else 0,
            "note": "Female retargeted GLB available",
        })

    if frames_exist:
        n_frames = len(glob.glob(os.path.join(frames_dir, "*.png")))
        report["frame_count"] = n_frames
        gates.append({
            "name": "frames_available",
            "pass": n_frames >= 12,
            "value": n_frames,
            "note": f"{n_frames} frames rendered",
        })

        # Contact sheet
        sheet_path = os.path.join(args.out_dir, f"contact_sheet_{args.exercise}.png")
        if make_contact_sheet(frames_dir, sheet_path):
            report["contact_sheet"] = sheet_path

        # Poster from first frame
        first_frame = sorted(glob.glob(os.path.join(frames_dir, "*.png")))[0]
        poster_path = os.path.join(args.out_dir, f"poster_{args.exercise}.png")
        try:
            from PIL import Image
            Image.open(first_frame).save(poster_path)
            report["poster"] = poster_path
        except ImportError:
            report["poster"] = None
    else:
        gates.append({
            "name": "frames_available",
            "pass": False,
            "value": 0,
            "note": "No frames — Blender render not run locally (CI only)",
        })

    all_pass = all(g["pass"] for g in gates)
    report["gates"] = gates
    report["verdict"] = "PASS" if all_pass else "FAIL"

    with open(args.report, "w") as f:
        json.dump(report, f, indent=2)

    print(f"Render report: {args.report}")
    for g in gates:
        status = "PASS" if g["pass"] else "FAIL"
        print(f"  [{status}] {g['name']}: {g.get('note','')}")
    print(f"Verdict: {report['verdict']}")
    print("\nNOTE: Actual Blender render (Workbench, film_transparent, 30fps, transparent)")
    print("runs in CI container. This script assembles report, poster, contact sheet.")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()