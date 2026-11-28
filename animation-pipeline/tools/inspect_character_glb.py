#!/usr/bin/env python3
"""Report skin/joints/animations for a character GLB. Exit 0 always; exit 2 if --require-skin and no skin."""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path


def load_gltf_json(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise SystemExit(f"not a GLB: {path}")
    off = 12
    clen, ctype = struct.unpack_from("<I4s", data, off)
    if ctype != b"JSON":
        raise SystemExit(f"first chunk is not JSON: {ctype!r}")
    return json.loads(data[off + 8 : off + 8 + clen])


def inspect(path: Path) -> dict:
    js = load_gltf_json(path)
    nodes = js.get("nodes") or []
    skins = js.get("skins") or []
    anims = js.get("animations") or []
    meshes = js.get("meshes") or []
    joint_names: list[str] = []
    for skin in skins:
        for j in skin.get("joints") or []:
            if 0 <= j < len(nodes):
                joint_names.append(str(nodes[j].get("name") or f"node_{j}"))
    tris = 0
    acc = js.get("accessors") or []
    for m in meshes:
        for pr in m.get("primitives") or []:
            if "indices" in pr and pr["indices"] < len(acc):
                tris += int(acc[pr["indices"]].get("count") or 0) // 3
    return {
        "path": str(path),
        "generator": (js.get("asset") or {}).get("generator"),
        "nodes": len(nodes),
        "meshes": len(meshes),
        "skins": len(skins),
        "joints": len(joint_names),
        "joint_names_sample": joint_names[:20],
        "animations": [a.get("name") for a in anims],
        "triangles_est": tris,
        "extensions_used": js.get("extensionsUsed") or [],
        "extensions_required": js.get("extensionsRequired") or [],
        "rig_ready": len(skins) > 0 and len(joint_names) >= 15,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", type=Path)
    ap.add_argument("--require-skin", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    report = inspect(args.glb)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"path={report['path']}")
        print(f"skins={report['skins']} joints={report['joints']} anims={len(report['animations'])}")
        print(f"tris≈{report['triangles_est']} generator={report['generator']}")
        print(f"rig_ready={report['rig_ready']}")
        if report["joint_names_sample"]:
            print("joints:", ", ".join(report["joint_names_sample"]))
    if args.require_skin and not report["rig_ready"]:
        print("FAIL: need a skinned humanoid (skin + ≥15 joints)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
