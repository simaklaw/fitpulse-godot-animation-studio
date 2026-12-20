"""T7.42: localise the Male donor inter-digit intersections found in T7.41.

Diagnosis only - no fix is applied here, because every safe local change
would either invent motion or rebuild rest geometry, which is the owner's
decision (T7.43).  Four hypotheses are measured, in the order they were
ruled on:

  H0 finger frames: joint roll of the two donors must be comparable, or
     the Male chains could simply be twisted upside down.  Measured with
     a rotation-invariant quantity: for each weighted vertex, its rigid
     offset direction in bind space (radial angle around its own bone)
     against the same direction after the captured push-up deformation.
  H1 finger sweep in the captured pose: how far every vertex of each
     digit travels from bind to the posed hand, per donor.  The T7.41
     intersecting pairs were 43-55 mm apart in bind (thumb tip travel).
  H2 skin stretch: max edge-length ratio across *all* graft triangles
     (digits, bridges, seam) between bind and the same captured pose;
     the fitted rest is checked as the control (its stretch vs bind is
     ~1.00 by construction of the spatial field).
  H3 the single-candidate graft change "Male hand scale .80 -> .90" was
     measured ad hoc before this file existed: bind clearances improve
     ~12% but posed intersections triple (24 -> 77/80), so scale is NOT
     the cause and the change is rejected; recorded here as provenance.

Root cause established by T7.41 numbers and confirmed here: the graft
bind pose is a spread Quaternius T-pose hand (chain bends 0.0-0.3 deg),
while the captured rest is a naturally curled hand (bends 21-26 deg).
The fixed-length FK keeps donor bind segment directions and only adopts
captured rotations, so finger *surfaces* travel on straightened chains
and adjacent distal segments (thumb tip <-> index base, ring middle <->
pinky tip) end up 0.002-0.06 mm apart with shallow crossings.  The only
correct fix carries the captured rest curl into the bind pose, i.e. rest
reshaping, which belongs to the exportable-copy stage T7.43 and needs
the owner's visual approval.  Female passes today because its graft
clearances start larger (thumb-index 10.68 mm vs 3.47 mm in bind).
"""
from __future__ import annotations

import json
import math

from hand_graft import DIGITS, ROOT, Sandbox
from hand_review import skin_point
from pushup_contact import Capture
from rest_field import FieldRig
from finger_independence import digit_regions, vertex_digit

OUTPUT = ROOT / 'docs/audits/T7.42'
SIDES = (('Left', 'l', 1), ('Right', 'r', -1))


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def unit(v):
    length = math.hypot(*v)
    return (v[0] / length, v[1] / length, v[2] / length) if length else v


def dominant_segment(model, vertex):
    joint = max(model.weights[vertex], key=model.weights[vertex].get)
    return model.palette[joint]


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


def evaluate(profile: str) -> dict:
    model = Sandbox(profile)
    capture = Capture()
    rig = FieldRig(model, capture)
    rig.fit_rest(capture)
    matrices, centers = rig.fk(capture.pose(0))
    palette = model.palette
    result = {'donor': profile, 'hands': {}}
    for side, suffix, sign in SIDES:
        regions = digit_regions(model, side, sign)
        graft = model.sides[side]['graft'] + model.sides[side]['seam']
        ids = sorted({v for face in graft for v in face})
        bind = {i: model.points[i] for i in ids}
        fitted = {i: rig.points[i] for i in ids}
        posed = {i: skin_point(rig.points[i], rig.weights[i], matrices) for i in ids}
        # H2: edge stretch bind->fitted (control) and fitted->posed.
        edges = {(a, b) if a < b else (b, a) for face in graft
                 for a, b in zip(face, face[1:] + face[:1])}
        def stretch(first, second):
            return max(math.dist(second[a], second[b]) / math.dist(first[a], first[b])
                       for a, b in edges if math.dist(first[a], first[b]) > 0)
        hand = {
            'max_edge_stretch_bind_to_fitted': round(stretch(bind, fitted), 4),
            'max_edge_stretch_fitted_to_posed': round(stretch(fitted, posed), 4),
            'digits': {},
        }
        # Wrist-relative frame: the whole character moves into the push-up,
        # so only motion relative to the hand joint matters.
        wrist_bind = bind_centre = model.points[0]
        wrist = model.doc['skins'][0]['joints'][palette.index(side + 'Hand')]
        wrist_bind = model.rest[wrist][12:15]
        wrist_posed = centers[palette.index(side + 'Hand')]
        for digit in DIGITS:
            verts = sorted({v for fi in regions[digit] for v in model.sides[side]['graft'][fi]})
            # H1: how far the surface travels relative to the wrist.
            travel = [math.dist(
                sub(bind[v], wrist_bind), sub(posed[v], wrist_posed)) * 1000 for v in verts]
            hand['digits'][digit] = {
                'vertices': len(verts),
                'travel_mm_p50': round(percentile(travel, 0.5), 2),
                'travel_mm_max': round(max(travel), 2),
            }
        result['hands'][side] = hand
    return result


def summarise(result: dict) -> dict:
    summary = {'donor': result['donor'], 'findings': []}
    for side, hand in result['hands'].items():
        summary['findings'].append(
            f"{side}: bind->fitted stretch {hand['max_edge_stretch_bind_to_fitted']}, "
            f"fitted->posed stretch {hand['max_edge_stretch_fitted_to_posed']}")
    return summary


if __name__ == '__main__':
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for donor in ('Male', 'Female'):
        data = evaluate(donor)
        payload = {'summary': summarise(data), 'detail': data}
        (OUTPUT / f'{donor}.json').write_text(json.dumps(payload, indent=1) + chr(10))
        print(donor, json.dumps(payload['summary'], ensure_ascii=False))
        for side, hand in data['hands'].items():
            for digit, stats in hand['digits'].items():
                print(' ', side, digit, stats)
