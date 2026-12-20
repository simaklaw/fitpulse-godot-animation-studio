#!/usr/bin/env python3
"""Build a self-contained HTML review page for the existing push-up baseline media.

This is a visual review helper only. It never edits animation clips, GLBs, or forma.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


EXPECTED_FORMA = {
    "formaRepository": "simaklaw/forma",
    "mediaKey": "pushup",
    "exerciseId": "push_up",
    "canonicalExerciseIds": [10, 59],
    "profiles": ["male", "female"],
}
EXPECTED_MEDIA = {
    "width": 720,
    "height": 720,
    "fps": 30,
    "frames": 97,
}
PROFILE_NAMES = ("male", "female")
SAMPLE_COUNT = 12
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_contract_manifest(manifest: dict[str, Any], contract: dict[str, Any]) -> None:
    """Reject stale/mismatched exercise contracts and incomplete profile pairs."""
    for key, expected in EXPECTED_FORMA.items():
        actual = contract.get(key)
        if actual != expected:
            raise ValueError(f"{key}: expected {expected!r}, got {actual!r}")
    commit = contract.get("formaMainCommit")
    if not isinstance(commit, str) or len(commit) != 40:
        raise ValueError("formaMainCommit must be a full 40-character commit SHA")
    if manifest.get("schemaVersion") != 1:
        raise ValueError("manifest schemaVersion must be 1")
    if manifest.get("exerciseId") != EXPECTED_FORMA["exerciseId"]:
        raise ValueError("manifest exerciseId must be push_up")

    video = manifest.get("video")
    if not isinstance(video, dict):
        raise ValueError("manifest video metadata is missing")
    for key, value in EXPECTED_MEDIA.items():
        if video.get(key) != value:
            raise ValueError(f"video.{key}: expected {value!r}, got {video.get(key)!r}")
    expected_duration = EXPECTED_MEDIA["frames"] / EXPECTED_MEDIA["fps"]
    try:
        duration = float(video["durationSeconds"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("video.durationSeconds must be numeric") from exc
    if not math.isclose(duration, expected_duration, abs_tol=0.01):
        raise ValueError(f"video.durationSeconds must be about {expected_duration:.6f}")
    seam_limit = video.get("loopSeamMaxMeanAbsoluteRgbDifference")
    if not isinstance(seam_limit, (int, float)) or seam_limit <= 0:
        raise ValueError("video loop-seam limit must be a positive number")

    generated = manifest.get("generatedFrom")
    if not isinstance(generated, dict):
        raise ValueError("manifest generatedFrom is missing")
    source_commit = generated.get("commit")
    if not isinstance(source_commit, str) or len(source_commit) != 40:
        raise ValueError("generatedFrom.commit must be a full 40-character commit SHA")

    profiles = manifest.get("profiles")
    if not isinstance(profiles, dict) or set(profiles) != set(PROFILE_NAMES):
        raise ValueError("manifest must contain exactly male and female profiles")
    for profile in PROFILE_NAMES:
        item = profiles[profile]
        if not isinstance(item, dict):
            raise ValueError(f"{profile} profile metadata is missing")
        expected_video = f"assets/fitpulse/push-up/{profile}/push_up.mp4"
        expected_poster = f"assets/fitpulse/push-up/{profile}/poster.png"
        if item.get("video") != expected_video:
            raise ValueError(f"{profile}.video path does not match the T7.44 baseline contract")
        if item.get("poster") != expected_poster:
            raise ValueError(f"{profile}.poster path does not match the T7.44 baseline contract")
        for field in ("videoSha256", "posterSha256"):
            value = item.get(field)
            if not isinstance(value, str) or len(value) != 64:
                raise ValueError(f"{profile}.{field} must be a SHA-256 hex digest")
            try:
                int(value, 16)
            except ValueError as exc:
                raise ValueError(f"{profile}.{field} is not hexadecimal") from exc
        size = item.get("videoBytes")
        if not isinstance(size, int) or size <= 0:
            raise ValueError(f"{profile}.videoBytes must be positive")
        seam = item.get("loopSeamMeanAbsoluteRgbDifference")
        if not isinstance(seam, (int, float)) or seam < 0 or seam > seam_limit:
            raise ValueError(f"{profile} loop seam is outside the manifest limit")


def validate_video_probe(expected: dict[str, Any], stream: dict[str, Any]) -> None:
    """Compare ffprobe output with the checked-in manifest, never guessed values."""
    for key in ("width", "height", "r_frame_rate", "nb_frames"):
        expected_value: Any
        if key == "r_frame_rate":
            expected_value = f'{expected["fps"]}/1'
        elif key == "nb_frames":
            expected_value = str(expected["frames"])
        else:
            expected_value = expected[key]
        actual = stream.get(key)
        if str(actual) != str(expected_value):
            raise ValueError(f"{key}: expected {expected_value!r}, got {actual!r}")
    try:
        duration = float(stream["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("ffprobe duration is missing or invalid") from exc
    if not math.isclose(duration, float(expected["durationSeconds"]), abs_tol=0.02):
        raise ValueError(
            f"duration: expected {expected['durationSeconds']}, got {duration}"
        )


def run_checked(command: list[str]) -> str:
    proc = subprocess.run(command, check=True, capture_output=True, text=True)
    return proc.stdout


def probe_video(path: Path, ffprobe_bin: str) -> dict[str, Any]:
    raw = run_checked([
        ffprobe_bin, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_frames,duration:format=duration",
        "-of", "json", str(path),
    ])
    data = json.loads(raw)
    streams = data.get("streams") or []
    if len(streams) != 1:
        raise ValueError(f"{path}: expected exactly one video stream")
    stream = dict(streams[0])
    if not stream.get("duration"):
        stream["duration"] = (data.get("format") or {}).get("duration")
    return stream


def safe_asset_path(root: Path, relative: str) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(f"unsafe media path: {relative}")
    resolved_root = root.resolve()
    resolved = (root / candidate).resolve()
    if resolved_root not in resolved.parents:
        raise ValueError(f"media path escapes source root: {relative}")
    return resolved


def read_checked_asset(root: Path, item: dict[str, Any], kind: str) -> tuple[bytes, Path]:
    relative = item["video" if kind == "video" else "poster"]
    path = safe_asset_path(root, relative)
    if not path.is_file():
        raise FileNotFoundError(f"missing {kind} asset: {relative}")
    data = path.read_bytes()
    if kind == "video":
        if len(data) != item["videoBytes"]:
            raise ValueError(f"{relative}: byte length differs from manifest")
        digest = sha256(data)
        if digest != item["videoSha256"]:
            raise ValueError(f"{relative}: SHA-256 differs from manifest")
    else:
        if not data.startswith(PNG_SIGNATURE):
            raise ValueError(f"{relative}: not a PNG image")
        digest = sha256(data)
        if digest != item["posterSha256"]:
            raise ValueError(f"{relative}: SHA-256 differs from manifest")
    return data, path


def sample_frame_indices(frame_count: int, sample_count: int = SAMPLE_COUNT) -> list[int]:
    if frame_count < 2 or sample_count < 2:
        raise ValueError("frame and sample counts must both be at least two")
    indices = [
        round(index * (frame_count - 1) / (sample_count - 1))
        for index in range(sample_count)
    ]
    if len(set(indices)) != sample_count:
        raise ValueError("sample frame indices are not unique")
    return indices


def extract_sample_frames(video_path: Path, output_dir: Path, ffmpeg_bin: str,
                          indices: list[int]) -> list[bytes]:
    output_dir.mkdir(parents=True, exist_ok=True)
    expression = "+".join(f"eq(n\\,{frame})" for frame in indices)
    pattern = output_dir / "frame-%02d.png"
    run_checked([
        ffmpeg_bin, "-y", "-v", "error", "-i", str(video_path),
        "-vf", f"select='{expression}'", "-vsync", "0",
        "-frames:v", str(len(indices)), str(pattern),
    ])
    paths = sorted(output_dir.glob("frame-*.png"))
    if len(paths) != len(indices):
        raise RuntimeError(
            f"{video_path}: expected {len(indices)} sample frames, found {len(paths)}"
        )
    frames = [path.read_bytes() for path in paths]
    if any(not frame.startswith(PNG_SIGNATURE) for frame in frames):
        raise RuntimeError(f"{video_path}: ffmpeg produced a non-PNG sample")
    return frames


def build_preview_html(manifest: dict[str, Any], contract: dict[str, Any],
                       assets: dict[str, dict[str, bytes]],
                       samples: dict[str, list[bytes]]) -> str:
    """Build a completely offline HTML document with embedded MP4/PNG data."""
    validate_contract_manifest(manifest, contract)
    generated = manifest["generatedFrom"]
    source_commit = html.escape(generated["commit"])
    forma_commit = html.escape(contract["formaMainCommit"])
    cards: list[str] = []
    for profile in PROFILE_NAMES:
        asset = assets[profile]
        frames = samples[profile]
        if len(frames) != SAMPLE_COUNT:
            raise ValueError(f"{profile}: expected exactly {SAMPLE_COUNT} sample frames")
        video_uri = "data:video/mp4;base64," + base64.b64encode(asset["video"]).decode("ascii")
        poster_uri = "data:image/png;base64," + base64.b64encode(asset["poster"]).decode("ascii")
        frame_html = "".join(
            '<figure class="sample-frame">'
            f'<img loading="lazy" alt="{profile} sample {index + 1}" '
            f'src="data:image/png;base64,{base64.b64encode(frame).decode("ascii")}">'
            f'<figcaption>Кадр {index + 1:02d} / {SAMPLE_COUNT}</figcaption>'
            '</figure>'
            for index, frame in enumerate(frames)
        )
        profile_ru = "Мужской профиль" if profile == "male" else "Женский профиль"
        profile_meta = manifest["profiles"][profile]
        cards.append(f"""
<section class="profile-card" id="{profile}">
  <div class="profile-head">
    <div><p class="eyebrow">{profile.upper()} · КОНТРОЛЬНАЯ ПАРА</p>
    <h2>{profile_ru}</h2></div>
    <span class="status">Базовый клип</span>
  </div>
  <video controls loop muted playsinline preload="metadata" poster="{poster_uri}">
    <source src="{video_uri}" type="video/mp4">
  </video>
  <div class="metrics">
    <span>720 × 720</span><span>30 кадров/с</span><span>97 кадров</span>
    <span>Шов цикла MAE {float(profile_meta["loopSeamMeanAbsoluteRgbDifference"]):.4f}</span>
  </div>
  <p class="digest">MP4 SHA-256: <code>{html.escape(profile_meta["videoSha256"])}</code></p>
  <h3>12 контрольных кадров</h3>
  <div class="frames">{frame_html}</div>
</section>
""")
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>FitPulse · T7.44 · Push-up baseline review</title>
<style>
:root{{font-family:Inter,system-ui,-apple-system,"Segoe UI",sans-serif;color:#eef2f4;background:#0d1215}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at 50% -20%,#1d3430 0,#0d1215 48%);min-height:100vh}}
main{{max-width:1180px;margin:auto;padding:28px 18px 56px}}
header{{margin-bottom:20px}}.eyebrow{{font-size:11px;letter-spacing:.14em;color:#9eb9ae;font-weight:700;margin:0 0 8px}}
h1{{font-size:clamp(25px,5vw,42px);line-height:1.08;margin:0 0 12px}}.intro{{color:#b4c0c4;line-height:1.55;max-width:850px;margin:0}}
.warning{{margin:22px 0;padding:16px;border:1px solid #8e7448;background:#292217;color:#f2d5a5;border-radius:14px;line-height:1.5}}
.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}}
.profile-card{{min-width:0;background:#171f22;border:1px solid #2c393b;border-radius:18px;padding:16px;box-shadow:0 14px 36px #0005}}
.profile-head{{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px}}
h2{{margin:0;font-size:21px}}h3{{font-size:14px;margin:18px 0 10px}}
.status{{font-size:10px;color:#b8d7c6;background:#20372d;border-radius:99px;padding:6px 9px;white-space:nowrap}}
video{{width:100%;display:block;aspect-ratio:1/1;object-fit:contain;background:#090d0f;border-radius:12px}}
.metrics{{display:flex;flex-wrap:wrap;gap:7px;margin:12px 0;color:#aab8bb;font-size:11px}}
.metrics span{{border:1px solid #334144;border-radius:8px;padding:5px 7px}}
.digest{{font-size:10px;line-height:1.5;color:#8f9ea1;overflow-wrap:anywhere}}code{{color:#c6d9d3}}
.frames{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}}
.sample-frame{{margin:0;min-width:0;background:#0c1113;border-radius:7px;overflow:hidden}}
.sample-frame img{{width:100%;height:auto;display:block;aspect-ratio:1/1;object-fit:contain}}
.sample-frame figcaption{{font-size:9px;color:#98a6a8;text-align:center;padding:5px 2px}}
footer{{border-top:1px solid #293638;margin-top:22px;padding-top:14px;color:#91a1a4;font-size:11px;line-height:1.6}}
@media(max-width:760px){{main{{padding:22px 12px 40px}}.grid{{grid-template-columns:1fr}}.profile-card{{padding:13px}}}}
</style>
</head>
<body><main>
<header>
<p class="eyebrow">FITPULSE ANIMATION STUDIO · T7.44</p>
<h1>Отжимания · контрольный просмотр</h1>
<p class="intro">Два существующих MP4-профиля, проверка метаданных и последовательности кадров перед следующим этапом интеграции.</p>
</header>
<div class="warning"><strong>Важно: НЕ является новым результатом T7.43.</strong><br>
Это ранее подготовленная контрольная пара от коммита <code>{source_commit}</code>.
Экспериментальная пересаженная кисть из T7.43 в этих MP4 не подтверждена.
Страница не означает биомеханическое одобрение и не устанавливает human_approved.</div>
<div class="grid">{''.join(cards)}</div>
<footer>
<p>Контракт приложения forma проверен по снимку main: <code>{forma_commit}</code>.</p>
<p>Ключ <code>pushup</code> применяется только к упражнениям с ID 10 и 59. Варианты 48/49 не включены.</p>
<p>Статус этого материала: baseline_preview_only. Вся страница и медиа встроены в HTML; интернет-соединение для просмотра не требуется.</p>
</footer>
</main></body></html>
"""


def build(args: argparse.Namespace) -> dict[str, Any]:
    source_root = args.source_root.resolve()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    contract = json.loads(args.contract.read_text(encoding="utf-8"))
    validate_contract_manifest(manifest, contract)

    ffmpeg_bin = shutil.which(args.ffmpeg)
    ffprobe_bin = shutil.which(args.ffprobe)
    if not ffmpeg_bin or not ffprobe_bin:
        raise RuntimeError("ffmpeg and ffprobe must be installed and available in PATH")

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    assets: dict[str, dict[str, bytes]] = {}
    samples: dict[str, list[bytes]] = {}
    report_profiles: dict[str, Any] = {}
    indices = sample_frame_indices(manifest["video"]["frames"])

    for profile in PROFILE_NAMES:
        item = manifest["profiles"][profile]
        video_bytes, video_path = read_checked_asset(source_root, item, "video")
        poster_bytes, _poster_path = read_checked_asset(source_root, item, "poster")
        stream = probe_video(video_path, ffprobe_bin)
        validate_video_probe(manifest["video"], stream)
        profile_dir = out_dir / "samples" / profile
        frame_bytes = extract_sample_frames(video_path, profile_dir, ffmpeg_bin, indices)
        assets[profile] = {"video": video_bytes, "poster": poster_bytes}
        samples[profile] = frame_bytes

        contact_path = out_dir / f"contact-sheet-{profile}.png"
        contact_filter = "scale=240:-1,tile=4x3:padding=8:margin=8:color=0x151a22"
        run_checked([
            ffmpeg_bin, "-y", "-v", "error", "-framerate", "1",
            "-start_number", "1", "-i", str(profile_dir / "frame-%02d.png"),
            "-vf", contact_filter, "-frames:v", "1", str(contact_path),
        ])
        if not contact_path.is_file() or not contact_path.read_bytes().startswith(PNG_SIGNATURE):
            raise RuntimeError(f"failed to create {profile} contact sheet")

        report_profiles[profile] = {
            "videoPath": item["video"],
            "posterPath": item["poster"],
            "videoBytes": len(video_bytes),
            "videoSha256": sha256(video_bytes),
            "posterBytes": len(poster_bytes),
            "posterSha256": sha256(poster_bytes),
            "ffprobe": stream,
            "loopSeamMeanAbsoluteRgbDifference": item["loopSeamMeanAbsoluteRgbDifference"],
            "sampleFrameIndices": indices,
            "sampleFrameCount": len(frame_bytes),
            "contactSheet": contact_path.name,
        }

    page = build_preview_html(manifest, contract, assets, samples)
    page_path = out_dir / "index.html"
    page_path.write_text(page, encoding="utf-8")
    report = {
        "stage": "T7.44",
        "status": "baseline_preview_only",
        "ownerApproval": False,
        "newT743HandGraftPresentInClips": False,
        "formaContract": contract,
        "sourceMediaCommit": manifest["generatedFrom"]["commit"],
        "sourceWorkflowRunId": manifest["generatedFrom"]["workflowRunId"],
        "video": manifest["video"],
        "sampleFrameIndices": indices,
        "profiles": report_profiles,
        "html": {
            "file": page_path.name,
            "standalone": True,
            "externalNetworkResources": 0,
            "bytes": page_path.stat().st_size,
            "sha256": sha256(page_path.read_bytes()),
        },
    }
    (out_dir / "preview-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"HTML_PREVIEW_PASS {page_path}")
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path("."))
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        build(parse_args(argv))
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        print(f"HTML_PREVIEW_FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
