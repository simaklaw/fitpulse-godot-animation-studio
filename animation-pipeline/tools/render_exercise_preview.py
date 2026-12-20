"""T7.51: render the 4 real captured exercises from the built 64-joint GLB.

Reads the exported GLB animation channels (Hips translation + 64 joint rotations),
skins the real mesh in Python, rasterises frames with a z-buffer and encodes GIF/MP4
and contact sheets with ffmpeg. No invented motion: every frame comes from the
captured .scn tracks converted in build_exercise_preview_glb.py.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

import audit_raw_gltf_skin as raw
from build_exercise_preview_glb import ROOT, build_animated_glb


def png_bytes(rows):
    h = len(rows)
    w = len(rows[0]) // 3
    data = b"".join(b"\x00" + bytes(r) for r in rows)
    def chunk(tag, payload):
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(data, 6)) + chunk(b"IEND", b""))


def decode_texture(doc, buf, max_size=512):
    mat0 = doc["materials"][0]
    tex_index = mat0["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    img_index = doc["textures"][tex_index]["source"]
    im = doc["images"][img_index]
    bv = doc["bufferViews"][im["bufferView"]]
    off = bv.get("byteOffset", 0)
    raw_bytes = buf[off:off + bv["byteLength"]]
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
        tf.write(raw_bytes)
        name = tf.name
    try:
        rgb = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", name, "-vf", f"scale={max_size}:{max_size}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
        ])
    finally:
        os.unlink(name)
    return max_size, rgb


def sample_texture(size, rgb, u, v):
    x = min(size - 1, max(0, int((u % 1.0) * size)))
    y = min(size - 1, max(0, int((v % 1.0) * size)))
    i = (y * size + x) * 3
    return (rgb[i] / 255.0, rgb[i + 1] / 255.0, rgb[i + 2] / 255.0)


def linear_to_srgb(c):
    return 1.055 * (c ** (1.0 / 2.4)) - 0.055 if c > 0.0031308 else 12.92 * c


def clamp8(v):
    return 0 if v <= 0.0 else (255 if v >= 1.0 else int(v * 255.0 + 0.5))


def build_scene(glb_bytes):
    hdr, doc, buf = raw.parse_glb(glb_bytes)
    skin, = doc["skins"]
    joints = skin["joints"]
    ibm = raw.read_accessor(doc, buf, skin["inverseBindMatrices"])[0]
    tex_size, tex_rgb = decode_texture(doc, buf)
    nodes = doc["nodes"]
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    name_to_idx = {n.get("name", ""): i for i, n in enumerate(nodes)}
    hips_idx = name_to_idx["Hips"]
    # vertex / index data from both primitives
    prims = doc["meshes"][0]["primitives"]
    pos = raw.read_accessor(doc, buf, prims[0]["attributes"]["POSITION"])[0]
    uv = raw.read_accessor(doc, buf, prims[0]["attributes"]["TEXCOORD_0"])[0]
    col_hand = raw.read_accessor(doc, buf, prims[1]["attributes"]["COLOR_0"])[0]
    js = raw.read_accessor(doc, buf, prims[0]["attributes"]["JOINTS_0"])[0]
    ws = raw.read_accessor(doc, buf, prims[0]["attributes"]["WEIGHTS_0"])[0]
    verts = []
    for i, p in enumerate(pos):
        j4 = js[i]
        w4 = ws[i]
        if i < len(col_hand):
            pass
        verts.append((p, j4, w4))
    # body vertex colours from texture, hand colours from COLOR_0 -> sRGB
    body_idx_all = [i for i, in raw.read_accessor(doc, buf, prims[0]["indices"])[0]]
    hand_idx_all = [j for j, in raw.read_accessor(doc, buf, prims[1]["indices"])[0]]
    body_verts_used = {v for v in body_idx_all}
    hand_verts_used = {v for v in hand_idx_all}
    colors = [None] * len(pos)
    for i in body_verts_used:
        colors[i] = sample_texture(tex_size, tex_rgb, uv[i][0], uv[i][1])
    for i in hand_verts_used:
        c = col_hand[i]
        colors[i] = (linear_to_srgb(c[0]), linear_to_srgb(c[1]), linear_to_srgb(c[2]))
    # smooth normals for shading? use per-face flat shading from positions; precompute face colours
    # Note: body and hand primitives share POSITION/vertices? No, indices reference shared vertex array.
    # Actually body_attrs POSITION and hand_attrs POSITION both use pos_acc (same array).
    colors = [c if c is not None else (0.7, 0.6, 0.5) for c in colors]
    faces = []
    for k in range(0, len(body_idx_all), 3):
        a, b, c = body_idx_all[k:k+3]
        faces.append((a, b, c, tuple((colors[a][t] + colors[b][t] + colors[c][t]) / 3.0 for t in range(3))))
    for k in range(0, len(hand_idx_all), 3):
        a, b, c = hand_idx_all[k:k+3]
        faces.append((a, b, c, tuple((colors[a][t] + colors[b][t] + colors[c][t]) / 3.0 for t in range(3))))
    # floor quad at y=0 (x,z in [-1.4,1.4])
    base = len(pos)
    floor_pts = [(-1.4, 0.0, -1.4), (1.4, 0.0, -1.4), (1.4, 0.0, 1.4), (-1.4, 0.0, 1.4)]
    floor_col = (0.16, 0.19, 0.24)
    floor_faces = [(base, base + 1, base + 2, floor_col), (base, base + 2, base + 3, floor_col)]
    # animation channels
    animations = []
    for anim in doc["animations"]:
        chans = []
        for ch in anim["channels"]:
            smp = anim["samplers"][ch["sampler"]]
            ts = [v for v, in raw.read_accessor(doc, buf, smp["input"])[0]]
            vs = raw.read_accessor(doc, buf, smp["output"])[0]
            chans.append((ch["target"]["node"], ch["target"]["path"], ts, vs))
        animations.append((anim["name"], chans))
    # node order parent-first
    order = []
    def visit(n):
        order.append(n)
        for c in nodes[n].get("children", []):
            visit(c)
    for root_node in doc["scenes"][0]["nodes"]:
        visit(root_node)
    return {"doc": doc, "nodes": nodes, "parent": parent, "joints": joints, "ibm": ibm,
            "verts": verts, "pos": pos, "faces": faces, "floor_pts": floor_pts,
            "floor_faces": floor_faces, "animations": animations, "order": order,
            "hips_idx": hips_idx}


def sample_channel(ts, vs, t, quat=False):
    i = bisect.bisect_right(ts, t)
    if i <= 0:
        v = vs[0]
    elif i >= len(ts):
        v = vs[-1]
    else:
        t0, t1 = ts[i - 1], ts[i]
        f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
        a, b = vs[i - 1], vs[i]
        if quat:
            d = sum(x * y for x, y in zip(a, b))
            if d < 0.0:
                b = [-x for x in b]
                d = -d
            if d > 0.9995:
                v = [a[k] + f * (b[k] - a[k]) for k in range(len(a))]
            else:
                th = math.acos(max(-1.0, min(1.0, d)))
                s = math.sin(th)
                wa, wb = math.sin((1 - f) * th) / s, math.sin(f * th) / s
                v = [wa * a[k] + wb * b[k] for k in range(len(a))]
            ln = math.hypot(*v) or 1.0
            return [x / ln for x in v]
        v = [a[k] + f * (b[k] - a[k]) for k in range(len(a))]
    if quat:
        ln = math.hypot(*v) or 1.0
        return [x / ln for x in v]
    return v


def frame_matrices(scene, chans, t):
    nodes = scene["nodes"]
    overrides = {}
    for node, path, ts, vs in chans:
        overrides.setdefault(node, {})[path] = sample_channel(ts, vs, t, quat=(path == "rotation"))
    local = {}
    world = {}
    for n in scene["order"]:
        node = nodes[n]
        ov = overrides.get(n, {})
        if "matrix" in node and not ov:
            m = list(node["matrix"])
        else:
            tr = ov.get("translation", node.get("translation", [0, 0, 0]))
            ro = ov.get("rotation", node.get("rotation", [0, 0, 0, 1]))
            sc = ov.get("scale", node.get("scale", [1, 1, 1]))
            m = raw.mat_from_trs(list(tr), list(ro), list(sc))
        local[n] = m
        p = scene["parent"].get(n)
        world[n] = m if p is None else raw.mat_mul(world[p], m)
    return world


def skin_matrices(scene, world):
    return [raw.mat_mul(world[node], scene["ibm"][k]) for k, node in enumerate(scene["joints"])]


def deformed_positions(scene, mats):
    out = []
    for p, j4, w4 in scene["verts"]:
        x = y = z = 0.0
        for k in range(4):
            w = w4[k]
            if w == 0.0:
                continue
            m = mats[j4[k]]
            x += w * (m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12])
            y += w * (m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13])
            z += w * (m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14])
        out.append((x, y, z))
    return out


class Camera:
    def __init__(self, width, height, from_vec=(0.42, 0.20, 1.0)):
        self.w = width
        self.h = height
        ln = math.hypot(*from_vec)
        vf = (from_vec[0] / ln, from_vec[1] / ln, from_vec[2] / ln)
        self.view = vf  # target -> camera
        f = (-vf[0], -vf[1], -vf[2])  # camera -> target
        # right = normalize(cross(f, up))
        rx = f[1] * 0 - f[2] * 1
        ry = f[2] * 0 - f[0] * 0
        rz = f[0] * 1 - f[1] * 0
        rl = math.hypot(rx, ry, rz) or 1.0
        self.right = (rx / rl, ry / rl, rz / rl)
        # up2 = cross(right, f)
        ux = self.right[1] * f[2] - self.right[2] * f[1]
        uy = self.right[2] * f[0] - self.right[0] * f[2]
        uz = self.right[0] * f[1] - self.right[1] * f[0]
        ul = math.hypot(ux, uy, uz) or 1.0
        self.up = (ux / ul, uy / ul, uz / ul)
        self.scale = 1.0
        self.cx = 0.0
        self.cy = 0.0
        self.cam_right = self.right
        self.cam_up = self.up
        self.cam_view = self.view

    def project_raw(self, p):
        return (p[0] * self.right[0] + p[1] * self.right[1] + p[2] * self.right[2],
                p[0] * self.up[0] + p[1] * self.up[1] + p[2] * self.up[2],
                p[0] * self.view[0] + p[1] * self.view[1] + p[2] * self.view[2])

    def fit(self, points):
        us, vs = [], []
        for p in points:
            u, v, _ = self.project_raw(p)
            us.append(u)
            vs.append(v)
        umin, umax = min(us), max(us)
        vmin, vmax = min(vs), max(vs)
        margin = 14.0
        span_u = max(umax - umin, 1e-3)
        span_v = max(vmax - vmin, 1e-3)
        self.scale = min((self.w - 2 * margin) / span_u, (self.h - 2 * margin) / span_v)
        self.cx = 0.5 * (umin + umax)
        self.cy = 0.5 * (vmin + vmax)

    def project(self, p):
        u, v, d = self.project_raw(p)
        return (self.w * 0.5 + (u - self.cx) * self.scale,
                self.h * 0.5 - (v - self.cy) * self.scale, d)


def rasterize(scene, pts, cam):
    w, h = cam.w, cam.h
    rows = [bytearray((18, 24, 34) * w) for _ in range(h)]
    zbuf = [[-1e30] * w for _ in range(h)]
    projected = [cam.project(p) for p in pts]
    floor_proj = [cam.project(p) for p in scene["floor_pts"]]
    light = (0.35, 0.82, 0.45)
    ll = math.hypot(*light)
    light = (light[0] / ll, light[1] / ll, light[2] / ll)
    all_faces = scene["faces"] + scene["floor_faces"]
    floor_base = len(scene["pos"])
    for a, b, c, col in all_faces:
        if a >= floor_base:
            pa, pb, pc = floor_proj[a - floor_base], floor_proj[b - floor_base], floor_proj[c - floor_base]
            wa, wb, wc = scene["floor_pts"][a - floor_base], scene["floor_pts"][b - floor_base], scene["floor_pts"][c - floor_base]
        else:
            pa, pb, pc = projected[a], projected[b], projected[c]
            wa, wb, wc = pts[a], pts[b], pts[c]
        x0, y0, za = pa
        x1, y1, zb = pb
        x2, y2, zc = pc
        det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(det) < 1e-9:
            continue
        minx = max(0, int(math.floor(min(x0, x1, x2))))
        maxx = min(w - 1, int(math.ceil(max(x0, x1, x2))))
        miny = max(0, int(math.floor(min(y0, y1, y2))))
        maxy = min(h - 1, int(math.ceil(max(y0, y1, y2))))
        if maxx < minx or maxy < miny:
            continue
        # face normal for lighting
        ux, uy, uz = wb[0] - wa[0], wb[1] - wa[1], wb[2] - wa[2]
        vx, vy, vz = wc[0] - wa[0], wc[1] - wa[1], wc[2] - wa[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.hypot(nx, ny, nz) or 1.0
        diff = abs(nx * light[0] + ny * light[1] + nz * light[2]) / nl
        inten = 0.34 + 0.66 * diff
        if a >= floor_base:
            inten = 0.9
        rgb = (clamp8(col[0] * inten), clamp8(col[1] * inten), clamp8(col[2] * inten))
        inv_det = 1.0 / det
        for y in range(miny, maxy + 1):
            py = y + 0.5
            row = rows[y]
            zrow = zbuf[y]
            for x in range(minx, maxx + 1):
                px = x + 0.5
                f1 = ((px - x0) * (y2 - y0) - (x2 - x0) * (py - y0)) * inv_det
                f2 = ((x1 - x0) * (py - y0) - (px - x0) * (y1 - y0)) * inv_det
                f0 = 1.0 - f1 - f2
                if f0 >= -1e-6 and f1 >= -1e-6 and f2 >= -1e-6:
                    z = f0 * za + f1 * zb + f2 * zc
                    if z > zrow[x]:
                        zrow[x] = z
                        row[3 * x] = rgb[0]
                        row[3 * x + 1] = rgb[1]
                        row[3 * x + 2] = rgb[2]
    return rows


def render_clip(scene, anim_name, chans, out_dir, width=320, height=320, fps=12, view_vec=(0.45, 0.20, 1.0)):
    clip_dir = out_dir / anim_name
    if clip_dir.exists():
        shutil.rmtree(clip_dir)
    clip_dir.mkdir(parents=True)
    tmax = max(ts[-1] for _, path, ts, _ in chans if ts)
    # sample frames for camera fit
    sample_pts = []
    sample_all = []
    for k in range(5):
        t = tmax * k / 4.0
        mats = skin_matrices(scene, frame_matrices(scene, chans, t))
        pts = deformed_positions(scene, mats)
        sample_pts.extend(pts[::7])
        sample_all.extend(pts[::17])
    cam = Camera(width, height, view_vec)
    cam.fit(sample_pts)
    # Pick a side view when the body lies mostly along Z (push-ups) so motion is readable.
    zs = [p[2] for p in sample_all]
    xs = [p[0] for p in sample_all]
    if (max(zs) - min(zs)) > 1.8 * max(1e-3, max(xs) - min(xs)):
        cam = Camera(width, height, (1.0, 0.28, 0.42))
        cam.fit(sample_pts)
    n_frames = max(2, round(tmax * fps) + 1)
    frame_paths = []
    for i in range(n_frames):
        t = min(tmax, i / fps)
        mats = skin_matrices(scene, frame_matrices(scene, chans, t))
        pts = deformed_positions(scene, mats)
        rows = rasterize(scene, pts + [tuple(p) for p in scene["floor_pts"]], cam)
        p = clip_dir / f"frame_{i:04d}.png"
        p.write_bytes(png_bytes(rows))
        frame_paths.append(p)
    return clip_dir, frame_paths, tmax, n_frames


CLIP_SLUGS = {"001": "001_squats", "004": "004_pushups", "044": "044_oblique_twists", "016": "016_leg_raises"}


def encode_media(scene, out_dir, artifacts_dir):
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    report = {"clips": []}
    for anim_name, chans in scene["animations"]:
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            clip_dir, frames, tmax, n_frames = render_clip(scene, anim_name, chans, td, width=320, height=320, fps=12)
            match = re.search(r"\d{3}", anim_name)
            slug = CLIP_SLUGS.get(match.group(0) if match else "", re.sub(r"[^a-zA-Z0-9]+", "_", anim_name).strip("_"))
            gif_path = artifacts_dir / f"exercise_{slug}.gif"
            # use safe ASCII slug from clip id
            frames_pattern = str(clip_dir / "frame_%04d.png")
            # Contact sheet: 8 evenly spaced frames in 4x2
            sel_dir = td / "sel"
            sel_dir.mkdir()
            picks = [min(n_frames - 1, round(k * (n_frames - 1) / 7.0)) for k in range(8)]
            for k, fi in enumerate(picks):
                shutil.copyfile(clip_dir / f"frame_{fi:04d}.png", sel_dir / f"sel_{k:03d}.png")
            sheet_path = artifacts_dir / (gif_path.stem + "_sheet.png")
            subprocess.check_call([
                "ffmpeg", "-y", "-v", "error", "-framerate", "1", "-i", str(sel_dir / "sel_%03d.png"),
                "-vf", "tile=4x2:padding=4:margin=4", "-frames:v", "1", str(sheet_path)
            ])
            gif_tmp = artifacts_dir / (gif_path.stem + ".gif")
            subprocess.check_call([
                "ffmpeg", "-y", "-v", "error", "-framerate", "12", "-i", frames_pattern,
                "-vf", "scale=300:300:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=96[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3",
                "-loop", "0", str(gif_tmp)
            ])
            mp4_path = artifacts_dir / (gif_path.stem + ".mp4")
            subprocess.check_call([
                "ffmpeg", "-y", "-v", "error", "-framerate", "12", "-i", frames_pattern,
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", "-movflags", "+faststart", str(mp4_path)
            ])
            report["clips"].append({
                "name": anim_name,
                "duration_s": round(tmax, 4),
                "frames_rendered": n_frames,
                "gif": gif_tmp.name, "gif_bytes": gif_tmp.stat().st_size,
                "gif_sha256": hashlib.sha256(gif_tmp.read_bytes()).hexdigest(),
                "mp4": mp4_path.name, "mp4_bytes": mp4_path.stat().st_size,
                "mp4_sha256": hashlib.sha256(mp4_path.read_bytes()).hexdigest(),
                "sheet": sheet_path.name, "sheet_bytes": sheet_path.stat().st_size,
                "sheet_sha256": hashlib.sha256(sheet_path.read_bytes()).hexdigest(),
            })
            print("rendered", anim_name, n_frames, "frames", flush=True)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs/audits/T7.51"), type=Path)
    args = ap.parse_args()
    glb, stats = build_animated_glb("Female")
    scene = build_scene(glb)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = encode_media(scene, out, out)
    report["glb_sha256"] = stats["sha256"]
    report["glb_bytes"] = stats["bytes"]
    report["note"] = "Rendered from the actual built 64-joint GLB animation channels with LimbFitRig grounding; no synthetic motion."
    (out / "renders_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
