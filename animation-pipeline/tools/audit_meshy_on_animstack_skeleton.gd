#!/usr/bin/env -S godot --headless --script
## Read-only audit: can Meshy geometry be rebound to the AnimStack skeleton?
extends SceneTree
func _initialize() -> void:
 var a := _args(OS.get_cmdline_user_args())
 for k in ["pack","target","map","report"]:
  if not a.has(k): push_error("missing --"+k); quit(2); return
 var packed := load(str(a.pack)) as PackedScene
 if packed == null: _fail(a,"AnimStack PackedScene load failed"); return
 var src := packed.instantiate(); root.add_child(src)
 var ss := _find_skeleton(src); var player := _find_player(src)
 if ss == null or player == null: _fail(a,"AnimStack Skeleton3D/AnimationPlayer missing"); return
 var doc := GLTFDocument.new(); var state := GLTFState.new()
 if doc.append_from_file(ProjectSettings.globalize_path(str(a.target)),state) != OK: _fail(a,"Meshy GLB import failed"); return
 var dst := doc.generate_scene(state); root.add_child(dst); await process_frame
 var ts := _find_skeleton(dst)
 if ts == null: _fail(a,"Meshy Skeleton3D missing"); return
 var map_doc = JSON.parse_string(FileAccess.get_file_as_string(str(a.map)))
 if typeof(map_doc) != TYPE_DICTIONARY: _fail(a,"Bone map JSON invalid"); return
 var source_index := {}; var target_index := {}
 for i in ss.get_bone_count(): source_index[str(ss.get_bone_name(i))] = i
 for i in ts.get_bone_count(): target_index[str(ts.get_bone_name(i))] = i
 var clip := _find_animation(player,str(a.get("anim-name","Unreal Take")))
 if clip == null: _fail(a,"Source animation clip not found"); return
 var track_paths: Array[String] = []
 for i in clip.get_track_count(): track_paths.append(str(clip.track_get_path(i)))
 var source_bones: Array = []; var finger_bones: Array = []; var finger_track_count := 0
 var tokens := ["thumb","index","middle","ring","pinky","finger"]
 for i in ss.get_bone_count():
  var name := str(ss.get_bone_name(i)); var pi := ss.get_bone_parent(i)
  var parent_name := "" if pi < 0 else str(ss.get_bone_name(pi))
  var tracks: Array[String] = []
  for path in track_paths:
   if path.ends_with(":"+name): tracks.append(path)
  var lower := name.to_lower(); var is_finger := false
  for token in tokens:
   if lower.contains(token): is_finger = true
  var item := {"name":name,"index":i,"parent":parent_name,"rest_local_origin":_vec(ss.get_bone_rest(i).origin),"rest_global_origin":_vec(ss.get_bone_global_rest(i).origin),"animation_tracks":tracks.size(),"track_paths":tracks}
  source_bones.append(item)
  if is_finger: finger_bones.append(item); finger_track_count += tracks.size()
 var pairs: Array = []; var missing_source: Array[String] = []; var missing_target: Array[String] = []
 for entry in map_doc.get("bone_map",[]):
  # Entries with ue=null are intentionally unmapped helper bones, not missing joints.
  var raw_target = entry.get("meshy", null); var raw_source = entry.get("ue", null)
  if raw_target == null or raw_source == null: continue
  var tn := str(raw_target); var sn := str(raw_source)
  if tn == "" or sn == "": continue
  var sok := source_index.has(sn); var tok := target_index.has(tn)
  if not sok: missing_source.append(sn)
  if not tok: missing_target.append(tn)
  var sp := ""; var tp := ""
  if sok:
   var p := ss.get_bone_parent(int(source_index[sn]))
   if p >= 0: sp = str(ss.get_bone_name(p))
  if tok:
   var p := ts.get_bone_parent(int(target_index[tn]))
   if p >= 0: tp = str(ts.get_bone_name(p))
  pairs.append({"meshy_bone":tn,"animstack_bone":sn,"source_exists":sok,"target_exists":tok,"source_parent":sp,"target_parent":tp,"parent_name_matches":sp==tp})
 var source_meshes := _mesh_inventory(src); var target_meshes := _mesh_inventory(dst)
 var map_ok := missing_source.is_empty() and missing_target.is_empty()
 var report := {
  "schema_version":1,"task":"T3.3_MESHY_ON_ANIMSTACK_SKELETON_READ_ONLY_AUDIT","read_only":true,
  "source_pack":str(a.pack),"target_glb":str(a.target),
  "animation":{"name":str(a.get("anim-name","Unreal Take")),"length_s":clip.length,"track_count":clip.get_track_count(),"track_paths":track_paths},
  "source_skeleton":{"bone_count":ss.get_bone_count(),"bones":source_bones,"finger_bone_count":finger_bones.size(),"finger_bones_with_animation_tracks":finger_track_count,"finger_bones":finger_bones},
  "target_skeleton":{"bone_count":ts.get_bone_count(),"bones":_bone_inventory(ts)},
  "bone_mapping":{"mapped_pairs":pairs.size(),"all_source_bones_present":missing_source.is_empty(),"all_target_bones_present":missing_target.is_empty(),"missing_source_bones":missing_source,"missing_target_bones":missing_target,"parent_name_match_count":_parent_match_count(pairs),"pairs":pairs},
  "mesh_inventory":{"animstack":source_meshes,"meshy":target_meshes},
  "assessment":{"mapped_skeleton_compatibility":"POTENTIALLY_COMPATIBLE" if map_ok else "BLOCKED_MISSING_BONES","finger_animation_available":finger_track_count>0,"geometry_rebind_performed":false,"skin_weights_modified":false,"animation_modified":false,"production_asset_created":false}
 }
 _write(str(a.report),report)
 print("T3.3 AUDIT ",report.assessment.mapped_skeleton_compatibility)
 print("BONES source=",ss.get_bone_count()," target=",ts.get_bone_count()," finger=",finger_bones.size()," finger_tracks=",finger_track_count)
 print("MAP pairs=",pairs.size()," missing source=",missing_source.size()," missing target=",missing_target.size())
 print("MISSING_SOURCE_BONES=",JSON.stringify(missing_source))
 print("MISSING_TARGET_BONES=",JSON.stringify(missing_target))
 print("T3.3_REPORT_JSON_BEGIN")
 print(JSON.stringify(report, "\\t"))
 print("T3.3_REPORT_JSON_END")
 # A completed audit is successful even when its compatibility verdict is BLOCKED.
 quit(0)
func _args(args:PackedStringArray)->Dictionary:
 var d := {}; var i := 0
 while i < args.size():
  if str(args[i]).begins_with("--") and i+1 < args.size(): d[str(args[i]).substr(2)] = args[i+1]; i += 2
  else: i += 1
 return d
func _find_skeleton(n:Node)->Skeleton3D:
 if n is Skeleton3D: return n
 for c in n.get_children():
  var found := _find_skeleton(c)
  if found != null: return found
 return null
func _find_player(n:Node)->AnimationPlayer:
 if n is AnimationPlayer: return n
 for c in n.get_children():
  var found := _find_player(c)
  if found != null: return found
 return null
func _find_animation(p:AnimationPlayer,wanted:String)->Animation:
 for ln in p.get_animation_library_list():
  var lib := p.get_animation_library(ln)
  for nm in lib.get_animation_list():
   if str(nm).to_lower().contains(wanted.to_lower()): return lib.get_animation(nm)
 return null
func _bone_inventory(s:Skeleton3D)->Array:
 var out:Array=[]
 for i in s.get_bone_count():
  var p:=s.get_bone_parent(i)
  out.append({"name":str(s.get_bone_name(i)),"index":i,"parent":"" if p<0 else str(s.get_bone_name(p)),"rest_local_origin":_vec(s.get_bone_rest(i).origin),"rest_global_origin":_vec(s.get_bone_global_rest(i).origin)})
 return out
func _mesh_inventory(n:Node)->Array:
 var out:Array=[]
 if n is MeshInstance3D:
  var m:=n as MeshInstance3D
  out.append({"path":str(n.get_path()),"surface_count":0 if m.mesh==null else m.mesh.get_surface_count(),"has_skin_resource":m.skin!=null,"skeleton_path":str(m.skeleton)})
 for c in n.get_children(): out.append_array(_mesh_inventory(c))
 return out
func _parent_match_count(pairs:Array)->int:
 var n:=0
 for p in pairs:
  if p.parent_name_matches: n+=1
 return n
func _vec(v:Vector3)->Array: return [v.x,v.y,v.z]
func _write(path:String,data:Dictionary)->void:
 var f:=FileAccess.open(path,FileAccess.WRITE)
 if f: f.store_string(JSON.stringify(data,"  "))
func _fail(a:Dictionary,msg:String)->void:
 push_error(msg); _write(str(a.get("report","out/audit.json")),{"verdict":"FAIL","error":msg}); quit(1)
