"""T7.38: continuous spatial fit, independent of vertex weights and clip time."""
import json
import math
from meshy_fk import Capture, FixedRig, ROOT, Sandbox, png, render, subtract, skin_point


def blend(a, b, t):
    return tuple(x+t*(y-x) for x,y in zip(a,b))


def ramp(x, low, high):
    t = min(1.,max(0.,(x-low)/(high-low)))
    return t*t*(3-2*t)


def field(old, new, palette):
    shifts = {n:subtract(b,a) for n,a,b in zip(palette,old,new)}
    def deform(p):
        x,y,z = p
        side = 'Left' if x>0 else 'Right'
        leg = blend(shifts[side+'Foot'],shifts[side+'Leg'],ramp(y,.16,.54))
        leg = blend(leg,shifts[side+'UpLeg'],ramp(y,.54,.85))
        leg = blend(shifts['Hips'],leg,ramp(abs(x),0,.11)*(1-ramp(y,.81,.99)))
        trunk = blend(shifts['Hips'],shifts['Spine'],ramp(y,.91,1.39))
        trunk = blend(trunk,shifts['Head'],ramp(y,1.39,1.6))
        trunk = blend(leg,trunk,ramp(y,.83,.99))
        arm = blend(shifts[side+'Arm'],shifts[side+'ForeArm'],ramp(abs(x),.20,.475))
        arm = blend(arm,shifts[side+'Hand'],ramp(abs(x),.475,.758))
        shift = blend(trunk,arm,ramp(abs(x),.075,.23)*ramp(y,1.19,1.34))
        return tuple(a+b for a,b in zip(p,shift))
    return deform


class FieldRig(FixedRig):
    def fit_rest(self,source):
        old = self.bind
        super().fit_rest(source)
        deform = field(old,self.bind,self.model.palette)
        self.points = [deform(p) for p in self.model.points]


def support(rig, keys):
    # One global plane for the entire shot. No pose, key or vertex changes.
    groups = {}
    for j,side in enumerate(('Left','Right')):
        groups[side+'Hand'] = [i for k,v in rig.probes[j].parts.items()
                               if k not in ('lowerarm','upperarm') for i in v]
        feet = {rig.model.palette.index(side+k) for k in ('Foot','ToeBase')}
        groups[side+'Foot'] = [i for i in rig.model.used if max(rig.weights[i],key=rig.weights[i].get) in feet]
    def extreme(ids, matrices, slope):
        return min((p[1]-slope*p[2],p[2]) for p in
                   (skin_point(rig.points[i],rig.weights[i],matrices) for i in ids))
    # Calibrate from the opening frame; evaluate all remaining frames independently.
    slope = 0.
    for _ in range(4):
        lows = [extreme(ids, keys[0][0], slope) for ids in groups.values()]
        hand,foot = min(lows[::2]),min(lows[1::2])
        slope += (hand[0]-foot[0])/(hand[1]-foot[1])
    offset = min(extreme(ids, keys[0][0], slope)[0] for ids in groups.values())
    ranges = {}
    for name,ids in groups.items():
        values = [(extreme(ids,m,slope)[0]-offset)*1000/math.hypot(1,slope) for m,_ in keys]
        ranges[name] = [round(min(values),2),round(max(values),2)]
    return dict(slope=round(slope,8),offset=round(offset,8),tilt_deg=round(math.degrees(math.atan(slope)),3),
                clearance_mm=ranges)


def evaluate():
    source = Capture()
    poses = [source.pose(i/30) for i in range(round(source.duration*30))]+[source.pose(source.duration)]
    results = {}
    rows = []
    for profile in ('Male','Female'):
        rig = FieldRig(Sandbox(profile),source)
        rig.fit_rest(source)
        stats,keys = rig.measure(poses)
        stats['distortion'] = rig.distortion()
        plane = support(rig,keys)
        stats['diagnostic_plane'] = plane
        results[profile] = stats
        if profile=='Male':
            tiles = [render(rig,keys[i][0]) for i in (0,33,50)]
            rows.extend(b''.join(row) for row in zip(*tiles))
    return results,png(rows)


OUTPUT = ROOT/'docs/audits/T7.38'
if __name__ == '__main__':
    data,picture = evaluate()
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT/'field.json').write_text(json.dumps(data,indent=2)+'\n')
    (OUTPUT/'field.png').write_bytes(picture)
    for donor, d in data.items():
        print(donor,d['distortion'],d['hands']['l'],d['foot_low_mm'])
