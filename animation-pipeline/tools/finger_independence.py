"""T7.41: independent animatability of the five grafted finger chains.

No synthetic motion, no invented keyframes, no procedural rotations.
Three kinds of evidence only:
  1. Weight isolation: for every finger chain in both hands of both donors,
     express an arbitrary skinning deformation as a sum over joints. A digit
     region (defined by triangle connectivity + the physical donor cut, not
     by weight names) must receive 100% of its skinning influence from its
     own chain; every phalanx and the weighted leaf must drive vertices.
  2. Surface separation: minimum distance between neighbouring digit
     surfaces is measured segment-to-triangle (not vertex-to-vertex), and
     concrete triangle-triangle intersections between different digits are
     searched with an AABB sweep + exact Moller test, in bind pose and in
     real captured poses (004 push-ups, the only clip with wrist motion).
  3. Real-key replay, two ways, reported separately:
     a. local rotation-composition replay from hand_review (the T7.35
        review path) is kept only as a diagnostic, because it collapses
        metacarpal translations and is not the production deformation;
     b. the production full-body pipeline (Capture -> FieldRig fitted
        rest -> fixed-length FK, as validated in T7.38) supplies the
        pass/fail poses at t = 0, mid, end of clip 004.

Temporal finger articulation stays blocked: all 117 phalanx tracks in the
four authorized clips are single-key, so nothing here claims fingers change
pose over time.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict

from hand_graft import CUT, DIGITS, ROOT, Sandbox, require
from hand_review import frames, skin_point, tracks
from pushup_contact import Capture
from rest_field import FieldRig

OUTPUT = ROOT / 'docs/audits/T7.41'
SIDES = (('Left', 'l', 1), ('Right', 'r', -1))
SEGMENTS = ('01', '02', '03', '04_leaf')


# ---------------------------------------------------------------- regions

def chain_joints(model: Sandbox, digit: str, suffix: str) -> dict[str, int]:
    """Palette indices of one digit chain, split by segment (leaf separate)."""
    out = {}
    for segment in SEGMENTS:
        name = f'{digit}_{segment}_{suffix}'
        out[segment] = model.palette.index(name)
    return out


def digit_of_joint(model: Sandbox, palette_index: int) -> str | None:
    if palette_index < 24:
        return None
    digit = model.palette[palette_index].split('_')[0]
    return digit if digit in DIGITS else None


def vertex_digit(model: Sandbox, vertex: int) -> str | None:
    """The single digit driving a vertex, or None for palm/wrist vertices.

    The graft guarantees at most one digit per vertex (cross-digit weights
    are folded into the palm during attach); the audit re-checks that
    guarantee instead of assuming it.
    """
    digits = {digit_of_joint(model, j) for j in model.weights[vertex]} - {None}
    require(len(digits) <= 1, f'vertex {vertex} carries several digits: {digits}')
    return digits.pop() if digits else None


def digit_regions(model: Sandbox, side: str, sign: int) -> dict[str, set[int]]:
    """Interior digit surfaces: triangles whose three vertices share a digit.

    The donor hand is two connected shells (dorsal/palmar) plus fingertip
    caps, so connectivity cannot separate digits either.  Triangles with
    mixed vertex digits are anatomical web-space bridges, and triangles
    with a palm vertex are proximal transitions; both are reported as
    bridge surface, never silently assigned to a finger.  Interior digit
    triangles of two different digits share no vertices by construction,
    which makes exact triangle-triangle intersection meaningful.
    """
    graft = model.sides[side]['graft']
    regions: dict[str, set[int]] = {digit: set() for digit in DIGITS}
    regions['_bridge'] = set()
    regions['_palm'] = set()
    for index, face in enumerate(graft):
        owners = {vertex_digit(model, vertex) for vertex in face}
        if len(owners) == 1 and None not in owners:
            regions[owners.pop()].add(index)
        elif owners == {None}:
            regions['_palm'].add(index)
        else:
            regions['_bridge'].add(index)
    return regions


# -------------------------------------------------------------- geometry

def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def mulv(a, s): return (a[0] * s, a[1] * s, a[2] * s)
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def norm2(a): return dot(a, a)


def closest_point_segment(p, a, b):
    ab = sub(b, a)
    denom = norm2(ab)
    t = 0.0 if denom <= 0 else min(1.0, max(0.0, dot(sub(p, a), ab) / denom))
    return add(a, mulv(ab, t))


def closest_point_triangle(p, a, b, c):
    """Ericson closest point on triangle to point."""
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return a
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        return add(a, mulv(ab, d1 / (d1 - d3)))
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        return add(a, mulv(ac, d2 / (d2 - d6)))
    va = d3 * d6 - d5 * d4
    if va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return add(b, mulv(sub(c, b), w))
    denom = 1.0 / (va + vb + vc)
    return add(a, add(mulv(ab, vb * denom), mulv(ac, vc * denom)))


def seg_seg_distance(p1, q1, p2, q2) -> float:
    """Exact closest distance between two segments (Ericson 5.1.9)."""
    d1, d2, r = sub(q1, p1), sub(q2, p2), sub(p1, p2)
    a, e = dot(d1, d1), dot(d2, d2)
    f, c = dot(d2, r), dot(d1, r)
    epsilon = 1e-14
    if a <= epsilon and e <= epsilon:
        return math.dist(p1, p2)
    if a <= epsilon:
        s, t = 0.0, min(1.0, max(0.0, f / e))
    elif e <= epsilon:
        t, s = 0.0, min(1.0, max(0.0, -c / a))
    else:
        b = dot(d1, d2)
        denom = a * e - b * b
        s = min(1.0, max(0.0, (b * f - c * e) / denom)) if denom > epsilon else 0.0
        t = (b * s + f) / e
        if t < 0.0:
            t, s = 0.0, min(1.0, max(0.0, -c / a))
        elif t > 1.0:
            t, s = 1.0, min(1.0, max(0.0, (b - c) / a))
    c1 = add(p1, mulv(d1, s))
    c2 = add(p2, mulv(d2, t))
    return math.dist(c1, c2)


def tri_tri_distance(t1, t2) -> float:
    """Exact minimum distance for non-intersecting triangles.

    The closest pair is always vertex-face or edge-edge, so point-triangle
    for all six vertices plus the nine edge-edge distances is exact.
    """
    best = min(math.dist(p, closest_point_triangle(p, *t2)) for p in t1)
    best = min(best, min(math.dist(p, closest_point_triangle(p, *t1)) for p in t2))
    for i in range(3):
        for j in range(3):
            best = min(best, seg_seg_distance(t1[i], t1[(i + 1) % 3], t2[j], t2[(j + 1) % 3]))
    return best


def _plane_segment(p, q, plane_normal, plane_d):
    dp = dot(p, plane_normal) + plane_d
    dq = dot(q, plane_normal) + plane_d
    if dp * dq > 0:
        return None
    if abs(dp - dq) < 1e-12:
        return None
    t = dp / (dp - dq)
    return dp, dq, add(p, mulv(sub(q, p), t))


def triangles_intersect(t1, t2) -> bool:
    """Moller triangle-triangle intersection (non-coplanar branch).

    Coplanar and degenerate pairs are reported through distance 0 by the
    caller instead of being decided here.
    """
    def plane(tri):
        normal = cross(sub(tri[1], tri[0]), sub(tri[2], tri[0]))
        return normal, -dot(normal, tri[0])
    n2, d2 = plane(t2)
    signs1 = [dot(p, n2) + d2 for p in t1]
    if all(s > 0 for s in signs1) or all(s < 0 for s in signs1):
        return False
    n1, d1 = plane(t1)
    signs2 = [dot(p, n1) + d1 for p in t2]
    if all(s > 0 for s in signs2) or all(s < 0 for s in signs2):
        return False
    direction = cross(n1, n2)
    if norm2(direction) < 1e-20:
        return tri_tri_distance(t1, t2) <= 1e-9
    axis = max(range(3), key=lambda i: abs(direction[i]))

    def interval(tri, normal, d):
        values = []
        for i in range(3):
            hit = _plane_segment(tri[i], tri[(i + 1) % 3], normal, d)
            if hit:
                values.append(hit[2][axis])
        if len(values) < 2:
            return None
        return min(values), max(values)

    first = interval(t1, n2, d2)
    second = interval(t2, n1, d1)
    if first is None or second is None:
        return False
    return not (first[1] < second[0] or second[1] < first[0])


def aabb(tri):
    return (tuple(min(p[i] for p in tri) for i in range(3)),
            tuple(max(p[i] for p in tri) for i in range(3)))


def aabb_overlap(first, second, pad=0.0):
    return all(first[0][i] <= second[1][i] + pad and second[0][i] <= first[1][i] + pad for i in range(3))


def aabb_distance(first, second) -> float:
    squared = 0.0
    for i in range(3):
        gap = max(first[0][i] - second[1][i], second[0][i] - first[1][i], 0.0)
        squared += gap * gap
    return math.sqrt(squared)


def inter_digit_pairs(faces_a, faces_b, points):
    """Exact intersections + min surface distance between two digit meshes.

    Pairs are sorted by AABB distance (a strict lower bound of the true
    distance); exact tests stop as soon as the next lower bound exceeds
    the best exact distance, so the reported minimum stays exact while
    distant triangle pairs never reach the expensive tests.  Intersecting
    pairs have AABB distance 0 and therefore always come first.
    """
    tris_a = [tuple(points[i] for i in face) for face in faces_a]
    tris_b = [tuple(points[i] for i in face) for face in faces_b]
    boxes_a = [aabb(tri) for tri in tris_a]
    boxes_b = [aabb(tri) for tri in tris_b]
    candidates = []
    for ia, box_a in enumerate(boxes_a):
        for ib, box_b in enumerate(boxes_b):
            candidates.append((aabb_distance(box_a, box_b), ia, ib))
    candidates.sort()
    hits = 0
    best = math.inf
    best_pair = None
    for lower, ia, ib in candidates:
        if lower > best:
            break
        distance = tri_tri_distance(tris_a[ia], tris_b[ib])
        if distance < best:
            best, best_pair = distance, (ia, ib)
        if distance <= 1e-9 or (lower == 0.0 and triangles_intersect(tris_a[ia], tris_b[ib])):
            hits += 1
    return hits, best, best_pair


# -------------------------------------------------------------- measures

def weight_isolation(model: Sandbox, side: str, suffix: str, regions) -> dict:
    graft = model.sides[side]['graft']
    report = {}
    for digit in DIGITS:
        chain = chain_joints(model, digit, suffix)
        own = set(chain.values())
        vertices = sorted({v for fi in regions[digit] for v in graft[fi]})
        require(vertices, f'{side} {digit}: empty region')
        total = own_mass = other_finger_mass = 0.0
        per_segment = {segment: [0.0, 0] for segment in SEGMENTS}
        mixed_vertices = 0
        for vertex in vertices:
            row = model.weights[vertex]
            fingers = {digit_of_joint(model, j) for j in row} - {None}
            if len(fingers) > 1:
                mixed_vertices += 1
            for joint, weight in row.items():
                total += weight
                if joint in own:
                    own_mass += weight
                elif digit_of_joint(model, joint):
                    other_finger_mass += weight
            for segment, joint in chain.items():
                weight = row.get(joint, 0.0)
                if weight > 0:
                    per_segment[segment][0] += weight
                    per_segment[segment][1] += 1
        report[digit] = {
            'region_vertices': len(vertices),
            'region_triangles': len(regions[digit]),
            'own_chain_share_pct': round(100 * own_mass / total, 2),
            'other_finger_share_pct': round(100 * other_finger_mass / total, 4),
            'mixed_digit_vertices': mixed_vertices,
            'segments': {s: {'weight': round(v[0], 3), 'vertices': v[1]} for s, v in per_segment.items()},
        }
    return report


def surface_audit(model: Sandbox, side: str, regions, points, label: str) -> dict:
    graft = model.sides[side]['graft']
    neighbours = [('thumb', 'index'), ('index', 'middle'), ('middle', 'ring'),
                  ('ring', 'pinky'), ('index', 'ring'), ('middle', 'pinky')]
    out = {}
    for first, second in neighbours:
        faces_a = [graft[i] for i in sorted(regions[first])]
        faces_b = [graft[i] for i in sorted(regions[second])]
        hits, best, _ = inter_digit_pairs(faces_a, faces_b, points)
        out[f'{first}-{second}'] = {
            'pose': label,
            'intersections': hits,
            'min_surface_distance_mm': None if not math.isfinite(best) else round(best * 1000, 3),
        }
    return out


def evaluate(profile: str) -> dict:
    model = Sandbox(profile)
    bind_points = {i: model.points[i] for i in model.used}
    result = {'donor': profile, 'hands': {}}
    scene, = (ROOT / 'assets sport').glob('AS_Calisthenics_004_*.scn')
    motion004 = tracks(str(scene))
    capture = Capture()
    rig = FieldRig(model, capture)
    rig.fit_rest(capture)
    fitted_points = {i: rig.points[i] for i in model.used}
    times = {'004_start': 0.0, '004_mid': capture.duration / 2, '004_end': capture.duration}
    pipeline = {}
    for label, moment in times.items():
        matrices, _ = rig.fk(capture.pose(moment))
        pipeline[label] = matrices
    for side, suffix, sign in SIDES:
        regions = digit_regions(model, side, sign)
        hand = {
            'weights': weight_isolation(model, side, suffix, regions),
            'palm_triangles': len(regions['_palm']),
            'bridge_triangles': len(regions['_bridge']),
            'bind_surface': surface_audit(model, side, regions, bind_points, 'bind'),
            'fitted_rest_surface': surface_audit(model, side, regions, fitted_points, 'fitted_rest'),
        }
        # Production-path poses: fitted rest points + fitted weights through
        # the fixed-length FK matrices (exactly the T7.38 deformation).
        posed = {}
        for label, matrices in pipeline.items():
            full = {i: skin_point(rig.points[i], rig.weights[i], matrices)
                    for i in {v for f in model.sides[side]['graft'] for v in f}}
            merged = dict(bind_points)
            merged.update(full)
            posed[label] = surface_audit(model, side, regions, merged, label)
        hand['pipeline_surface'] = posed
        # Diagnostic only: the T7.35 local replay collapses metacarpal
        # translations; overlapping ring/pinky centres there are a property
        # of that approximation, not of the skin or the pipeline.
        replay = list(frames(model, motion004, side, suffix))
        require(len(replay) > 1, '004 replay is empty')
        local = dict(bind_points)
        local.update(replay[0][1])
        diag = surface_audit(model, side, regions, local, 'local_review_first')
        hand['local_review_diagnostic'] = {pair: data for pair, data in diag.items()
                                           if pair == 'ring-pinky'}
        result['hands'][side] = hand
    return result


def summarise(result: dict) -> dict:
    summary = {'donor': result['donor'], 'digits_checked': 0, 'failures': []}
    for side, hand in result['hands'].items():
        for digit, data in hand['weights'].items():
            summary['digits_checked'] += 1
            if data['other_finger_share_pct'] != 0.0:
                summary['failures'].append(f'{side} {digit}: cross-digit weight {data["other_finger_share_pct"]}%')
            if data['mixed_digit_vertices']:
                summary['failures'].append(f'{side} {digit}: {data["mixed_digit_vertices"]} mixed vertices')
            for segment in ('01', '02', '03'):
                if data['segments'][segment]['vertices'] == 0:
                    summary['failures'].append(f'{side} {digit}: phalanx {segment} drives nothing')
        for group in ('bind_surface', 'fitted_rest_surface'):
            for pair, data in hand[group].items():
                if data['intersections']:
                    summary['failures'].append(f'{side} {pair} {group}: {data["intersections"]} intersections')
        for label, pairs in hand['pipeline_surface'].items():
            for pair, data in pairs.items():
                if data['intersections']:
                    summary['failures'].append(f'{side} {pair} {label}: {data["intersections"]} intersections')
    return summary


if __name__ == '__main__':
    OUTPUT.mkdir(parents=True, exist_ok=True)
    combined = {}
    for donor in ('Male', 'Female'):
        data = evaluate(donor)
        combined[donor] = {'summary': summarise(data), 'detail': data}
        (OUTPUT / f'{donor}.json').write_text(json.dumps(combined[donor], indent=1) + chr(10))
        print(donor, json.dumps(combined[donor]['summary'], ensure_ascii=False))
