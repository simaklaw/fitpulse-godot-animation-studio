"""Exercise the local skin under captured wrist keys, not a full-body retarget."""
import hashlib
import json
import math
import struct
import subprocess
import zlib
from pathlib import Path

from hand_graft import ROOT, Sandbox, DIGITS, require, raw

mul = raw.mat_mul
inv = raw.mat_inverse


def rotation(q):
    n = math.hypot(*q)
    return raw.mat_from_trs((0, 0, 0), [v/n for v in q], (1, 1, 1))


def tracks(scene):
    values = json.loads(subprocess.check_output([
        'node', Path(__file__).with_name('hand_motion.cjs'), '--samples', scene]))
    return {t['bone']: t for t in values}


def delta(track, samples, parent):
    # Collapse intervening metacarpals; conjugate the measured relative change
    # into the common bind axes, not directly into arbitrary glTF local axes.
    rest = pose = raw.mat_identity()
    found = False
    for name, q in track['chain']:
        rest = mul(rest, rotation(q))
        pose = mul(pose, rotation(samples.get(name, q) if found else q))
        if name == parent:
            found = True
    require(found, 'source parent missing')
    return mul(pose, inv(rest))


def skin_point(p, row, matrices):
    x, y, z = p
    return tuple(sum(w*(m[r]*x + m[r+4]*y + m[r+8]*z + m[r+12])
                     for j, w in row.items() for m in (matrices[j],)) for r in range(3))


def frames(model, motion, side, suffix):
    hand = 'hand_'+suffix
    data = model.sides[side]
    ids = {i for f in data['graft']+data['seam'] for i in f}
    joints = model.doc['skins'][0]['joints']
    wrist = model.palette.index(side+'Hand')
    selected = [j for j, name in enumerate(model.palette) if j >= 24 and name.endswith('_'+suffix)]
    require(len(selected) == 20, 'missing digits')
    samples = {n: t['samples'][0][1:] for n, t in motion.items()}
    changes = {}
    for j in selected:
        name = model.palette[j]
        if name not in motion:
            continue
        digit, number, _ = name.split('_')
        parent = hand if number == '01' else f'{digit}_0{int(number)-1}_{suffix}'
        changes[j] = delta(motion[name], samples, parent)
    for time, *q in motion[hand]['samples']:
        samples[hand] = q
        deform = [raw.mat_identity() for _ in joints]
        for j in [wrist]+selected:
            parent = model.palette.index(side+'ForeArm') if j == wrist else (
                wrist if '_01_' in model.palette[j] else j-1)
            change = delta(motion[hand], samples, 'lowerarm_'+suffix) if j == wrist else changes.get(j)
            if change is None:
                deform[j] = deform[parent]
                continue
            # Rotate around this bind origin; inherit parent deformation.
            rest = model.rest[joints[j]]
            moved = mul(change, rest)
            moved[12:15] = rest[12:15]
            deform[j] = mul(deform[parent], mul(moved, model.ibm[j]))
        points = {i: skin_point(model.points[i], model.weights[i], deform) for i in ids}
        require(all(math.isfinite(x) for p in points.values() for x in p), 'invalid pose')
        yield time, points


def png(rows):
    def chunk(tag, b):
        return struct.pack('>I', len(b))+tag+b+struct.pack('>I', zlib.crc32(tag+b))
    header = struct.pack('>IIBBBBB', len(rows[0])//3, len(rows), 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR', header) +
            chunk(b'IDAT', zlib.compress(b''.join(b'\0'+r for r in rows), 9))+chunk(b'IEND', b''))


def tile(model, side, points, angle, size=300):
    # Orthographic, flat-shaded review of the actual weighted triangles.
    colors = [(247,164,70), (83,196,230), (113,216,156), (188,148,248), (247,119,150)]
    sign = 1 if side == 'Left' else -1
    c, s = math.cos(angle), math.sin(angle)
    xyz = {i: (sign*x, c*z+s*y, c*y-s*z) for i,(x,y,z) in points.items()}
    ranges = [(min(a), max(a)) for a in zip(*xyz.values())]
    scale = (size-28)/max(b-a for a,b in ranges[:2])
    def screen(i):
        x,y,z = xyz[i]
        return (size/2+scale*(x-sum(ranges[0])/2), size/2+scale*(y-sum(ranges[1])/2), z)
    rows = [bytearray((19,29,44)*size) for _ in range(size)]
    depth = [[-math.inf]*size for _ in rows]
    data = model.sides[side]
    for face in data['graft']+data['seam']:
        (x,y,z),(u,v,w),(a,b,d) = map(screen,face)
        det = (u-x)*(b-y)-(a-x)*(v-y)
        if abs(det) < 1e-10:
            continue
        weights = [sum(w for i in face for j,w in model.weights[i].items()
                       if model.palette[j].startswith(digit+'_'))/3 for digit in DIGITS]
        color = colors[weights.index(max(weights))] if max(weights)>.25 else (193,206,222)
        light = .42+.58*abs(det)/math.hypot(det, scale*((v-y)*(d-z)-(b-y)*(w-z)),
                                               scale*((u-x)*(d-z)-(a-x)*(w-z)))
        rgb = bytes(int(k*light) for k in color)
        for r in range(int(min(y,v,b)), math.ceil(max(y,v,b))):
            for k in range(int(min(x,u,a)), math.ceil(max(x,u,a))):
                f = ((k-x)*(b-y)-(r-y)*(a-x))/det
                g = ((u-x)*(r-y)-(v-y)*(k-x))/det
                if min(f,g,1-f-g) >= -1e-8:
                    h = z+f*(w-z)+g*(d-z)
                    if h > depth[r][k]:
                        rows[r][k*3:k*3+3] = rgb
                        depth[r][k] = h
    return rows


def review(profile):
    model = Sandbox(profile)
    result = model.report()
    result.update(scope='wrist + fingers only; forearm fixed', exercises={})
    sheet = []
    for clip in ['bind', '004', '016', '001', '044']:
        tiles = []
        report = result['exercises'][clip] = {}
        if clip != 'bind':
            path, = (ROOT/'assets sport').glob(f'AS_*_{clip}_*.scn')
            source = tracks(path)
        for side, suffix in [('Left','l'), ('Right','r')]:
            data = model.sides[side]
            edges = {(a,b) for face in data['seam'] for a,b in zip(face,face[1:]+face[:1])}
            original = {(a,b):math.dist(model.points[a],model.points[b]) for a,b in edges}
            require(min(original.values())>0, 'collapsed edge')
            bind = {i:model.points[i] for face in data['graft']+data['seam'] for i in face}
            poses = [(0,bind)] if clip=='bind' else frames(model, source, side, suffix)
            stretch = movement = 0
            for count, (time, points) in enumerate(poses, 1):
                if count == 1:
                    first = chosen = points
                stretch = max(stretch, max(math.dist(points[a],points[b])/length
                                           for (a,b),length in original.items()))
                distance = max(math.dist(points[i],first[i]) for i in points)
                if distance > movement:
                    movement, chosen = distance, points
            report[side] = dict(wrist_keys=count, max_seam_stretch=round(stretch,4),
                                displacement_from_first_mm=round(1000*movement,3))
            tiles.extend(tile(model, side, chosen, angle) for angle in (0, 1.15))
        sheet.extend(b''.join(row) for row in zip(*tiles))
    image = png(sheet)
    result['png_sha256'] = hashlib.sha256(image).hexdigest()
    return result, image


OUTPUT = ROOT / 'docs/audits/T7.35'
if __name__ == '__main__':
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for donor in ('Male', 'Female'):
        report, picture = review(donor)
        (OUTPUT / (donor+'.png')).write_bytes(picture)
        (OUTPUT / (donor+'.json')).write_text(json.dumps(report, indent=2)+'\n')
