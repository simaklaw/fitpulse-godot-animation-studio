import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import audit_raw_gltf_skin as mod


def build_glb(gltf: dict, bin_payload: bytes) -> bytes:
    json_bytes = json.dumps(gltf).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "
    while len(bin_payload) % 4 != 0:
        bin_payload += b"\x00"
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_payload)
    out = bytearray()
    out += struct.pack("<4sII", b"glTF", 2, total_len)
    out += struct.pack("<II", len(json_bytes), mod.CHUNK_JSON) + json_bytes
    out += struct.pack("<II", len(bin_payload), mod.CHUNK_BIN) + bin_payload
    return bytes(out)


def make_tube_tris(y0: float, z0: float, r: float, x0: float, x1: float, n: int = 8):
    import math
    tris = []
    for i in range(n):
        a0 = 2.0 * math.pi * i / n
        a1 = 2.0 * math.pi * (i + 1) / n
        p00 = (x0, y0 + r * math.cos(a0), z0 + r * math.sin(a0))
        p01 = (x0, y0 + r * math.cos(a1), z0 + r * math.sin(a1))
        p10 = (x1, y0 + r * math.cos(a0), z0 + r * math.sin(a0))
        p11 = (x1, y0 + r * math.cos(a1), z0 + r * math.sin(a1))
        tris.append((p00, p10, p11))
        tris.append((p00, p11, p01))
    return tris


class TestRawGltfSkinAudit(unittest.TestCase):
    def test_parse_glb_and_strided_ibm(self):
        # 2 joints under parent scaled by 0.01 (simulating Mixamo/Blender cm->m Armature)
        parent_s = [0.01, 0.01, 0.01]
        j0_local_t = [0.0, 100.0, 0.0]
        j1_local_t = [0.0, 30.0, 0.0]
        g0 = mod.mat_mul(mod.mat_from_trs([0, 0, 0], [0, 0, 0, 1], parent_s), mod.mat_from_trs(j0_local_t, [0, 0, 0, 1], [1, 1, 1]))
        g1 = mod.mat_mul(g0, mod.mat_from_trs(j1_local_t, [0, 0, 0, 1], [1, 1, 1]))
        ibm0 = mod.mat_inverse(g0)
        ibm1 = mod.mat_inverse(g1)

        # Pack IBMs with byteStride=72 (8 bytes padding per matrix) and byteOffset=4
        buf = bytearray(b"\xaa" * 4)
        for m in (ibm0, ibm1):
            buf += struct.pack("<16f", *m)
            buf += b"\x00" * 8

        gltf = {
            "asset": {"version": "2.0"},
            "scenes": [{"nodes": [0]}],
            "nodes": [
                {"name": "Armature", "scale": parent_s, "children": [1, 3]},
                {"name": "ForeArm", "translation": j0_local_t, "children": [2]},
                {"name": "Hand", "translation": j1_local_t},
                {"name": "MeshNode", "mesh": 0, "skin": 0},
            ],
            "skins": [{"name": "TestSkin", "joints": [1, 2], "inverseBindMatrices": 0}],
            "meshes": [{"name": "M", "primitives": [{"attributes": {}}]}],
            "accessors": [
                {"bufferView": 0, "byteOffset": 0, "componentType": 5126, "count": 2, "type": "MAT4"}
            ],
            "bufferViews": [
                {"buffer": 0, "byteOffset": 4, "byteLength": len(buf) - 4, "byteStride": 72}
            ],
            "buffers": [{"byteLength": len(buf)}],
        }
        raw = build_glb(gltf, bytes(buf))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "synthetic.glb"
            p.write_bytes(raw)
            rep = mod.audit_glb(p)

        self.assertTrue(rep["source_unchanged"])
        skin = rep["skins"][0]
        self.assertFalse(skin["ibm_meta"]["tightly_packed"])
        self.assertEqual(skin["ibm_meta"]["buffer_view_byte_stride"], 72)
        self.assertEqual(skin["ibm_meta"]["buffer_view_byte_offset"], 4)
        self.assertLess(skin["max_bind_pose_err_scene_space"], 1e-4)
        # With inverse(meshNodeGlobal) included under 0.01 scale, error explodes to ~99
        self.assertGreater(skin["max_bind_pose_err_with_inv_mesh"], 90.0)

    def test_cross_section_distinguishes_separated_tubes_from_single_tube(self):
        single = make_tube_tris(0.0, 0.0, 0.04, 0.0, 0.1, n=16)
        segs_single = mod.intersect_plane_x(single, 0.05)
        loops_single = mod.count_closed_loops_in_slice(segs_single, snap_m=0.001)
        self.assertEqual(len(loops_single), 1)

        four = []
        for k in range(4):
            four.extend(make_tube_tris(0.0, -0.06 + k * 0.04, 0.008, 0.0, 0.1, n=12))
        segs_four = mod.intersect_plane_x(four, 0.05)
        loops_four = mod.count_closed_loops_in_slice(segs_four, snap_m=0.001)
        self.assertEqual(len(loops_four), 4)


if __name__ == "__main__":
    unittest.main()
