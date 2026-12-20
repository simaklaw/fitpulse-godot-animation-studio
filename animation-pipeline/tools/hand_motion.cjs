'use strict';
// Narrow reader for the Godot 4.7 sport imports, not a general scene loader.
const fs = require('node:fs');
const { zstdDecompressSync } = require('node:zlib');

function check(ok, message) {
  if (!ok) throw new Error(message);
}

function unpack(src) {
  const u32 = offset => src.readUInt32LE(offset);
  check(src.toString('ascii', 0, 4) === 'RSCC' && u32(4) === 2, 'Expected RSCC/Zstd');
  const block = u32(8), total = u32(12);
  check(block && total && total <= 128 * 1024 * 1024, 'Invalid or oversized scene');
  const count = Math.floor(total / block) + 1;
  let pos = 16 + 4 * count;
  check(pos <= src.length, 'Truncated RSCC table');
  const data = Buffer.alloc(total);
  for (let i = 0; i < count; ++i) {
    const size = u32(16 + 4 * i);
    const expected = Math.min(block, total - i * block);
    check(pos + size <= src.length, 'Truncated RSCC block');
    if (!size && !expected) continue;
    const bytes = zstdDecompressSync(src.subarray(pos, pos + size), { maxOutputLength: expected || 1 });
    check(bytes.length === expected, 'Incorrect RSCC block length');
    bytes.copy(data, i * block);
    pos += size;
  }
  return data;
}

function rotations(file) {
  const data = unpack(fs.readFileSync(file));
  let pos = 0;
  const u32 = () => { const v = data.readUInt32LE(pos); pos += 4; return v; };
  function string() {
    const size = u32();
    check(size && data[pos + size - 1] === 0, 'Invalid resource string');
    pos += size;
    return data.toString('utf8', pos - size, pos - 1);
  }
  check(u32() === 0 && u32() === 0 && u32() === 4 && u32() === 7 && u32() === 6 &&
    string() === 'PackedScene', 'Expected Godot 4.7 LE PackedScene v6');
  pos += 8; // metadata offset
  check(u32() === 3, 'Unsupported resource flags');
  pos += 8 + 11 * 4; // UID and reserved fields
  const strings = [];
  for (let n = u32(); n; --n) strings.push(string());
  function name() {
    const value = strings[u32()];
    check(value !== undefined, 'Unsupported string reference');
    return value;
  }
  for (let n = u32(); n; --n) { string(); string(); pos += 8; }
  const offsets = [];
  for (let n = u32(); n; --n) {
    string();
    offsets.push(u32());
    check(u32() === 0, 'Unsupported resource offset');
  }

  function variant() {
    const type = u32();
    switch (type) {
      case 1: return null; // NIL metadata
      case 2: return Boolean(u32());
      case 3: case 4: return u32(); // skip integer/float metadata
      case 5: return string();
      case 41: pos += 8; return; // double metadata
      case 22: { // NodePath: names followed by subnames
        const counts = u32();
        check((counts >>> 16) === 1, 'Expected one bone subname');
        for (let i = counts & 0xffff; i; --i) name();
        return name();
      }
      case 33: { // PackedFloat32Array
        const length = u32(), start = pos;
        pos += 4 * length;
        check(pos <= data.length, 'Truncated keys');
        return data.subarray(start, pos);
      }
      default: throw new Error('Unsupported Animation variant ' + type);
    }
  }

  // The sport scenes put names, variants, node_count and nodes first in _bundled.
  pos = offsets.at(-1);
  check(string() === 'PackedScene' && u32() && name() === '_bundled' && u32() === 26 && u32() >= 4,
    'Unsupported PackedScene layout');
  function field(key, type) {
    check(u32() === 5 && string() === key && u32() === type, 'Expected bundled ' + key);
    return u32();
  }
  const names = [], values = [];
  for (let n = field('names', 34); n; --n) names.push(string());
  for (let n = field('variants', 30); n; --n) {
    const type = u32();
    let value;
    switch (type) {
      case 3: value = u32() | 0; break;
      case 2: case 4: pos += 4; break;
      case 5: value = string(); break;
      case 12: pos += 12; break;
      case 14: pos += 16; break;
      case 17: // Transform3D: row-major Basis, then origin
        value = Array.from({ length: 12 }, (_, i) => data.readFloatLE(pos + 4 * i));
        pos += 48;
        break;
      case 22: {
        const counts = u32();
        for (let i = (counts & 65535) + ((counts >>> 16) & 32767); i; --i) name();
        break;
      }
      case 24: check(u32() === 2, 'Expected internal resource'); u32(); break;
      default: throw new Error('Unsupported bundled variant ' + type);
    }
    values.push(value);
  }
  const nodeCount = field('node_count', 3);
  const end = field('nodes', 32) * 4 + pos;
  const rests = new Map();
  for (let i = 0; i < nodeCount; ++i) {
    pos += 8; // parent, owner
    const type = names[u32()];
    pos += 8; // name, instance
    const bones = new Map();
    for (let n = u32(); n; --n) {
      const property = names[u32()], value = values[u32()];
      if (type !== 'Skeleton3D') continue;
      const match = /^bones\/(\d+)\/(name|rest|parent)$/.exec(property);
      if (!match) continue;
      if (!bones.has(match[1])) bones.set(match[1], {});
      bones.get(match[1])[match[2]] = value;
    }
    for (const { name, rest, parent } of bones.values()) {
      check(typeof name === 'string' && Array.isArray(rest) && !rests.has(name), 'Invalid skeleton');
      rests.set(name, {rest: quaternion(rest.slice(0, 9)), origin: rest.slice(9), parent: bones.get(String(parent))?.name});
    }
    const groups = u32();
    pos += groups * 4;
  }
  check(pos === end, 'Unexpected node table boundary');
  const result = [];
  const positions = {};
  for (const [index, offset] of offsets.entries()) {
    pos = offset;
    if (string() !== 'Animation') continue;
    let animation;
    const tracks = new Map();
    for (let n = u32(); n; --n) {
      const property = name(), value = variant();
      if (property === 'resource_name') animation = value;
      const match = /^tracks\/(\d+)\/(\w+)$/.exec(property);
      if (!match) continue;
      const [, id, field] = match;
      if (!tracks.has(id)) tracks.set(id, Object.create(null));
      tracks.get(id)[field] = value;
    }
    check(pos === offsets[index + 1], 'Unexpected Animation boundary');
    for (const { type, enabled, path: bone, keys } of tracks.values()) {
      if (enabled === false) continue;
      if (type === 'position_3d') {
        check(rests.has(bone) && Buffer.isBuffer(keys) && keys.length && keys.length % 20 === 0,
          'Expected uncompressed position keys');
        positions[bone] = [];
        for (let i = 0; i < keys.length; i += 20) {
          const row = [0, 8, 12, 16].map(k => keys.readFloatLE(i+k));
          check(row.every(Number.isFinite) && row[0] > (positions[bone].at(-1)?.[0] ?? -Infinity),
            'Invalid position keys');
          positions[bone].push(row);
        }
        continue;
      }
      if (type !== 'rotation_3d') continue;
      check(animation && bone && Buffer.isBuffer(keys) && keys.length && keys.length % 24 === 0,
        'Expected uncompressed rotation keys');
      const samples = [];
      let previous = -Infinity;
      for (let i = 0; i < keys.length; i += 24) {
        // Godot stores time, transition, x, y, z, w. Preserve original values.
        const time = keys.readFloatLE(i);
        const q = [8, 12, 16, 20].map(j => keys.readFloatLE(i + j));
        check(Number.isFinite(time) && time > previous && Math.abs(Math.hypot(...q) - 1) < 1e-3,
          'Invalid rotation key');
        samples.push([time, ...q]);
        previous = time;
      }
      check(rests.has(bone), 'Missing bone rest: ' + bone);
      const chain = [];
      for (let b = bone; b; b = rests.get(b).parent) {
        check(chain.length < rests.size, 'Cyclic rest hierarchy');
        chain.unshift([b, rests.get(b).rest]);
      }
      result.push({ animation, bone, samples, rest: rests.get(bone).rest, chain });
    }
  }
  check(result.length, 'No enabled rotation_3d tracks');
  if (process.argv[2] === '--pose') return {bones: Object.fromEntries(rests), positions, rotations: result};
  return result;
}

function quaternion(m) {
  // Remove positive axis scale. Reject skew/reflection rather than infer a pose.
  const r = m.map((v, i) => {
    const j = i % 3;
    return v / Math.hypot(m[j], m[j + 3], m[j + 6]);
  });
  const [a,b,c,d,e,f,g,h,i] = r;
  check(Math.abs(a*(e*i-f*h) - b*(d*i-f*g) + c*(d*h-e*g) - 1) < 1e-6,
    'Unsupported rest basis');
  const candidates = [
    [1+a-e-i, b+d, c+g, h-f], [b+d, 1-a+e-i, f+h, c-g],
    [c+g, f+h, 1-a-e+i, d-b], [h-f, c-g, d-b, 1+a+e+i],
  ];
  const q = candidates.reduce((x, y) => Math.hypot(...x) > Math.hypot(...y) ? x : y);
  return q.map(v => v / Math.hypot(...q));
}

function excursion(samples) {
  const unit = ([, ...q]) => q.map(x => x / Math.hypot(...q));
  const first = unit(samples[0]);
  let max = 0;
  for (const sample of samples.slice(1)) {
    const dot = unit(sample).reduce((sum, x, i) => sum + first[i] * x, 0);
    max = Math.max(max, 2 * Math.acos(Math.min(1, Math.abs(dot))));
  }
  return max * 180 / Math.PI;
}

const args = process.argv.slice(2);
if (args[0] === '--samples' || args[0] === '--pose') {
  const out = fs.fstatSync(1);
  check(args.length === 2 && out.isFIFO(), 'Use --samples SCENE only with subprocess.PIPE');
  process.stdout.write(JSON.stringify(rotations(args[1])));
} else {
  check(args.length, 'Usage: node hand_motion.cjs SCENE ...');
  for (const file of args) {
    const tracks = rotations(file);
    const fingers = tracks.filter(t => /^(thumb|index|middle|ring|pinky)_0[123]_[lr]$/.test(t.bone));
    const degrees = fingers.map(t => excursion(t.samples));
    console.log(JSON.stringify({ file, rotations: tracks.length, fingers: fingers.length,
      multiKey: fingers.filter(t => t.samples.length > 1).length,
      movingAbove0_01Deg: degrees.filter(d => d > 0.01).length,
      maxDegreesFromFirst: degrees.length ? Math.max(...degrees) : null }));
  }
}
