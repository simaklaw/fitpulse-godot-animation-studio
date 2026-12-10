
#!/usr/bin/env python3
"""Build a source->target bone map for any Mixamo-style humanoid rig.

The map is consumed by animation-pipeline/tools/t35_retarget_rig.gd.

Source rig  : AnimStack mocap skeleton (161 bones, "assets sport/*.scn").
Target rig  : any humanoid rig whose joints follow the UE/Quaternius/Mixamo
              naming convention (root, pelvis, spine_01.., neck_01, Head,
              clavicle_l, upperarm_l, lowerarm_l, hand_l, index_01_l,
              ..., thigh_l, calf_l, foot_l, ball_l).

Rules (documented so the map is auditable):
  * exact name match for root/pelvis/limbs;
  * spine chain mapped 1:1 (source spine_01/02/03 drive target
    spine_01/02/03) so the parent chain of every mapped bone matches on both
    sides; compressing the 5-bone source spine breaks the parent relation and
    tilts the torso;
  * finger chains: source <f>_metacarpal/01/02/03 drive target
    <f>_01/02/03/04_leaf, so the tip bone of every finger is driven;
  * target joints without a source counterpart stay at rest (ue = null).
"""
import argparse, hashlib, json, os, sys


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def gltf_joint_names(path):
    with open(path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    if "skins" not in doc:
        raise SystemExit("target has no skins: " + path)
    names = []
    for skin in doc["skins"]:
        for idx in skin["joints"]:
            names.append(doc["nodes"][idx].get("name", ""))
    return names


def glb_joint_names(path):
    import struct
    data = open(path, "rb").read()
    jl, = struct.unpack("<I", data[12:16])
    doc = json.loads(data[20:20 + jl].decode("utf-8"))
    names = []
    for skin in doc.get("skins", []):
        for idx in skin["joints"]:
            names.append(doc["nodes"][idx].get("name", ""))
    return names


def target_joint_names(path):
    if path.lower().endswith(".glb"):
        return glb_joint_names(path)
    return gltf_joint_names(path)


def build_pairs(target_names, source_names):
    src = set(source_names)
    pairs = {}

    def put(target, source):
        if target in pairs:
            return
        if source is not None and source not in src:
            return
        pairs[target] = source

    put("root", "root")
    put("pelvis", "pelvis")
    # Strict 1:1 along the spine so the parent chain of every mapped bone
    # matches on both sides. Compressing the 5-bone source spine into the
    # 3-bone target spine breaks the parent relation and tilts the torso.
    put("spine_01", "spine_01")
    put("spine_02", "spine_02")
    put("spine_03", "spine_03")
    put("neck_01", "neck_01")
    put("Head", "head")
    for side in ("l", "r"):
        for bone in ("clavicle", "upperarm", "lowerarm", "hand"):
            put("%s_%s" % (bone, side), "%s_%s" % (bone, side))
        for finger in ("index", "middle", "ring", "pinky"):
            put("%s_01_%s" % (finger, side), "%s_metacarpal_%s" % (finger, side))
            put("%s_02_%s" % (finger, side), "%s_01_%s" % (finger, side))
            put("%s_03_%s" % (finger, side), "%s_02_%s" % (finger, side))
            put("%s_04_leaf_%s" % (finger, side), "%s_03_%s" % (finger, side))
        put("thumb_01_%s" % side, "thumb_01_%s" % side)
        put("thumb_02_%s" % side, "thumb_02_%s" % side)
        put("thumb_03_%s" % side, "thumb_03_%s" % side)
        # The target thumb has one extra tip link; the source distal thumb bone
        # drives it so the fingertip keeps curling instead of staying rigid.
        put("thumb_04_leaf_%s" % side, "thumb_03_%s" % side)
        for bone in ("thigh", "calf", "foot", "ball"):
            put("%s_%s" % (bone, side), "%s_%s" % (bone, side))
    return pairs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-bones", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    source_names = json.load(open(args.source_bones, encoding="utf-8"))
    if isinstance(source_names, dict):
        source_names = source_names.get("source_bone_names", [])
    target_names = target_joint_names(args.target)
    pairs = build_pairs(target_names, source_names)

    entries = []
    for name in target_names:
        entries.append({
            "meshy": name,
            "ue": pairs.get(name),
            "chain": name.split("_")[0],
        })
    mapped = [e for e in entries if e["ue"]]
    unmapped_target = [e["meshy"] for e in entries if not e["ue"]]
    used_source = set(e["ue"] for e in mapped)
    unused_source = sorted(set(source_names) - used_source)

    target_hash = sha256_file(args.target)
    side_carrier = os.path.splitext(args.target)[0] + ".bin"
    doc = {
        "schema_version": 1,
        "task": "T3.5_RETARGET_RIG",
        "target_gltf_path": args.target,
        "target_gltf_sha256": target_hash,
        "target_glb_sha256": target_hash,
        "target_joint_count": len(target_names),
        "expected_joint_count": len(target_names),
        "target_hips_bone": "pelvis" if "pelvis" in target_names else "Hips",
        "target_root_bone": target_names[0] if target_names else "root",
        "rotation_transfer": "full quaternion swing+twist using one world-space rest offset per mapped bone",
        "translation_transfer": "pelvis displacement applied to the target root bone, unit-normalised by pelvis height ratio",
        "scale_transfer": "none",
        "require_finger_bones": True,
        "expected_mapped_count": len(mapped),
        "expected_joint_names": target_names,
        "bone_map": entries,
        "unmapped_target_joints": unmapped_target,
        "unused_source_bones": unused_source,
        "conditions": [
            "Motion comes only from the source mocap clip tracks; no procedural keys, no IK, no wrist override.",
            "Every target joint is enumerated exactly once; joints without a source counterpart stay at rest.",
            "Finger bones of the target rig are driven from the source finger chains.",
        ],
    }
    if os.path.exists(side_carrier):
        doc["target_bin_sha256"] = sha256_file(side_carrier)
        doc["target_bin_path"] = os.path.basename(side_carrier)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, ensure_ascii=False)
    print("MAP_WRITTEN %s joints=%d mapped=%d unmapped_target=%s" % (
        args.out, len(target_names), len(mapped), unmapped_target))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump({"target": args.target, "joints": len(target_names), "mapped": len(mapped),
                       "unmapped_target": unmapped_target, "unused_source_count": len(unused_source)}, fh, indent=1)


if __name__ == "__main__":
    main()
