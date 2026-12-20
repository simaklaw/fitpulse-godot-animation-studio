"""T7.43 stage 1: rebind experiment - measured, then REJECTED (see below).

Hypothesis: the push-up overlaps come from the straightened T-pose bind
(chain bends 0.0-0.3 deg, T7.42) versus the curled captured rest
(21-26 deg), so moving the bind globals of every wrist/finger joint to
the wrist-local image of *captured* push-up frame 0 (real AnimStack
data) and inverting the per-vertex skin blend to preserve that posed
surface exactly should remove them.

Result: posed surfaces are preserved (rebind error 0.0001 mm), which by
construction keeps the posed overlaps identical (Male 24/37 + 12) - a
rebind cannot fix an overlap that exists in the deformed surface itself.
Worse, the new curled bind jams neighbouring fingers together: 121
index-middle and 37 middle-ring intersections in bind for BOTH donors,
even though Female was clean before.  The defect therefore lives in the
donor hand *shape* (straight moulded fingers whose surfaces coincide
once posed on the curled captured chains), not in the bind choice.

This experiment is kept as evidence: it proves no bind/IBM reassignment
can clear the overlaps; the donor geometry itself must change (owner
decision: re-moulded fingers or a different CC0 source).  Nothing here
is consumed by the pipeline and the production GLB is never touched.
"""
from __future__ import annotations

import hashlib
import json
import math

import audit_raw_gltf_skin as raw
from hand_graft import DIGITS, ROOT, Sandbox, require
from hand_review import skin_point
from pushup_contact import Capture
from rest_field import FieldRig
from finger_independence import digit_regions, surface_audit, weight_isolation

OUTPUT = ROOT / 'docs/audits/T7.43'
SIDES = (('Left', 'l', 1), ('Right', 'r', -1))
FINGER_FIRST = 24


def apply_point(matrix, point):
    return (matrix[0] * point[0] + matrix[4] * point[1] + matrix[8] * point[2] + matrix[12],
            matrix[1] * point[0] + matrix[5] * point[1] + matrix[9] * point[2] + matrix[13],
            matrix[2] * point[0] + matrix[6] * point[1] + matrix[10] * point[2] + matrix[14])


def linear_part(matrix):
    out = list(matrix)
    out[12:15] = [0.0, 0.0, 0.0]
    return out


def translation(point):
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0,
            float(point[0]), float(point[1]), float(point[2]), 1]


def rotation_about(pivot, old_global, new_global):
    """Rigid map carrying old basis to new basis around a fixed pivot."""
    delta = raw.mat_mul(linear_part(new_global), raw.mat_inverse(linear_part(old_global)))
    return raw.mat_mul(translation(pivot), raw.mat_mul(delta, translation([-c for c in pivot])))


def blend_matrix(matrices, row):
    out = [0.0] * 16
    for joint, weight in row.items():
        matrix = matrices[joint]
        for index in range(16):
            out[index] += weight * matrix[index]
    return out


def quat_from_matrix(matrix):
    """Rotation quaternion (x, y, z, w) from a column-major 3x3."""
    m00, m10, m20 = matrix[0], matrix[1], matrix[2]
    m01, m11, m21 = matrix[4], matrix[5], matrix[6]
    m02, m12, m22 = matrix[8], matrix[9], matrix[10]
    trace = m00 + m11 + m22
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        quat = ((m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s, 0.25 * s)
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2
        quat = (0.25 * s, (m01 + m10) / s, (m02 + m20) / s, (m21 - m12) / s)
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2
        quat = ((m01 + m10) / s, 0.25 * s, (m12 + m21) / s, (m02 - m20) / s)
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2
        quat = ((m02 + m20) / s, (m12 + m21) / s, 0.25 * s, (m10 - m01) / s)
    norm = math.hypot(*quat)
    return tuple(round(value / norm, 8) for value in quat)


class ExportRig:
    """Fitted rig whose finger bind carries the captured frame-0 curl."""

    def __init__(self, profile: str):
        self.profile = profile
        self.model = Sandbox(profile)
        self.capture = Capture()
        self.rig = FieldRig(self.model, self.capture)
        self.rig.fit_rest(self.capture)
        self.palette = self.model.palette
        self.skin, self.centers = self.rig.fk(self.capture.pose(0))
        self.fitted_globals = {j: raw.mat_inverse(self.rig.ibm[j])
                                 for j in range(len(self.palette))}
        self.posed_globals = {j: raw.mat_mul(self.skin[j], raw.mat_inverse(self.rig.ibm[j]))
                               for j in range(len(self.palette))}
        self.new_globals = dict(self.fitted_globals)
        self.points = dict(enumerate(self.rig.points))
        self.evidence = {}
        for side, suffix, _sign in SIDES:
            self._rebase(side, suffix)
        self.new_ibm = {j: raw.mat_inverse(self.new_globals[j])
                        for j in range(len(self.palette))}

    def _rebase(self, side: str, suffix: str) -> None:
        wrist = self.palette.index(side + 'Hand')
        pivot = self.fitted_globals[wrist][12:15]
        rebase = {wrist} | {j for j in range(FINGER_FIRST, len(self.palette))
                            if self.palette[j].endswith('_' + suffix)}
        moved = {}
        for joint in rebase:
            carry = rotation_about(pivot, self.fitted_globals[joint], self.posed_globals[joint])
            moved[joint] = raw.mat_mul(carry, self.fitted_globals[joint])
            self.new_globals[joint] = moved[joint]
        # Skin matrices of the captured pose under the NEW bind.
        new_skin = {}
        for joint in range(len(self.palette)):
            target = self.new_globals[joint]
            new_skin[joint] = raw.mat_mul(self.posed_globals[joint], raw.mat_inverse(target))
        graft = self.model.sides[side]['graft'] + self.model.sides[side]['seam']
        ids = sorted({v for face in graft for v in face})
        max_error = max_shift = 0.0
        for vertex in ids:
            row = self.rig.weights[vertex]
            posed = skin_point(self.rig.points[vertex], row, self.skin)
            inverse = raw.mat_inverse(blend_matrix(new_skin, row))
            new_point = apply_point(inverse, posed)
            replay = skin_point(new_point, row, new_skin)
            max_error = max(max_error, math.dist(posed, replay))
            max_shift = max(max_shift, math.dist(self.rig.points[vertex], new_point))
            self.points[vertex] = new_point
        require(max_error * 1000 < 0.01, f'{side} rebind error {max_error * 1000} mm')
        self.evidence[side] = {
            'rebased_vertices': len(ids),
            'max_rebind_error_mm': round(max_error * 1000, 4),
            'max_bind_vertex_shift_mm': round(max_shift * 1000, 2),
        }

    def pose_skin(self, moment: float):
        """Skin matrices for a captured moment under the new bind."""
        skin, _ = self.rig.fk(self.capture.pose(moment))
        return {j: raw.mat_mul(raw.mat_mul(skin[j], raw.mat_inverse(self.rig.ibm[j])),
                               self.new_ibm[j]) for j in range(len(self.palette))}

    def bind_bends(self) -> dict:
        def bend(digit, suffix):
            centre = {n: self.new_globals[self.palette.index(n)][12:15] for n in
                      (f'{digit}_01_{suffix}', f'{digit}_02_{suffix}', f'{digit}_03_{suffix}')}
            a = [y - x for x, y in zip(centre[f'{digit}_01_{suffix}'], centre[f'{digit}_02_{suffix}'])]
            b = [y - x for x, y in zip(centre[f'{digit}_02_{suffix}'], centre[f'{digit}_03_{suffix}'])]
            cosine = sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b))
            return round(math.degrees(math.acos(max(-1.0, min(1.0, cosine)))), 1)
        return {side: {digit: bend(digit, suffix) for digit in DIGITS}
                for side, suffix, _sign in SIDES}


def evaluate(profile: str) -> dict:
    rig = ExportRig(profile)
    model = rig.model
    moments = {'004_start': 0.0, '004_mid': rig.capture.duration / 2,
               '004_end': rig.capture.duration}
    result = {'donor': profile, 'bind_bends_deg': rig.bind_bends(), 'hands': {}}
    for side, suffix, sign in SIDES:
        regions = digit_regions(model, side, sign)
        hand = {
            'evidence': rig.evidence[side],
            'weights': weight_isolation(model, side, suffix, regions),
            'bind_surface': surface_audit(model, side, regions, rig.points, 'new_bind'),
            'posed_surface': {},
        }
        for label, moment in moments.items():
            skin = rig.pose_skin(moment)
            graft_ids = {v for f in model.sides[side]['graft'] for v in f}
            posed = dict(rig.points)
            for vertex in graft_ids:
                posed[vertex] = skin_point(rig.points[vertex], rig.rig.weights[vertex], skin)
            hand['posed_surface'][label] = surface_audit(model, side, regions, posed, label)
        result['hands'][side] = hand
    return result


def summarise(result: dict) -> dict:
    failures = []
    for side, hand in result['hands'].items():
        for digit, data in hand['weights'].items():
            if data['other_finger_share_pct'] != 0.0 or data['mixed_digit_vertices']:
                failures.append(f'{side} {digit}: weights regressed')
        for group in ('bind_surface',):
            for pair, data in hand[group].items():
                if data['intersections']:
                    failures.append(f'{side} {pair} new_bind: {data["intersections"]} intersections')
        for label, pairs in hand['posed_surface'].items():
            for pair, data in pairs.items():
                if data['intersections']:
                    failures.append(f'{side} {pair} {label}: {data["intersections"]} intersections')
    return {'donor': result['donor'], 'failures': failures}


if __name__ == '__main__':
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for donor in ('Male', 'Female'):
        data = evaluate(donor)
        payload = {'summary': summarise(data), 'detail': data}
        (OUTPUT / f'{donor}.json').write_text(json.dumps(payload, indent=1) + chr(10))
        print(donor, json.dumps(payload['summary'], ensure_ascii=False))
    print('production glb sha:', hashlib.sha256(
        (ROOT / 'characters/meshy/meshy_rigged.glb').read_bytes()).hexdigest())
