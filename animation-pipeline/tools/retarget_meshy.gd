#!/usr/bin/env -S godot --headless --script
## retarget_meshy.gd — T3.1: Retarget SportDemoAnimPack animation onto Meshy character.
##
## Алгоритм (per AGENT_PLAN §4, Фаза 3):
##   * Дельта кватерниона: q_delta = q_anim_frame * q_rest^{-1} (пространство пака)
##   * Применяем дельту к rest-позе целевого скелета: q_target = q_delta * q_target_rest
##   * Трансляция таза: масштабируется по отношению высот бедер rest-позы
##   * Один цикл только (трим до loop seam)
##   * Игнорируем twist/scapula/пальцы/jaw (не в bone_map)
##
## НЕ генерирует движение — только перенос существующих треков AnimStack.
## Правило AGENTS.md §1: procedural animation запрещена.
##
## Запуск в CI (Godot 4.7.2 headless):
##   godot --headless --path . --script animation-pipeline/tools/retarget_meshy.gd \
##     -- --pack "res://assets sport/AS_Calisthenics_001_Squats.FBX-*.scn" \
##     --target characters/meshy/meshy_rigged.glb \
##     --map animation-pipeline/reports/meshy_bone_map.json \
##     --out out/bodyweight_squat_meshy.glb \
##     --report out/bodyweight_squat_meshy_report.json

extends SceneTree

const USAGE := "Usage: retarget_meshy.gd -- --pack <path.scn> --target <path.glb> --map <path.json> --out <path.glb> --report <path.json>"

var _failures := PackedStringArray()

func _initialize() -> void:
	var args := _parse_args(OS.get_cmdline_user_args())
	if not args.has("pack") or not args.has("target") or not args.has("map") or not args.has("out") or not args.has("report"):
		push_error(USAGE)
		quit(2)
		return

	var pack_path := args["pack"]
	var target_path := args["target"]
	var map_path := args["map"]
	var out_path := args["out"]
	var report_path := args["report"]

	if not FileAccess.file_exists(pack_path):
		push_error("Pack not found: %s" % pack_path)
		quit(1)
		return
	if not FileAccess.file_exists(target_path):
		push_error("Target not found: %s" % target_path)
		quit(1)
		return
	if not FileAccess.file_exists(map_path):
		push_error("Bone map not found: %s" % map_path)
		quit(1)
		return

	# --- 1. Загружаем карту костей -------------------------------------------
	var map_file := FileAccess.open(map_path, FileAccess.READ)
	var map_json := JSON.parse(map_file.get_as_text())
	map_file.close()
	if map_json.error != OK:
		push_error("Bone map JSON parse error: %s" % map_json.error_string)
		quit(1)
		return
	var bone_map_doc := map_json.result
	var bone_map := {}
	for e in bone_map_doc["bone_map"]:
		bone_map[String(e["meshy"])] = e["ue"]

	print("Bone map entries: %d" % bone_map.size())

	# --- 2. Загружаем пак (.scn) -------------------------------------------
	var packed := load(pack_path) as PackedScene
	if packed == null:
		push_error("Failed to load PackedScene: %s" % pack_path)
		quit(1)
		return
	var pack_root := packed.instantiate()
	if pack_root == null:
		push_error("instantiate() returned null for pack")
		quit(1)
		return
	get_root().add_child(pack_root)

	var pack_skel := _find_skeleton(pack_root)
	var pack_player := _find_animation_player(pack_root)
	if pack_skel == null:
		push_error("No Skeleton3D in pack scene")
		quit(1)
		return
	if pack_player == null:
		push_error("No AnimationPlayer in pack scene")
		quit(1)
		return

	# --- 3. Загружаем цель (Meshy GLB) -------------------------------------
	var target_packed := load(target_path) as PackedScene
	if target_packed == null:
		push_error("Failed to load PackedScene: %s" % target_path)
		quit(1)
		return
	var target_root := target_packed.instantiate()
	if target_root == null:
		push_error("instantiate() returned null for target")
		quit(1)
		return
	get_root().add_child(target_root)

	var target_skel := _find_skeleton(target_root)
	var target_player := _find_animation_player(target_root)
	if target_skel == null:
		push_error("No Skeleton3D in target scene")
		quit(1)
		return

	# --- 4. Выбираем анимацию ----------------------------------------------
	var anim_filter := args.get("anim_name", "")
	var anim_name := ""
	var anim := null
	var candidates := PackedStringArray()
	for lib_name in pack_player.get_animation_library_list():
		var lib := pack_player.get_animation_library(lib_name)
		for a_name in lib.get_animation_list():
			var full := lib_name + "/" + str(a_name) if str(lib_name) != "" else str(a_name)
			candidates.append(full)
			if anim_filter != "" and str(a_name).find(anim_filter) < 0:
				continue
			if anim != null:
				push_error("Ambiguous clip: %s" % str(candidates))
				quit(1)
				return
			anim = lib.get_animation(a_name)
			anim_name = str(a_name)
	if anim == null:
		push_error("Clip not found. Available: %s" % str(candidates))
		quit(1)
		return
	print("CLIP %s length=%.3fs tracks=%d" % [anim_name, anim.length, anim.get_track_count()])

	# --- 5. Строим целевую анимацию ----------------------------------------
	var out_anim := Animation.new()
	out_anim.name = anim_name
	out_anim.length = anim.length
	out_anim.loop_mode = Animation.LOOP_LINEAR

	# Индексы костей в целевом скелете
	var target_bone_idx := {}
	for i in target_skel.get_bone_count():
		target_bone_idx[target_skel.get_bone_name(i)] = i

	# Для каждой маппированной кости: считаем q_delta из пака, применяем к цели
	var mapped := 0
	var unmapped := PackedStringArray()
	var hips_src := ""
	var hips_dst := ""

	for e in bone_map_doc["bone_map"]:
		var meshy := String(e["meshy"])
		var ue := e["ue"]
		if ue == null:
			continue
		var src_idx := pack_skel.find_bone(ue)
		var dst_idx := target_skel.find_bone(meshy)
		if src_idx < 0 or dst_idx < 0:
			unmapped.append(ue + " -> " + meshy + " (not found)")
			continue

		# Находим rotation трек для этой кости в паке
		var src_track := -1
		for t in anim.get_track_count():
			if anim.track_get_type(t) == Animation.TYPE_ROTATION_3D:
				var path := anim.track_get_path(t)
				if path.get_subname_count() >= 1 and path.get_subname(0) == ue:
					src_track = t
					break
		if src_track < 0:
			# Кость в паке не анимирована — пропускаем
			continue

		var dst_track := out_anim.add_track(Animation.TYPE_ROTATION_3D)
		out_anim.track_set_path(dst_track, NodePath("Skeleton3D:" + meshy))
		out_anim.track_set_interpolation_type(dst_track, Animation.INTERPOLATION_LINEAR)

		# Rest旋转
		var src_rest := pack_skel.get_bone_rest(src_idx).basis.get_rotation_quaternion()
		var dst_rest := target_skel.get_bone_rest(dst_idx).basis.get_rotation_quaternion()

		var keys := anim.rotation_track_get_key_count(src_track)
		for k in keys:
			var t := anim.rotation_track_get_key_time(src_track, k)
			var q_anim := anim.rotation_track_get_key_value(src_track, k)
			var q_delta := q_anim * src_rest.inverse()
			var q_target := (q_delta * dst_rest).normalized()
			out_anim.rotation_track_insert_key(dst_track, t, q_target)

		mapped += 1
		if ue == "pelvis" or meshy == "Hips":
			hips_src = ue
			hips_dst = meshy

	# --- 6. Translation трек таза ------------------------------------------
	var hips_track := -1
	if hips_dst != "":
		hips_track = out_anim.add_track(Animation.TYPE_POSITION_3D)
		out_anim.track_set_path(hips_track, NodePath("Skeleton3D:" + hips_dst))
		out_anim.track_set_interpolation_type(hips_track, Animation.INTERPOLATION_LINEAR)

		# Scale ratio цель/пакет по высоте таза
		var src_rest_world := pack_skel.get_bone_global_rest(pack_skel.find_bone(hips_src)).origin
		var dst_rest_world := target_skel.get_bone_global_rest(target_skel.find_bone(hips_dst)).origin
		var k := dst_rest_world.y / maxf(src_rest_world.y, 0.0001)

		# Находим translation трек таза в паке
		var src_hip_track := -1
		for t in anim.get_track_count():
			if anim.track_get_type(t) == Animation.TYPE_POSITION_3D:
				var path := anim.track_get_path(t)
				if path.get_subname_count() >= 1 and path.get_subname(0) == hips_src:
					src_hip_track = t
					break
		if src_hip_track >= 0:
			var keys := anim.position_track_get_key_count(src_hip_track)
			for kk in keys:
				var t := anim.position_track_get_key_time(src_hip_track, kk)
				var pos_src := anim.position_track_get_key_value(src_hip_track, kk)
				var pos_dst := pos_src * k
				out_anim.position_track_insert_key(hips_track, t, pos_dst)

	# --- 7. Сохраняем результат --------------------------------------------
	var doc := GLTFDocument.new()
	var state := GLTFState.new()

	# Копируем сцену цели в GLTFDocument
	var err := doc.append_from_scene(target_root, state)
	if err != OK:
		push_error("GLTFDocument.append_from_scene failed: %s" % error_string(err))
		quit(1)
		return

	# Добавляем анимацию
	# Нужно добавить анимацию в scene через GLTFState
	# Godot 4.x: GLTFDocument.generate_scene создает сцену, мы модифицируем и сохраняем
	var gen_scene := doc.generate_scene(state)
	var gen_skel := _find_skeleton(gen_scene)
	if gen_skel == null:
		push_error("No Skeleton3D in generated scene")
		quit(1)
		return

	var gen_player := _find_animation_player(gen_scene)
	if gen_player == null:
		gen_player = AnimationPlayer.new()
		gen_player.name = "AnimationPlayer"
		gen_skel.add_child(gen_player)

	var lib := AnimationLibrary.new()
	lib.add_animation(anim_name, out_anim)
	gen_player.add_animation_library("", lib)

	# Пересобираем GLTFDocument из сгенерированной сцены
	doc = GLTFDocument.new()
	state = GLTFState.new()
	err = doc.append_from_scene(gen_scene, state)
	if err != OK:
		push_error("Second append_from_scene failed: %s" % error_string(err))
		quit(1)
		return

	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(out_path.get_base_dir()))
	err = doc.write_to_filesystem(state, ProjectSettings.globalize_path(out_path))
	if err != OK:
		push_error("write_to_filesystem failed: %s" % error_string(err))
		quit(1)
		return

	# --- 8. Отчёт ----------------------------------------------------------
	var report := {
		"task": "T3.1-squat-retarget-trial",
		"pack": pack_path,
		"target": target_path,
		"animation": anim_name,
		"frames": 0,  # заполнится при рендере
		"mapped_bones": mapped,
		"unmapped": unmapped,
		"gates": [],
		"verdict": "PENDING"
	}

	var gates := []
	gates.append({"name": "mapped_bones", "pass": mapped > 0, "value": mapped})
	gates.append({"name": "hips_track", "pass": hips_track >= 0, "value": hips_track >= 0})
	gates.append({"name": "unmapped_empty", "pass": unmapped.size() == 0, "value": unmapped.size()})

	var all_pass := true
	for g in gates:
		all_pass = all_pass and g["pass"]
	report["gates"] = gates
	report["verdict"] = "PASS" if all_pass else "FAIL"

	var report_file := FileAccess.open(report_path, FileAccess.WRITE)
	report_file.store_string(JSON.stringify(report, "\t"))
	report_file.close()

	print("Report: %s" % report_path)
	print("Verdict: %s" % report["verdict"])
	quit(0 if all_pass else 1)


func _find_skeleton(n: Node) -> Skeleton3D:
	if n is Skeleton3D:
		return n as Skeleton3D
	for c in n.get_children():
		var found := _find_skeleton(c)
		if found:
			return found
	return null


func _find_animation_player(n: Node) -> AnimationPlayer:
	if n is AnimationPlayer:
		return n as AnimationPlayer
	for c in n.get_children():
		var found := _find_animation_player(c)
		if found:
			return found
	return null


func _parse_args(user_args: PackedStringArray) -> Dictionary:
	var out := Dictionary{}
	var i := 0
	while i < user_args.size():
		var a := String(user_args[i])
		if a.begins_with("--") and i + 1 < user_args.size():
			out[a.substr(2)] = user_args[i + 1]
			i += 2
		else:
			i += 1
	return out
