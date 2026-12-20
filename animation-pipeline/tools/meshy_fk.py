"""T7.37: fixed-length target FK. No contact solver or generated motion."""
import json
import math
from pushup_contact import (Capture, HandProbe, ROOT, Sandbox, basis, inv, mul,
                            origin, png, raw, require, skin_point, subtract)


class FixedRig:
    def __init__(self, model, source):
        self.model = model
        self.probes = [HandProbe(model, source, side, suffix, isolate_palm=True)
                       for side, suffix in [('Left','l'),('Right','r')]]
        self.weights = model.weights.copy()
        self.joints = model.doc['skins'][0]['joints']
        self.bind = [origin(model.rest[i]) for i in self.joints]
        parents = raw.compute_hierarchy(model.doc)[0]
        palette = {node:i for i,node in enumerate(self.joints)}
        self.parent = [palette.get(parents[i]) for i in self.joints]
        require(self.parent[0] is None and all(p is not None and p<i
                for i,p in enumerate(self.parent) if i), 'expected parent-first palette')
        names = dict(Hips='pelvis', Spine02='spine_02', Spine01='spine_04', Spine='spine_05',
                     neck='neck_01', Head='head')
        for side,suffix in [('Left','l'),('Right','r')]:
            for k,v in [('Shoulder','clavicle'),('UpLeg','thigh'),('Leg','calf'),
                        ('Foot','foot'),('ToeBase','ball')]:
                names[side+k] = v+'_'+suffix
        self.mapping = {i:names[n] for i,n in enumerate(model.palette) if n in names}
        self.correction = {j:inv(source.rest[n]) for j,n in self.mapping.items()}
        for probe in self.probes:
            self.mapping.update(probe.names)
            self.correction.update(probe.corrections)
            for i,row in probe.weights.items():
                self.weights[i] = row
        # Align the long axes of clavicles and legs once, using anatomical
        # landmarks, not a particular frame or a measured floor distance.
        for j,n in self.mapping.items():
            if not n.startswith(('clavicle_', 'thigh_', 'calf_', 'foot_')):
                continue
            child, = [k for k,p in enumerate(self.parent) if p == j]
            guide = [0,1,0] if n.startswith('clavicle_') else [1,0,0]
            ref = subtract(origin(source.rest[self.mapping[child]]),origin(source.rest[n]))
            target = subtract(self.bind[child], self.bind[j])
            align = mul(basis(ref,guide),inv(basis(target,guide)))
            self.correction[j] = mul(inv(source.rest[n]),align)
        self.scale = self.bind[0][1]/source.rest['pelvis'][13]

        self.points = model.points

    def fit_rest(self, source):
        """Alternative sandbox: reshape once, using rest landmarks only.

        Preserve the Meshy hierarchy and rotation bases. Express each rest
        offset in the parent's original frame. Translate vertices by their
        existing weighted bind displacement; do not generate or fit any keys.
        """
        old = self.bind
        fitted = [old[0]]
        for j,p in enumerate(self.parent[1:],1):
            if j not in self.correction:
                offset = subtract(old[j],old[p])
            else:
                n, parent = self.mapping[j],self.mapping[p]
                align = mul(source.rest[parent],self.correction[p])
                align[12:15] = [0,0,0]
                vector = subtract(origin(source.rest[n]),origin(source.rest[parent]))
                offset = skin_point([x*self.scale for x in vector],{0:1},[inv(align)])
            fitted.append([x+y for x,y in zip(fitted[p],offset)])
        shifts = [subtract(b,a) for a,b in zip(old,fitted)]
        self.points = self.model.points.copy()
        for i in self.model.used:
            self.points[i] = tuple(x+sum(w*shifts[j][k] for j,w in self.weights[i].items())
                                   for k,x in enumerate(self.points[i]))
        self.bind = fitted
        # Updated IBM are private to the in-memory variant. Verify bind closure.
        self.ibm = []
        for i,center in zip(self.joints,fitted):
            matrix = list(self.model.rest[i])
            matrix[12:15] = center
            ibm = inv(matrix)
            require(raw.mat_max_abs_diff_identity(mul(matrix,ibm))<1e-8,'bind mismatch')
            self.ibm.append(ibm)

    def fk(self, pose):
        matrices, centers = [], []
        for j,p in enumerate(self.parent):
            if j in self.correction:
                m = mul(pose[self.mapping[j]],self.correction[j])
            else:
                require(self.model.palette[j] in ('head_end','headfront') or
                        '_leaf_' in self.model.palette[j], 'unmapped joint')
                m = matrices[p].copy()
            # Parent skin matrix carries this rest pivot. Only pelvis receives
            # translation from the recording. Every child keeps its rest offset.
            center = ([x*self.scale for x in origin(pose['pelvis'])] if p is None else
                      skin_point(self.bind[j],{p:1},matrices))
            m[12:15] = [0,0,0]
            m[12:15] = subtract(center,skin_point(self.bind[j],{0:1},[m]))
            matrices.append(m)
            centers.append(center)
        return matrices,centers

    def measure(self,poses):
        keys = [self.fk(pose) for pose in poses]
        lengths = [abs(math.dist(c[j],c[p])-math.dist(self.bind[j],self.bind[p]))
                   for _,c in keys for j,p in enumerate(self.parent) if p is not None]
        result = dict(max_length_error_m=round(max(lengths),12),
                      root_scale=round(self.scale,6),hands={})
        for probe in self.probes:
            j = self.model.palette.index('LeftHand' if probe.suffix=='l' else 'RightHand')
            wrists = [c[j] for _,c in keys]
            ids = [i for k,v in probe.parts.items() if k not in ('lowerarm','upperarm') for i in v]
            surfaces = [[skin_point(self.points[i],self.weights[i],m) for i in ids] for m,_ in keys]
            y = [min(p[1] for p in frame) for frame in surfaces]
            slide = max(math.dist(a[::2],b[::2]) for frame in surfaces for a,b in zip(frame,surfaces[0]))
            result['hands'][probe.suffix] = dict(
                wrist_drift_mm=round(1000*max(math.dist(w,wrists[0]) for w in wrists),2),
                wrist_loop_gap_mm=round(1000*math.dist(wrists[-1],wrists[0]),2),
                surface_horizontal_motion_mm=round(1000*slide,2),
                surface_low_mm=[round(1000*x,2) for x in (min(y),max(y))],
                surface_vertical_travel_mm=round(1000*(max(y)-min(y)),2))
        feet = {j for j,n in enumerate(self.model.palette) if n.endswith(('Foot','ToeBase'))}
        toes = [i for i in self.model.used if max(self.weights[i],key=self.weights[i].get) in feet]
        lows = [min(sum(w*(m[j][1]*self.points[i][0]+m[j][5]*self.points[i][1]+
                               m[j][9]*self.points[i][2]+m[j][13]) for j,w in self.weights[i].items())
                    for i in toes) for m,_ in keys]
        result['foot_low_mm'] = [round(1000*x,2) for x in (min(lows),max(lows))]
        return result,keys

    def distortion(self):
        # Include every nondegenerate face, not just landmarks. A stable palm
        # does not excuse a folded body or a crushed finger web.
        from pushup_contact import cross
        def normal(vertices,f):
            a,b,c = (vertices[i] for i in f)
            return cross(subtract(b,a),subtract(c,a))
        ratios = []
        flips = 0
        regions = {}
        for f in self.model.faces:
            a,b = normal(self.model.points,f), normal(self.points,f)
            if math.hypot(*a) < 1e-12:
                continue
            ratios.append(math.hypot(*b)/math.hypot(*a))
            if sum(x*y for x,y in zip(a,b))<0:
                flips += 1
                row = self.weights[f[0]]
                region = self.model.palette[max(row,key=row.get)]
                regions[region] = regions.get(region,0)+1
        ratios.sort()
        return dict(normal_reversals=flips,regions=regions,faces=len(ratios),
                    area_ratio_percentiles=[round(ratios[int(q*len(ratios))],4) for q in (.01,.5,.99)])


def render(rig,matrices):
    width,height = 600,300
    rows = [bytearray((17,28,44)*width) for _ in range(height)]
    depth = [[-math.inf]*width for _ in rows]
    rows[253][:] = bytes((255,193,90))*width
    screen = {}
    for i in rig.model.used:
        x,y,z = skin_point(rig.points[i],rig.weights[i],matrices)
        screen[i] = (300+300*z,253-300*y,300*x)
    for i,j,k in rig.model.faces:
        (x,y,z),(u,v,w),(a,b,d) = screen[i],screen[j],screen[k]
        det = (u-x)*(b-y)-(a-x)*(v-y)
        if abs(det)<1e-8:
            continue
        left,right = max(0,math.ceil(min(x,u,a))),min(width-1,int(max(x,u,a)))
        top,bottom = max(0,math.ceil(min(y,v,b))),min(height-1,int(max(y,v,b)))
        if left>right or top>bottom:
            continue
        nx = (v-y)*(d-z)-(b-y)*(w-z)
        ny = (a-x)*(w-z)-(u-x)*(d-z)
        light = .34+.66*abs((det*.8-ny*.6)/math.hypot(nx,ny,det))
        color = (96,217,201) if i>=rig.model.original_count else (191,208,235)
        rgb = bytes(int(c*light) for c in color)
        for r in range(top,bottom+1):
            for col in range(left,right+1):
                f = ((col-x)*(b-y)-(r-y)*(a-x))/det
                g = ((u-x)*(r-y)-(v-y)*(col-x))/det
                if min(f,g,1-f-g) >= -1e-8:
                    h = z+f*(w-z)+g*(d-z)
                    if h>depth[r][col]:
                        rows[r][3*col:3*col+3] = rgb if r<=253 else bytes((248,99,95))
                        depth[r][col] = h
    return rows


def evaluate():
    source = Capture()
    count = round(source.duration*30)
    poses = [source.pose(i/30) for i in range(count)]+[source.pose(source.duration)]
    result = dict(clip='004',frames=len(poses),profiles={})
    rows = []
    for profile in ('Male','Female'):
        rig = FixedRig(Sandbox(profile),source)
        details = result['profiles'][profile] = {}
        for variant in ['original_lengths','rest_fit']:
            if variant=='rest_fit':
                rig.fit_rest(source)
            metrics, keys = rig.measure(poses)
            if variant=='rest_fit':
                metrics['rest_distortion'] = rig.distortion()
            details[variant] = metrics
            if profile=='Male':
                tiles = [render(rig,keys[i][0]) for i in (0,33,50)]
                rows.extend(b''.join(row) for row in zip(*tiles))
    return result,png(rows)


OUTPUT = ROOT/'docs/audits/T7.37'
if __name__ == '__main__':
    data,picture = evaluate()
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT/'fk.json').write_text(json.dumps(data,indent=2)+'\n')
    (OUTPUT/'fk.png').write_bytes(picture)
    for name,p in data['profiles'].items():
        print(name,p['rest_fit'])
