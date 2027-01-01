#!/usr/bin/env python3
"""T7.2 — Автопроверка совместимости Mocapsportall FBX с Meshy/Godot.

Запуск (из корня репозитория студии):
  godot --headless --import   # один раз, импортирует все FBX в .godot/imported
  python3 animation-pipeline/scripts/audit_mocapsportall_compat.py [--out report.json]

Что делает:
1. Дампит кости/клипы/треки каждого FBX через tools/dump_skeleton.gd (Godot headless).
2. Сверяет каждую из 22 целевых костей Meshy с картой рига (mixamo/rokoko/ue5/iclone)
   в animation-pipeline/reports/bone_maps/.
3. Выбирает лучший клип (макс. ключей POS-трека таза) и помечает файл:
   compatible (100% костей + анимированный таз) / compatible-with-caveats / incompatible.
Гейты ретаргета НЕ ослабляются; human_approved автоматически не выставляется (AGENTS.md §4).
"""
import argparse
import collections
import json
import os
import re
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
MAPS = {
    "ue5": {"Hips": "pelvis", "Spine02": "spine_01", "Spine01": "spine_02", "Spine": "spine_03",
            "neck": "neck_01", "Head": "head", "LeftShoulder": "clavicle_l", "LeftArm": "upperarm_l",
            "LeftForeArm": "lowerarm_l", "LeftHand": "hand_l", "RightShoulder": "clavicle_r",
            "RightArm": "upperarm_r", "RightForeArm": "lowerarm_r", "RightHand": "hand_r",
            "LeftUpLeg": "thigh_l", "LeftLeg": "calf_l", "LeftFoot": "foot_l", "LeftToeBase": "ball_l",
            "RightUpLeg": "thigh_r", "RightLeg": "calf_r", "RightFoot": "foot_r", "RightToeBase": "ball_r"},
    "mixamo": {"Hips": "mixamorig_Hips", "Spine02": "mixamorig_Spine", "Spine01": "mixamorig_Spine1",
               "Spine": "mixamorig_Spine2", "neck": "mixamorig_Neck", "Head": "mixamorig_Head",
               "LeftShoulder": "mixamorig_LeftShoulder", "LeftArm": "mixamorig_LeftArm",
               "LeftForeArm": "mixamorig_LeftForeArm", "LeftHand": "mixamorig_LeftHand",
               "RightShoulder": "mixamorig_RightShoulder", "RightArm": "mixamorig_RightArm",
               "RightForeArm": "mixamorig_RightForeArm", "RightHand": "mixamorig_RightHand",
               "LeftUpLeg": "mixamorig_LeftUpLeg", "LeftLeg": "mixamorig_LeftLeg",
               "LeftFoot": "mixamorig_LeftFoot", "LeftToeBase": "mixamorig_LeftToeBase",
               "RightUpLeg": "mixamorig_RightUpLeg", "RightLeg": "mixamorig_RightLeg",
               "RightFoot": "mixamorig_RightFoot", "RightToeBase": "mixamorig_RightToeBase"},
    "rokoko": {"Hips": "Hips", "Spine02": "Spine1", "Spine01": "Spine2", "Spine": "Spine3",
               "neck": "Neck", "Head": "Head", "LeftShoulder": "LeftShoulder", "LeftArm": "LeftArm",
               "LeftForeArm": "LeftForeArm", "LeftHand": "LeftHand", "RightShoulder": "RightShoulder",
               "RightArm": "RightArm", "RightForeArm": "RightForeArm", "RightHand": "RightHand",
               "LeftUpLeg": "LeftThigh", "LeftLeg": "LeftShin", "LeftFoot": "LeftFoot",
               "LeftToeBase": "LeftToe", "RightUpLeg": "RightThigh", "RightLeg": "RightShin",
               "RightFoot": "RightFoot", "RightToeBase": "RightToe"},
}
MAPS["iclone"] = MAPS["mixamo"]
FOLDERS = {"mixamo": "source/mocap-sportall/pack-a-mixamo",
           "rokoko": "source/mocap-sportall/pack-b-rokoko/rokoko-default",
           "ue5": "source/mocap-sportall/pack-b-rokoko/ue5",
           "iclone": "source/mocap-sportall/pack-b-rokoko/iclone"}


def dump(rig: str, files: list) -> str:
    args = ["godot", "--headless", "--path", ".", "--script",
            "animation-pipeline/tools/dump_skeleton.gd", "--"] + [f"res://{f}" for f in files]
    r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=300)
    return r.stdout + r.stderr


def parse(rig: str, txt: str) -> list:
    rows = []
    for ch in re.split(r"\nFILE res://", txt)[1:]:
        path = ch.split("\n")[0].strip()
        bones = re.findall(r"BONE \d+ (\S+)", ch)
        missing = sorted(set(MAPS[rig].values()) - set(bones))
        best = None
        for m in re.finditer(r"ANIM (\S+) len=([\d.]+) tracks=(\d+)(.*?)(?=\n ANIM |\Z)", ch, re.S):
            pk = 0
            for mm in re.finditer(r"TRK \d+ POS path=Skeleton3D:(\S+) keys=(\d+)", m.group(4)):
                if mm.group(1) in ("pelvis", "Hips", "mixamorig_Hips"):
                    pk = int(mm.group(2))
            cand = {"name": m.group(1), "len_s": float(m.group(2)), "hips_pos_keys": pk}
            if best is None or pk > best["hips_pos_keys"]:
                best = cand
        cov = round(100 * (22 - len(missing)) / 22, 1) if bones else 0.0
        if cov == 100 and best and best["hips_pos_keys"] > 1:
            status = "compatible"
        elif bones and best:
            status = "compatible-with-caveats"
        else:
            status = "incompatible"
        rows.append({"file": path, "rig": rig, "bones": len(bones), "bone_coverage_pct": cov,
                     "missing_bones": missing, "best_clip": best, "status": status})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="animation-pipeline/reports/mocapsportall_compat_report.json")
    a = ap.parse_args()
    rows = []
    for rig, folder in FOLDERS.items():
        files = sorted(f for f in os.listdir(os.path.join(ROOT, folder)) if f.lower().endswith(".fbx"))
        files = [os.path.join(folder, f) for f in files]
        print(f"{rig}: {len(files)} files")
        rows += parse(rig, dump(rig, files))
    summary = collections.Counter(r["status"] for r in rows)
    report = {"task": "T7.2", "total": len(rows), "summary": dict(summary), "files": rows}
    out = os.path.join(ROOT, a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(report, open(out, "w"), ensure_ascii=False, indent=1)
    print(f"total={len(rows)} summary={dict(summary)} -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
