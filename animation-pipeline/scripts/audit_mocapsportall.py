"""Validate source/mocap-sportall/MANIFEST.json hashes (no Blender/Godot needed)."""
import hashlib, json, os, sys
ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "source", "mocap-sportall")
def main():
    m = json.load(open(os.path.join(ROOT, "MANIFEST.json")))
    bad = 0
    for f in m["files"]:
        p = os.path.join(os.path.dirname(ROOT), "..", f["path"]) if False else os.path.join(os.path.join(os.path.dirname(__file__),"..",".."), f["path"])
        if not os.path.exists(p): print("MISSING", f["path"]); bad+=1; continue
        h = hashlib.sha256(open(p,'rb').read()).hexdigest()
        if h != f["sha256"]: print("HASH MISMATCH", f["path"]); bad+=1
    print(f"checked {len(m['files'])} files, errors={bad}")
    return 1 if bad else 0
if __name__ == "__main__": sys.exit(main())
