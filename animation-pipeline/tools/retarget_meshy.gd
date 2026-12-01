#!/usr/bin/env -S godot --headless --script
## retarget_meshy.gd — T3.2: quaternion-delta + anatomical wrist orientation.
## НЕ генерирует движение. Кисти: оси ладони/пальцев из source finger bones.
## Retarget: godot --headless --path . --script animation-pipeline/tools/retarget_meshy.gd --
##   --pack "res://assets sport/AS_...scn" --anim-name Squats --target characters/meshy/meshy_rigged.glb
##   --map animation-pipeline/reports/meshy_bone_map.json --out out/squat.glb --report out/report.json
## Preview:  ... --render out/squat.glb --render-dir out/frames [--preview-fps 15]
extends SceneTree
const FPS := 30.0

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	if a.has("render"): await _render(a)
	else: await _retarget(a)

func _retarget(a: Dictionary) -> void:
	for k in ["pack","target","map","out","report"]:
		if not a.has(k): push_error("missing --%s"%k); quit(2); return
	var rep: Dictionary = {"task":"T3.2","pack":a["pack"],"target":a["target"]}
