"""T7.39: deterministic QA poses for independent finger flexion.

These are test poses for rig validation only (not animation content or production
keyframes). They rotate one finger chain at a time about its local X axis by a
fixed angle, verify that other fingers stay put, measure edge stretch and
inter-digit clearance, and render a side-by-side top-down sheet.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from hand_graft import DIGITS, ROOT, Sandbox, raw
from hand_review import mul, skin_point
from pushup_contact import png

OUTPUT = ROOT / 'docs/audits/T7.39'
ANGLE_DEG = 35.0


def rot_x(angle: float) -> list[float]:
    c, s = math.cos(angle), math.sin(angle)
    return [1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]


class FingerTester:
    def __init__(self, model: Sandbox):
        self.model = model
        self.palette = model.palette
        self.joints = model.doc['skins'][0]['joints']
        parents, local, _ = raw.compute_hierarchy(model.doc)
        self.parents = parents
        self.local = local

    def matrices(self, extra: dict[int, float]):
        local2 = {i: m[:] for i, m in self.local.items()}
        for j, ang in extra.items():
            local2[self.joints[j]] = mul(local2[self.joints[j]], rot_x(ang))
        glob: dict[int, list[float]] = {}

        def go(i: int) -> list[float]:
            if i in glob:
                return glob[i]
            p = self.parents[i]
            glob[i] = local2[i][:] if p is None else mul(go(p), local2[i])
            return glob[i]

        for i in self.local:
            go(i)
        return [mul(glob[self.joints[j]], self.model.ibm[j]) for j in range(len(self.palette))]

    def deform(self, extra: dict[int, float]):
        mats = self.matrices(extra)
        return {i: skin_point(self.model.points[i], self.model.weights[i], mats)
                for i in self.model.used}

    def owner(self, i: int):
        best = (0.0, None)
        for j, w in self.model.weights[i].items():
            if j >= 24:
                name = self.palette[j].split('_')[0]
                if w > best[0]:
                    best = (w, name)
        return best[1]

    def chain(self, digit: str, suffix: str) -> list[int]:
        return [j for j, n in enumerate(self.palette)
                if n.startswith(digit + '_') and n.endswith('_' + suffix)]

    def measure(self, angle_deg: float = ANGLE_DEG):
        base = self.deform({})
        rows = {}
        for digit in DIGITS:
            extra = {j: math.radians(angle_deg) for j in self.chain(digit, 'l')}
            pts = self.deform(extra)
            max_self = max_other = 0.0
            for i, p in pts.items():
                d = math.dist(p, base[i])
                o = self.owner(i)
                if o == digit:
                    max_self = max(max_self, d)
                elif o is not None:
                    max_other = max(max_other, d)
            max_ratio = 1.0
            for side in ('Left', 'Right'):
                for f in self.model.sides[side]['graft'] + self.model.sides[side]['seam']:
                    if all(self.owner(i) == digit for i in f):
                        for a, b in zip(f, f[1:] + f[:1]):
                            l0 = math.dist(base[a], base[b])
                            if l0 > 1e-7:
                                max_ratio = max(max_ratio, math.dist(pts[a], pts[b]) / l0)
            mine = [i for i, p in base.items() if p[0] > 0.78 and self.owner(i) == digit]
            others = [j for j, p in base.items() if p[0] > 0.78 and self.owner(j) not in (digit, None)]
            min_other = min((math.dist(pts[i], pts[j]) for i in mine for j in others), default=1.0)
            rows[digit] = dict(
                finger_vertex_count=len(mine),
                max_self_disp_mm=round(1000 * max_self, 2),
                max_other_disp_mm=round(1000 * max_other, 4),
                max_edge_ratio=round(max_ratio, 3),
                min_other_digit_dist_mm=round(1000 * min_other, 2),
            )
        return rows

    def render_panel(self, extra: dict[int, float]):
        mats = self.matrices(extra)
        points = {i: skin_point(self.model.points[i], self.model.weights[i], mats)
                  for i in self.model.used}
        W, H = 320, 320
        x0, x1, z0, z1 = 0.74, 0.945, -0.12, 0.06
        rows = [bytearray((18, 28, 42) * W) for _ in range(H)]
        cols = {
            'thumb': (247, 164, 70), 'index': (83, 196, 230), 'middle': (113, 216, 156),
            'ring': (188, 148, 248), 'pinky': (247, 119, 150),
        }

        def screen(i: int):
            p = points[i]
            return (int((p[0] - x0) / (x1 - x0) * (W - 1)),
                    int((p[2] - z0) / (z1 - z0) * (H - 1)), -p[1])

        depth = [[-1e9] * W for _ in range(H)]
        for f in self.model.sides['Left']['graft'] + self.model.sides['Left']['seam']:
            a, b, c = map(screen, f)
            det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(det) < 1e-8:
                continue
            dom = self.owner(f[0])
            color = cols.get(dom, (190, 200, 215))
            rgb = bytes(color)
            for yy in range(max(0, min(a[1], b[1], c[1])), min(H - 1, int(max(a[1], b[1], c[1]))) + 1):
                for xx in range(max(0, min(a[0], b[0], c[0])), min(W - 1, int(max(a[0], b[0], c[0]))) + 1):
                    w1 = ((b[0] - xx) * (c[1] - yy) - (b[1] - yy) * (c[0] - xx)) / det
                    w2 = ((c[0] - xx) * (a[1] - yy) - (c[1] - yy) * (a[0] - xx)) / det
                    w3 = 1.0 - w1 - w2
                    if min(w1, w2, w3) >= -1e-6:
                        z = w1 * a[2] + w2 * b[2] + w3 * c[2]
                        if z > depth[yy][xx]:
                            depth[yy][xx] = z
                            rows[yy][3 * xx:3 * xx + 3] = rgb
        return rows


def evaluate():
    model = Sandbox('Male')
    tester = FingerTester(model)
    poses = {
        'bind': {}, 'index': {}, 'thumb': {}, 'all': {},
    }
    poses = {'bind': {}, 'index+35': {j: math.radians(35) for j in tester.chain('index', 'l')},
             'thumb+35': {j: math.radians(35) for j in tester.chain('thumb', 'l')},
             'all+35': {j: math.radians(35) for j, n in enumerate(model.palette)
                        if j >= 24 and n.endswith('_l')}}
    panels = [tester.render_panel(extra) for extra in poses.values()]
    sheet = [b''.join(r1) for r1 in zip(*panels)]
    report = dict(donor='Male', angle_deg=ANGLE_DEG, poses=tester.measure(ANGLE_DEG))
    return report, png(sheet)


OUTPUT.mkdir(parents=True, exist_ok=True)
if __name__ == '__main__':
    report, image = evaluate()
    (OUTPUT / 'fingers.json').write_text(json.dumps(report, indent=1) + '\n')
    (OUTPUT / 'fingers.png').write_bytes(image)
    print(json.dumps(report, indent=1))
