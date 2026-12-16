#!/usr/bin/env python3
"""РАЗОВЫЙ прогон: кисти именно characters/meshy/meshy_rigged.glb.

Не аудит, не новый workflow, не T7.29. Не сохраняет .blend, не экспортирует,
не меняет геометрию, риг, веса, модификаторы и анимации. Проигрывает
СУЩЕСТВУЮЩИЙ Action running. Результат = PNG + подпись источника + gate.

Запуск: blender -b --python tools/render_meshy_hands.py -- --root <repo>
"""
import bpy, hashlib, json, math, shutil, struct, sys
from pathlib import Path
from mathutils import Vector

def arg(k, d):
    return sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d

ROOT = Path(arg("--root", ".")).resolve()
SRC = ROOT / "characters/meshy/meshy_rigged.glb"
EV = ROOT / "evidence" / "meshy_hands"
shutil.rmtree(EV, ignore_errors=True)
EV.mkdir(parents=True, exist_ok=True)
if not SRC.exists():
    raise SystemExit("STOP: не найден characters/meshy/meshy_rigged.glb")

# ---------- подпись источника: из КАКОГО файла сделаны кадры ----------
raw = SRC.read_bytes()
magic, ver, ln = struct.unpack_from("<4sII", raw, 0)
if magic != b"glTF" or ver != 2 or ln != len(raw):
    raise SystemExit("STOP: заголовок GLB 2.0 не сходится с длиной файла")
off, doc = 12, None
while off + 8 <= len(raw):
    sz, tp = struct.unpack_from("<I4s", raw, off); off += 8
    if tp == b"JSON":
        doc = json.loads(raw[off:off + sz].decode().rstrip(" \0\t\r\n"))
    off += sz
SHA = hashlib.sha256(raw).hexdigest()

def note(s):
    PROV.append(str(s)); print("[meshy-hands]", s)

PROV = []
note("ПОДПИСЬ К КАДРАМ. Это не аудит и не отчёт о качестве.")
note(f"Входной файл: characters/meshy/meshy_rigged.glb")
note(f"SHA-256: {SHA}; размер: {len(raw)} байт")
note(f"generator из GLB: {doc.get('asset', {}).get('generator')}")

bpy.ops.import_scene.gltf(filepath=str(SRC))
scene = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
all_actions = sorted(a.name for a in bpy.data.actions)
note(f"Импортированные mesh-объекты: {[o.name for o in meshes]}")
note(f"Armature: {arm.name}; костей: {len(arm.data.bones)}")
note(f"Все Actions после импорта: {all_actions}")
note(f"Все имена костей: {[b.name for b in arm.data.bones]}")
note(f"arm.matrix_world (преобразование glTF->Blender): "
     f"{[[round(v, 5) for v in row] for row in arm.matrix_world]}")
mods = {o.name: [m.type for m in o.modifiers] for o in meshes}
note(f"Модификаторы НЕ менялись, Solidify НЕ добавлялся: {mods}")

# ---------- 1. ФАКТИЧЕСКОЕ имя running и явное назначение (приём T7.9/T7.11) ----------
def action_fcurves(act, slot=None):
    out = []
    try:
        for layer in act.layers:
            for strip in layer.strips:
                bags = []
                try:
                    bags = list(strip.channelbags)
                except Exception:
                    if slot is not None:
                        try: bags = [strip.channelbag(slot)]
                        except Exception: bags = []
                for cb in bags:
                    if cb: out.extend(list(cb.fcurves))
        if getattr(act, "layers", None): return out
    except Exception:
        pass
    return list(getattr(act, "fcurves", []))

cands = [a for a in bpy.data.actions if "run" in a.name.lower()]
exact = [a for a in cands if a.name.lower() == "running"]
act = (exact or cands or [None])[0]
if act is None or (not exact and len(cands) != 1):
    raise SystemExit(f"STOP: не удалось однозначно определить running. "
                     f"Кандидаты: {[a.name for a in cands]}; все: {all_actions}")
note(f"Фактическое имя клипа: \`{act.name}\` (искали running, регистронезависимо)")

ad = arm.animation_data_create()
note(f"NLA-дорожки до назначения: "
     f"{[(t.name, t.mute, len(t.strips)) for t in ad.nla_tracks]}")
ad.action = act
slot = None
try:                                   # Blender 4.4+/5.0: слоты Action
    if hasattr(act, "slots") and len(act.slots):
        slot = next((s for s in act.slots
                     if getattr(s, "target_id_type", "OBJECT") == 'OBJECT'), act.slots[0])
        ad.action_slot = slot
except Exception as e:
    note(f"action_slot не выставлен ({type(e).__name__}); проверяем отпечаток позы")
note(f"Назначено: ad.action=\`{ad.action.name}\`; action_slot="
     f"\`{getattr(getattr(ad, 'action_slot', None), 'name', None)}\`; "
     f"слотов в Action: {len(getattr(act, 'slots', []))}")

fc = action_fcurves(act, slot)
keys = sum(len(f.keyframe_points) for f in fc)
note(f"FCurves: {len(fc)}; ключевых кадров: {keys}")
if keys == 0:
    raise SystemExit("STOP: у назначенного Action нет ключевых кадров")

# ---------- 2. Диапазон из Action, а не из Scene ----------
fr = list(getattr(act, "frame_range", (0, 0)))
source = "act.frame_range"
if fr[1] - fr[0] < 1e-4:
    fr = list(getattr(act, "curve_frame_range", (0, 0))); source = "act.curve_frame_range"
if fr[1] - fr[0] < 1e-4 and fc:
    pts = [k.co[0] for f in fc for k in f.keyframe_points]
    fr = [min(pts), max(pts)]; source = "min/max по keyframe_points"
if fr[1] - fr[0] < 1e-4:
    raise SystemExit("STOP: не удалось получить диапазон клипа из Action")
f0, f1 = float(fr[0]), float(fr[1])
scene.frame_start, scene.frame_end = int(math.floor(f0)), int(math.ceil(f1))
note(f"Диапазон клипа {f0}..{f1}, источник = {source} (НЕ Scene). "
     f"Scene выставлен {scene.frame_start}..{scene.frame_end} от клипа")

# ---------- 3. ДОКАЗАТЕЛЬСТВО, что клип воспроизводится ----------
def fingerprint(frame):
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    return [v for pb in arm.pose.bones
            for v in (arm.matrix_world @ pb.matrix).translation]

motion = [int(round(f0 + (f1 - f0) * q)) for q in (0.25, 0.50, 0.75)]
if len(set(motion)) < 3:
    raise SystemExit("STOP: диапазон слишком короток для трёх разных кадров")
fps = [fingerprint(f) for f in motion]
def diff(a, b):
    return max(abs(x - y) for x, y in zip(a, b))
delta = max(diff(fps[0], fps[1]), diff(fps[1], fps[2]))
if delta < 1e-5:
    for t in ad.nla_tracks:            # только в памяти, .blend не сохраняется
        t.mute = True
    bpy.context.view_layer.update()
    fps = [fingerprint(f) for f in motion]
    delta = max(diff(fps[0], fps[1]), diff(fps[1], fps[2]))
    note("NLA временно приглушён в памяти (не сохранено, не экспортировано)")
if delta < 1e-5:
    raise SystemExit("STOP: поза не меняется между кадрами — клип не воспроизводится, "
                     "неподвижные кадры не выдаём")
note(f"Отпечаток позы меняется между кадрами: max Δ = {delta:.6f} → клип играет")
note(f"Кадры движения: {motion} (существующий Action, новый не создавался)")

# ---------- 4. Оси и цели камер из РЕАЛЬНЫХ импортированных данных ----------
corners = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
lo = Vector(tuple(min(p[i] for p in corners) for i in range(3)))
hi = Vector(tuple(max(p[i] for p in corners) for i in range(3)))
size = hi - lo; ctr = (lo + hi) / 2
UP = Vector(tuple(1. if i == max(range(3), key=lambda k: size[k]) else 0. for i in range(3)))
H = float(size[max(range(3), key=lambda k: size[k])])
note(f"bbox после импорта: {list(lo)} .. {list(hi)}; "
     f"up выведен из самого длинного ребра = {list(UP)}, H={H:.4f}")
note("Границы — ОЦЕНКА по 8 углам локального bound_box × matrix_world, "
     "не точные границы деформированной геометрии")

HAND_KEYS = ("hand", "wrist", "palm", "кист")
hands = [pb for pb in arm.pose.bones
         if any(k in pb.name.lower() for k in HAND_KEYS)]
note(f"Кости-кандидаты в кисти: {[pb.name for pb in hands]}")
if len(hands) < 2:
    raise SystemExit("STOP HAND_BONE_NOT_FOUND: не нашли две кости кистей в реальном "
                     "Meshy-риге; камеры по условным координатам не наводим, "
                     "псевдодоказательство не выдаём. См. список имён костей в подписи.")

def world_head(pb): return arm.matrix_world @ pb.head
def world_tail(pb): return arm.matrix_world @ pb.tail
scene.frame_set(int(round(f0)))          # опорный кадр ДО измерения костей
bpy.context.view_layer.update()
SIDE = (world_head(hands[0]) - world_head(hands[1]))
SIDE -= UP * SIDE.dot(UP)
if SIDE.length < 1e-6:
    raise SystemExit("STOP: кости кистей совпали по горизонтали")
SIDE.normalize()
FWD = UP.cross(SIDE).normalized()
# разносим по знаку проекции на SIDE (а не по индексу в списке)
by_sign = {}
for pb in hands:
    s = 1 if (world_head(pb) - ctr).dot(SIDE) >= 0 else -1
    by_sign.setdefault(s, pb)
if len(by_sign) != 2:
    raise SystemExit("STOP: обе кости кистей попали в одну сторону")
sides = {(-1 if s < 0 else 1): ("left" if s < 0 else "right") for s in by_sign}
target, bone_of = {}, {}
for s, pb in by_sign.items():
    label = sides[-1 if s < 0 else 1]
    target[label] = (world_head(pb) + world_tail(pb)) / 2
    bone_of[label] = pb
note(f"Выведенные оси: up={list(UP)}, side={list(SIDE)}, fwd={list(FWD)} "
     "(из импортированных данных, не из спецификации glTF)")
for label in ("left", "right"):
    pb = bone_of[label]
    note(f"Цель \`{label}\` = кость \`{pb.name}\` в {list(target[label])}, "
         f"длина={pb.length:.4f}, родитель={pb.parent.name if pb.parent else '-'}")

# ---------- 5. Сцена рендера (объекты сцены создаём, модель не трогаем) ----------
world = scene.world or bpy.data.worlds.new("neutral")
scene.world = world; world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
if bg:
    bg.inputs[0].default_value = (0.62, 0.64, 0.67, 1); bg.inputs[1].default_value = 0.8
for i, offv in enumerate([-FWD * 2 + UP * 2, SIDE * 2 + UP * 1.4, FWD * 1.6 + UP]):
    ld = bpy.data.lights.new(f"L{i}", 'AREA'); ld.energy = 1100; ld.size = H * 1.4
    o = bpy.data.objects.new(f"L{i}", ld); scene.collection.objects.link(o)
    o.location = ctr + offv * H
    o.rotation_euler = (ctr - o.location).to_track_quat('-Z', 'Y').to_euler()

eng = {e.identifier for e in scene.render.bl_rna.properties['engine'].enum_items}
scene.render.engine = ('BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in eng else
                       'BLENDER_EEVEE' if 'BLENDER_EEVEE' in eng else 'CYCLES')
if scene.render.engine == 'CYCLES':
    scene.cycles.samples, scene.cycles.device = 16, 'CPU'
scene.render.film_transparent = False
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGB'
scene.render.resolution_percentage = 100
try: scene.view_settings.view_transform = 'Standard'
except Exception: pass

def camera(name, tgt, direction, scale):
    d = bpy.data.cameras.new(name); o = bpy.data.objects.new(name, d)
    scene.collection.objects.link(o)
    o.location = tgt + direction.normalized() * H * 2.2
    o.rotation_euler = (tgt - o.location).to_track_quat('-Z', 'Y').to_euler()
    d.type = 'ORTHO'; d.sensor_fit = 'VERTICAL'; d.ortho_scale = scale
    return o

BIG, FULL = (1600, 1600), (900, 1200)
expected = {}                          # имя -> (ожидаемый размер, кадр, смысл)
def plan(name, cam_obj, frame, res, meaning):
    expected[name + ".png"] = {"res": res, "frame": frame, "meaning": meaning}
    return (name + ".png", cam_obj, frame, res)

shots = []
full = camera("cam_full", ctr, -FWD, H * 1.15)
shots.append(plan("01_full_stand", full, int(round(f0)), FULL,
                  "общий план: подтверждение, что это Meshy-персонаж"))
for label in ("left", "right"):
    pb = bone_of[label]
    scale = max(pb.length * 6.0, (pb.parent.length if pb.parent else pb.length) * 3.0, H * 0.10)
    sign = -1 if label == "left" else 1
    for view, direction in (("front", -FWD), ("back", FWD),
                            ("three_quarter", -FWD + SIDE * sign * 0.45 + UP * 0.22)):
        c = camera(f"cam_{label}_{view}", target[label], direction, scale)
        shots.append(plan(f"02_{label}_{view}", c, int(round(f0)), BIG,
                          f"крупный план кисти {label}, кость {pb.name}"))
for i, f in enumerate(motion, 1):
    shots.append(plan(f"03_motion_{i:02d}_frame{f:04d}", full, f, FULL,
                      "кадр существующего клипа, общий план"))
for label in ("left", "right"):
    pb = bone_of[label]
    scale = max(pb.length * 6.0, (pb.parent.length if pb.parent else pb.length) * 3.0, H * 0.10)
    c = camera(f"cam_{label}_motion", target[label], -FWD, scale)
    shots.append(plan(f"04_motion_{label}_close", c, motion[1], BIG,
                      f"крупный план кисти {label} в движении"))

for name, cam_obj, frame, res in shots:
    scene.camera = cam_obj; scene.frame_set(frame)
    bpy.context.view_layer.update()
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.render.filepath = str(EV / name)
    bpy.ops.render.render(write_still=True)
    note(f"рендер: {name}, кадр {frame}, {res[0]}x{res[1]}")

# ---------- 6. GATE: число PNG, размеры, неподвижность ----------
def png_info(p):
    b = p.read_bytes()
    if len(b) < 1024 or b[:8] != b"\x89PNG\r\n\x1a\n" or b[12:16] != b"IHDR":
        raise SystemExit(f"STOP: {p.name} не является корректным PNG")
    w, h = struct.unpack(">II", b[16:24])
    return {"bytes": len(b), "w": w, "h": h, "sha256": hashlib.sha256(b).hexdigest()}

info, problems = {}, []
for name, meta in expected.items():
    p = EV / name
    if not p.exists():
        problems.append(f"нет файла {name}"); continue
    i = png_info(p); info[name] = i
    if (i["w"], i["h"]) != meta["res"]:
        problems.append(f"{name}: размер {i['w']}x{i['h']} != {meta['res']}")
extra = sorted(p.name for p in EV.glob("*.png") if p.name not in expected)
if extra: problems.append("лишние PNG: " + ", ".join(extra))
motion_names = [n for n in expected if n.startswith("03_motion_")]
hashes = [info[n]["sha256"] for n in motion_names if n in info]
if len(hashes) == 3 and len(set(hashes)) != 3:
    problems.append("три кадра движения попиксельно одинаковы — клип не виден")
if len(info) != len(expected):
    problems.append(f"получено {len(info)} PNG из {len(expected)} ожидаемых")

gate = {
    "pass": not problems,
    "expected": len(expected), "rendered": len(info), "problems": problems,
    "action_name": act.name, "action_slot": getattr(getattr(ad, 'action_slot', None), 'name', None),
    "keyframes": keys, "frame_range": [f0, f1], "frame_range_source": source,
    "motion_frames": motion, "pose_fingerprint_delta": delta,
    "motion_hashes_distinct": len(set(hashes)) == 3 if len(hashes) == 3 else None,
    "hand_bones": {k: bone_of[k].name for k in bone_of},
    "up_axis_from_imported_bbox": list(UP),
    "glb_sha256": SHA, "files": info,
}
(EV / "render_gate.json").write_text(json.dumps(gate, ensure_ascii=False, indent=2))
note("Смысл кадров: " + json.dumps({k: v["meaning"] for k, v in expected.items()},
                                  ensure_ascii=False))
(EV / "provenance.txt").write_text("\n".join(PROV) + "\n")
if problems:
    raise SystemExit("STOP RENDER_GATE_FAIL: " + "; ".join(problems))
print(f"MESHY_HAND_EVIDENCE_OK: {len(info)} PNG, Action \`{act.name}\`, "
      f"кадры {motion}, Δ позы {delta:.6f}, хэши движения различны, SHA {SHA[:16]}")
