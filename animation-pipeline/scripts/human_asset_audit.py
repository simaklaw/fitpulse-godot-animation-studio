#!/usr/bin/env python3
"""Safe, read-only inventory helpers for the T7.3 human asset audit."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

MODEL_SUFFIXES = {".fbx": "fbx", ".obj": "obj", ".blend": "blend", ".glb": "glb"}
LFS_MAGIC = b"version https://git-lfs.github.com/spec/v1"


def is_lfs_pointer_bytes(data: bytes) -> bool:
    return data.startswith(LFS_MAGIC)


def classify_asset(path: Path) -> str | None:
    return MODEL_SUFFIXES.get(path.suffix.lower())


def file_manifest(path: Path, root: Path) -> dict:
    data = path.read_bytes()
    rel = path.relative_to(root).as_posix()
    if is_lfs_pointer_bytes(data):
        return {
            "path": rel,
            "size_bytes": len(data),
            "sha256": None,
            "git_lfs_pointer": True,
            "asset_status": "LFS_POINTER_NOT_MATERIALIZED",
        }
    return {
        "path": rel,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "git_lfs_pointer": False,
        "asset_status": "READY",
    }


def discover_human_assets(root: Path) -> list[Path]:
    candidates = [
        root / "HUMAN_M.fbx", root / "HUMAN_F.fbx", root / "HUMAN_S.fbx",
        root / "HUMAN_M.OBJ", root / "HUMAN_F.OBJ", root / "HUMAN_S.OBJ",
        root / "Male 02/FBX/Body.fbx",
        root / "Male 02/FBX/Body_Decimated_750k.fbx",
        root / "Adjustable Mannequin v1.2.blend",
        root / "limbKit_02.blend",\n        root / "characters/meshy/meshy_rigged.glb",
    ]
    return [p for p in candidates if p.is_file()]


def build_manifest(root: Path) -> dict:
    rows = [file_manifest(p, root) for p in discover_human_assets(root)]
    return {
        "schema_version": 1,
        "audit_scope": "read-only human model candidate inventory",
        "asset_count": len(rows),
        "assets": rows,
        "lfs_pointers": [row["path"] for row in rows if row["git_lfs_pointer"]],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check-lfs", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    report = build_manifest(root)
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\\n", encoding="utf-8")
    print(encoded)
    return 2 if args.check_lfs and report["lfs_pointers"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
