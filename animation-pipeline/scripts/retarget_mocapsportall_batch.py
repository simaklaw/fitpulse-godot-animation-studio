#!/usr/bin/env python3
"""T7.2 mass retarget: unique Mocapsportall motions -> Meshy via Godot headless.

One representative FBX per unique motion (Rokoko for Pack B, Mixamo for Pack A;
UE5/iClone are duplicate rigs of the same motions and are skipped).
Writes GLB + gate report per clip into out/retarget-batch/ and a summary JSON
into animation-pipeline/reports/retarget-batch/summary.json.
Gate profiles: standing (default) / lying for supine+prone clips.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = "animation-pipeline/tools/retarget_mocapsportall_godot.gd"
TARGET_DEFAULT = "characters/meshy/meshy_rigged.glb"
MAPS = {
    "rokoko": "animation-pipeline/reports/bone_maps/meshy_map_rokoko.json",
    "mixamo": "animation-pipeline/reports/bone_maps/meshy_map_mixamo.json",
}
B = "source/mocap-sportall/pack-b-rokoko/rokoko-default"
A = "source/mocap-sportall/pack-a-mixamo"

# (slug, fbx, rig, clip filter, profile, extra args)
JOBS = [
    ("box_step_up_01", f"{B}/01_Box_Step_Up_And_Down_01.fbx", "rokoko", "clip", "stepup", []),
    ("box_step_up_02", f"{B}/02_Box_Step_Up_And_Down_02.fbx", "rokoko", "clip", "stepup", []),
    ("box_step_up_03", f"{B}/03_Box_Step_Up_And_Down_03.fbx", "rokoko", "clip", "stepup", []),
    ("box_step_up_04", f"{B}/04_Box_Step_Up_And_Down_04.fbx", "rokoko", "clip", "stepup", ["--start-sec", "6", "--end-sec", "58"]),
    ("jumping_jacks_rokoko", f"{B}/06_Jumping_Jacks.fbx", "rokoko", "clip", "standing", []),
    ("standing_jump", f"{B}/07_Standing_Jump.fbx", "rokoko", "clip", "stepup", []),
    ("calf_raise", f"{B}/14_Calf_Raise.fbx", "rokoko", "clip", "elevated", ["--start-sec", "5", "--end-sec", "40"]),
    ("barbell_upright_row", f"{B}/15_Barbell_Upright_Row.fbx", "rokoko", "clip", "isolation", ["--start-sec", "6", "--end-sec", "38"]),
    ("barbell_curl", f"{B}/16_Barbell_Curl.fbx", "rokoko", "clip", "isolation", ["--start-sec", "6", "--end-sec", "41"]),
    ("dumbbell_curl_rotation", f"{B}/17_Dumbbell_Curl_Rotation.fbx", "rokoko", "clip", "isolation", ["--start-sec", "7", "--end-sec", "45"]),
    ("dumbbell_lateral_raise", f"{B}/18_Dumbbell_Lateral_Raise.fbx", "rokoko", "clip", "isolation", ["--start-sec", "6", "--end-sec", "39"]),
    ("seated_row", f"{B}/19_Seated_Row.fbx", "rokoko", "clip", "seated", ["--start-sec", "4", "--end-sec", "43"]),
    ("pec_deck", f"{B}/20_Pec_Deck.fbx", "rokoko", "clip", "seated", ["--start-sec", "5", "--end-sec", "52"]),
    ("bench_press_lying", f"{B}/21_Bench_Press.fbx", "rokoko", "clip", "lying", ["--start-sec", "5"]),
    ("stretching_01", f"{B}/08_Stretching_01.fbx", "rokoko", "clip", "mobility", []),
    ("stretching_02", f"{B}/09_Stretching_02.fbx", "rokoko", "clip", "mobility", []),
    ("stretching_03", f"{B}/10_Stretching_03.fbx", "rokoko", "clip", "standing", []),
    ("stretching_04", f"{B}/11_Stretching_04.fbx", "rokoko", "clip", "mobility", []),
    ("air_squat", f"{A}/Air Squat.fbx", "mixamo", "mixamo_com", "standing", []),
    ("air_squat_bent_arms", f"{A}/Air Squat Bent Arms.fbx", "mixamo", "mixamo_com", "standing", []),
    ("back_squat", f"{A}/Back Squat.fbx", "mixamo", "mixamo_com", "standing", []),
    ("bicycle_crunch", f"{A}/Bicycle Crunch.fbx", "mixamo", "mixamo_com", "lying", []),
    ("situps", f"{A}/Situps.fbx", "mixamo", "mixamo_com", "lying", []),
    ("circle_crunch", f"{A}/Circle Crunch.fbx", "mixamo", "mixamo_com", "lying", []),
    ("plank_lying", f"{A}/Plank.fbx", "mixamo", "mixamo_com", "lying", []),
    ("burpee", f"{A}/Burpee.fbx", "mixamo", "mixamo_com", "burpee", []),
    ("jumping_jacks_mixamo", f"{A}/Jumping Jacks.fbx", "mixamo", "mixamo_com", "standing", []),
    ("quick_steps", f"{A}/Quick Steps.fbx", "mixamo", "mixamo_com", "standing", []),
]


def main() -> int:
    target = TARGET_DEFAULT
    out_suffix = ""
    rep_suffix = ""
    only = set()
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        if argv[i] == "--target" and i + 1 < len(argv):
            target = argv[i + 1]; i += 2
        elif argv[i] == "--out-suffix" and i + 1 < len(argv):
            out_suffix = argv[i + 1]; i += 2
        elif argv[i] == "--report-suffix" and i + 1 < len(argv):
            rep_suffix = argv[i + 1]; i += 2
        else:
            only.add(argv[i]); i += 1
    out_glb = ROOT / "out/retarget-batch"
    out_rep = ROOT / "animation-pipeline/reports/retarget-batch"
    out_glb.mkdir(parents=True, exist_ok=True)
    out_rep.mkdir(parents=True, exist_ok=True)
    summary = []
    for slug, fbx, rig, clip, profile, extra in JOBS:
        if only and slug not in only:
            continue
        args = [
            "godot", "--headless", "--path", ".", "--script", TOOL, "--",
            "--pack", f"res://{fbx}", "--anim-name", clip,
            "--target", target, "--map", MAPS[rig],
            "--profile", profile,
            "--out", f"out/retarget-batch/{slug}{out_suffix}.glb",
            "--report", f"animation-pipeline/reports/retarget-batch/{slug}{rep_suffix}.json",
            *extra,
        ]
        print(f"== {slug} ({profile})", flush=True)
        r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=600)
        rep_path = out_rep / f"{slug}{rep_suffix}.json"
        verdict, gates = "NO_REPORT", []
        if rep_path.exists():
            rep = json.loads(rep_path.read_text())
            verdict = rep.get("verdict", "?")
            gates = [g for g in rep.get("gates", []) if not g.get("pass")]
        entry = {"slug": slug, "fbx": fbx, "rig": rig, "profile": profile,
                 "verdict": verdict, "failed_gates": gates, "target": target,
                 "glb": f"out/retarget-batch/{slug}{out_suffix}.glb" if verdict == "PASS" else None}
        summary.append(entry)
        print(f"   -> {verdict} failed={[g['name'] for g in gates]}", flush=True)
        if r.returncode not in (0, 1):
            print(r.stdout[-1500:], r.stderr[-1500:], flush=True)
    (out_rep / f"summary{rep_suffix}.json").write_text(json.dumps(summary, indent=2))
    passed = sum(1 for s in summary if s["verdict"] == "PASS")
    print(f"DONE {passed}/{len(summary)} PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
