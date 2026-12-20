"""Read-only full chain FK and push-up contact diagnostics. No IK, no new keys."""
import bisect
import json
import math
import subprocess
from pathlib import Path

from hand_review import ROOT, Sandbox, raw, require, mul, inv, rotation, skin_point, png


def sample(rows, t, quaternion=False):
    # Linear vector interpolation / shortest-path SLERP at the capture timeline.
    i = bisect.bisect_right(rows, t, key=lambda row: row[0])
    if i == 0 or i == len(rows):
        return rows[0 if not i else -1][1:]
    lo, *a = rows[i-1]
    hi, *b = rows[i]
    f = (t-lo)/(hi-lo)
    u, v = 1-f, f
    if quaternion:
        dot = sum(x*y for x,y in zip(a,b))/(math.hypot(*a)*math.hypot(*b))
        if dot < 0:
            b = [-x for x in b]
        if abs(dot) < .99999:
            angle = math.acos(abs(dot))
            u, v = (math.sin(x*angle)/math.sin(angle) for x in (u,v))
    return [u*x+v*y for x,y in zip(a,b)]


class Capture:
    def __init__(self):
        self.path, = (ROOT/'assets sport').glob('AS_Calisthenics_004_*.scn')
        data = json.loads(subprocess.check_output([
            'node', Path(__file__).with_name('hand_motion.cjs'), '--pose', self.path]))
        self.bones = data['bones']
        self.positions = data['positions']
        self.rotations = {r['bone']:r['samples'] for r in data['rotations']}
        self.duration = max(rows[-1][0] for rows in self.rotations.values())
        self.rest = self.pose(None)

    def pose(self, time):
        result = {}
        def resolve(name):
            if name in result:
                return result[name]
            bone = self.bones[name]
            q, p = bone['rest'], bone['origin']
            if time is not None:
                if name in self.rotations:
                    q = sample(self.rotations[name], time, True)
                if name in self.positions:
                    p = sample(self.positions[name], time)
            m = rotation(q)
            m[12:15] = p
            if 'parent' in bone:
                m = mul(resolve(bone['parent']), m)
            result[name] = m
            return m
        for name in self.bones:
            resolve(name)
        return result


def subtract(a,b):
    return [x-y for x,y in zip(a,b)]


def unit(v):
    length = math.hypot(*v)
    require(length > 1e-8, 'degenerate bind axis')
    return [x/length for x in v]


def cross(a,b):
    return [a[i-2]*b[i-1]-a[i-1]*b[i-2] for i in range(3)]


def basis(axis, lateral):
    x = unit(axis)
    z = unit(cross(x, lateral))
    y = cross(z, x)
    return [*x,0,*y,0,*z,0,0,0,0,1]


def origin(matrix):
    return matrix[12:15]


def bind_frame(points, name, suffix):
    def p(part):
        return points[part+'_'+suffix]
    lateral = subtract(p('index_01'),p('pinky_01'))
    part = name[:-2]
    if part in ('upperarm','lowerarm'):
        end = 'lowerarm' if part == 'upperarm' else 'hand'
        return basis(subtract(p(end),p(part)), lateral)
    if part == 'hand':
        center = [(x+y)/2 for x,y in zip(p('index_01'),p('pinky_01'))]
        return basis(subtract(center,p('hand')), lateral)
    digit, number = part.split('_')
    first = min(int(number),2)
    axis = subtract(p(f'{digit}_0{first+1}'),p(f'{digit}_0{first}'))
    return basis(axis, lateral if digit != 'thumb' else subtract(p('middle_01'),p('hand')))


class HandProbe:
    """Measure fit to captured joints, not a local rotation-only export.

    Calibrate A/T axes once from rest landmarks. Each joint origin is taken
    directly from the capture; this includes the source's segment lengths.
    No contact-driven displacement or per-frame axis fitting.
    """
    def __init__(self, model, source, side, suffix, *, isolate_palm=False):
        self.model = model
        self.suffix = suffix
        self.data = model.sides[side]
        self.ids = sorted({i for face in self.data['graft']+self.data['seam'] for i in face})
        self.hand = 'hand_'+suffix
        mapping = {side+'Hand':self.hand, side+'ForeArm':'lowerarm_'+suffix,
                   side+'Arm':'upperarm_'+suffix}
        joints = model.doc['skins'][0]['joints']
        self.names = {j:mapping.get(n,n) for j,n in enumerate(model.palette)
                      if n in mapping or n.endswith('_'+suffix)}
        target = {n:origin(model.rest[joints[j]]) for j,n in self.names.items()}
        reference = {n:origin(m) for n,m in source.rest.items()}
        self.corrections = {}
        for j,n in self.names.items():
            if '_leaf_' in n:
                continue
            alignment = mul(bind_frame(reference,n,suffix),inv(bind_frame(target,n,suffix)))
            # Both axes and centers are bind data. Terminal donor nodes without
            # a source track inherit the full distal phalanx transformation.
            alignment[12:15] = subtract(reference[n],skin_point(target[n],{0:1},[alignment]))
            self.corrections[j] = mul(inv(source.rest[n]),alignment)
        self.weights = {i:model.weights[i].copy() for i in self.ids}
        if isolate_palm:
            # Keep the seam and all phalange weights. Transfer only residual
            # forearm influence past the donor cut, in bind space, once.
            forearm = model.palette.index(side+'ForeArm')
            hand = model.palette.index(side+'Hand')
            border = max(abs(model.points[i][0]) for i in self.data['rim'])
            for i,row in self.weights.items():
                d = abs(model.points[i][0])-border
                if d <= 0 or forearm not in row:
                    continue
                f = min(d/.012, 1.)
                amount = row[forearm]*f*f*(3-2*f)
                row[hand] = row.get(hand,0.)+amount
                row[forearm] -= amount
                if not row[forearm]:
                    del row[forearm]
                require(len(row)<=4 and min(row.values())>=0 and abs(sum(row.values())-1)<1e-5,
                        'invalid corrected weights')
        self.parts = {}
        for i in self.ids:
            j = max(model.weights[i], key=model.weights[i].get)
            n = self.names[j]
            self.parts.setdefault(n.split('_')[0], []).append(i)

    def deform(self, pose):
        matrices = {}
        for j,n in self.names.items():
            matrices[j] = matrices[j-1] if '_leaf_' in n else mul(pose[n],self.corrections[j])
        return {i:skin_point(self.model.points[i],self.weights[i],matrices) for i in self.ids}

    def measure(self, poses, baseline):
        first = self.deform(poses[0])
        minimum, maximum = {}, {}
        max_slide = max_wrist = 0
        contact_zone = [i for part,ids in self.parts.items() if part not in ('lowerarm','upperarm')
                        for i in ids if baseline[i][1] <= .003]
        require(contact_zone, 'no surface near nominal floor')
        zone_motion = 0
        for pose in poses:
            points = self.deform(pose)
            zone_motion = max(zone_motion, max(math.dist(points[i][::2],first[i][::2]) for i in contact_zone))
            max_wrist = max(max_wrist,math.dist(origin(pose[self.hand]),origin(poses[0][self.hand])))
            for part,ids in self.parts.items():
                low = min(points[i][1] for i in ids)
                minimum[part] = min(minimum.get(part,math.inf),low)
                maximum[part] = max(maximum.get(part,-math.inf),low)
                if part not in ('lowerarm','upperarm'):
                    max_slide = max(max_slide,max(math.dist(points[i][::2],first[i][::2]) for i in ids))
        return dict(initial_contact_zone_motion_mm=round(1000*zone_motion,3),
                    wrist_drift_mm=round(max_wrist*1000,3), max_horizontal_vertex_motion_mm=round(max_slide*1000,3),
                    floor_min_range_mm={k:[round(1000*minimum[k],2),round(1000*maximum[k],2)] for k in sorted(minimum)})


def preview(probe, pose):
    # Side elevation, identical scale for all hands. Red = below reference Y=0.
    points = probe.deform(pose)
    width, height = 480, 200
    rows = [bytearray((20,30,46)*width) for _ in range(height)]
    floor = 155
    rows[floor][:] = bytes((241,192,65))*width
    def project(p):
        return round((p[2]-.46)*1500), round(floor-p[1]*1500)
    for face in probe.data['graft']+probe.data['seam']:
        for i,j in zip(face,face[1:]+face[:1]):
            x,y = project(points[i])
            a,b = project(points[j])
            steps = max(abs(a-x),abs(b-y),1)
            for k in range(steps+1):
                u,v = round(x+(a-x)*k/steps), round(y+(b-y)*k/steps)
                if 0 <= u < width and 0 <= v < height and v != floor:
                    rows[v][3*u:3*u+3] = bytes((255,87,87) if v>floor else (125,211,235))
    return rows


def elbow(pose, suffix):
    a,b,c = [origin(pose[k+'_'+suffix]) for k in ('upperarm','lowerarm','hand')]
    dot = sum(x*y for x,y in zip(unit(subtract(a,b)),unit(subtract(c,b))))
    return math.degrees(math.acos(max(-1,min(1,dot))))


def evaluate():
    source = Capture()
    count = round(source.duration*30)
    require(abs(count/30-source.duration)<1e-5, 'unexpected endpoint')
    poses = [source.pose(i/30) for i in range(count)]+[source.pose(source.duration)]
    low = min(range(len(poses)), key=lambda i: poses[i]['pelvis'][13])
    report = dict(clip='004', frames=len(poses), fps=30, lowest_pelvis_frame=low,
                  source_sha256=raw.sha256_file(source.path), reference_plane='Y=0 (m, assumed)',
                  scope='source FK + mapped hand surface; not fixed-length Meshy FK',
                  source_elbow_degrees={}, donors={})
    for suffix in ('l','r'):
        angles = [elbow(p,suffix) for p in poses]
        report['source_elbow_degrees'][suffix] = [round(x,2) for x in (angles[0],min(angles),angles[-1])]
    sheet = []
    for profile in ('Male','Female'):
        model = Sandbox(profile)
        details = report['donors'][profile] = {}
        for side,suffix in [('Left','l'),('Right','r')]:
            original = HandProbe(model,source,side,suffix)
            baseline = original.deform(poses[0])
            probe = HandProbe(model,source,side,suffix,isolate_palm=True)
            details[side] = probe.measure(poses,baseline)
            details[side]['before'] = original.measure(poses,baseline)
            tiles = [preview(probe,poses[i]) for i in (0,low,count)]
            sheet.extend(b''.join(row) for row in zip(*tiles))
    report['below_reference'] = any(bounds[0]<0 for donor in report['donors'].values()
                                    for side in donor.values() for bounds in side['floor_min_range_mm'].values())
    return report,png(sheet)


OUTPUT = ROOT/'docs/audits/T7.36'
if __name__ == '__main__':
    result,image = evaluate()
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT/'contact.json').write_text(json.dumps(result,indent=2)+'\n')
    (OUTPUT/'contact.png').write_bytes(image)
