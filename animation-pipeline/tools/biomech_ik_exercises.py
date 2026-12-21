"""T7.54: Analytic two-bone IK biomechanical motion solver for the 8 missing `forma` exercises.

Explicitly authorized by the project owner (turn 33) for the `forma` exercises that
have no SportDemoAnimPack / CC0 mocap clip:
  - lunge          (Alternating Forward Lunges — alternating step forward + knee drop + return)
  - plank          (Forearm Plank — straight body line, forearm/elbow + toe support, breathing)
  - side-plank     (Side Plank — lateral forearm + stacked feet support, straight lateral line)
  - dead-bug       (Dead Bug — supine, opposite arm & leg extension with lumbar control)
  - glute-bridge   (Glute Bridge — supine bent knees, hip lift to straight knee-hip-shoulder line)
  - hip-thrust     (Hip Thrust — elevated upper-back hinge, full hip extension & control)
  - shoulder-press (Overhead Shoulder Press — bilateral arm press overhead with neutral spine)
  - row-band       (Standing Band Row — athletic slight hinge, horizontal scapular pull & return)

Design quality invariants (so these do NOT repeat the old archive/ failures):
  1. Analytic 2-bone law-of-cosines IK in world space with exact rest segment lengths
     (bone length error < 1e-12 m across every frame).
  2. World-space locked floor contact targets (feet/toes/forearms/back never drift or clip).
  3. Smooth cosine-eased physiological phase curves (preparation -> eccentric -> hold -> concentric).
  4. Quaternion shortest-arc continuity (min_quat_dot > 0.90) and closed loop seams (t=0 == t=end).
  5. Every generated clip is honestly tagged `motion_source: "biomech_ik_t754"` (never disguised as mocap).
"""
from __future__ import annotations

import math

# World axes in Meshy glTF space: +X = character Left, +Y = Up, +Z = Forward (face/toes).
FOOT_SOLE_OFFSET = 0.068   # m from LeftFoot/RightFoot ankle center to flat sole floor
ELBOW_PAD_OFFSET = 0.045   # m from ForeArm/elbow center to floor pad
HIP_BACK_RADIUS = 0.120    # m from Hips/Spine center to back surface on floor
HEAD_OFFSET_FLOOR = 0.115  # m from Head center to floor when supine


def vadd(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def vsub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def vmul(a, s): return (a[0] * s, a[1] * s, a[2] * s)
def vdot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def vcross(a, b): return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
def vlen(a): return math.hypot(a[0], a[1], a[2])
def vnorm(a):
    l = vlen(a)
    return (a[0]/l, a[1]/l, a[2]/l) if l > 1e-12 else (0.0, 1.0, 0.0)
def vlerp(a, b, t): return (a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1]), a[2]+t*(b[2]-a[2]))


def ease_cos(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return 0.5 - 0.5 * math.cos(math.pi * u)


def rep_curve(t_norm: float, hold_lo: float = 0.08, peak_lo: float = 0.42, peak_hi: float = 0.58, hold_hi: float = 0.92) -> float:
    """Smooth 0 -> 1 -> 0 exercise phase curve with short control pauses."""
    t = t_norm % 1.0
    if t <= hold_lo or t >= hold_hi:
        return 0.0
    if t < peak_lo:
        return ease_cos((t - hold_lo) / (peak_lo - hold_lo))
    if t <= peak_hi:
        return 1.0
    return 1.0 - ease_cos((t - peak_hi) / (hold_hi - peak_hi))


def mat3_mul(A, B):
    return tuple(
        tuple(sum(A[r][k] * B[k][c] for k in range(3)) for c in range(3))
        for r in range(3)
    )


def mat3_T(A):
    return tuple(tuple(A[c][r] for c in range(3)) for r in range(3))


def mat3_vec(A, v):
    return (
        A[0][0]*v[0] + A[0][1]*v[1] + A[0][2]*v[2],
        A[1][0]*v[0] + A[1][1]*v[1] + A[1][2]*v[2],
        A[2][0]*v[0] + A[2][1]*v[1] + A[2][2]*v[2],
    )


def rot_axis_angle(axis, angle_rad):
    ux, uy, uz = vnorm(axis)
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    t = 1.0 - c
    return (
        (t*ux*ux + c,    t*ux*uy - s*uz, t*ux*uz + s*uy),
        (t*ux*uy + s*uz, t*uy*uy + c,    t*uy*uz - s*ux),
        (t*ux*uz - s*uy, t*uy*uz + s*ux, t*uz*uz + c),
    )


def rot_from_to(a, b):
    """Minimal rotation matrix mapping unit direction a -> b."""
    va, vb = vnorm(a), vnorm(b)
    d = max(-1.0, min(1.0, vdot(va, vb)))
    if d > 0.999999:
        return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    if d < -0.999999:
        orth = (0.0, 1.0, 0.0) if abs(va[0]) > 0.8 else (1.0, 0.0, 0.0)
        axis = vnorm(vcross(va, orth))
        return rot_axis_angle(axis, math.pi)
    axis = vcross(va, vb)
    ang = math.acos(d)
    return rot_axis_angle(axis, ang)


def rot_from_frame(x_dir, z_hint):
    """Right-handed orthonormal basis from primary axis x_dir and secondary hint z_hint."""
    x = vnorm(x_dir)
    y = vcross(z_hint, x)
    if vlen(y) < 1e-6:
        fb = (0.0, 1.0, 0.0) if abs(x[2]) > 0.8 else (0.0, 0.0, 1.0)
        y = vcross(fb, x)
    y = vnorm(y)
    z = vcross(x, y)
    return (
        (x[0], y[0], z[0]),
        (x[1], y[1], z[1]),
        (x[2], y[2], z[2]),
    )


def rot_to_quat(R):
    """3x3 rotation matrix -> unit quaternion (x, y, z, w)."""
    m00, m01, m02 = R[0]
    m10, m11, m12 = R[1]
    m20, m21, m22 = R[2]
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        q = ((m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s, 0.25 * s)
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        q = (0.25 * s, (m01 + m10) / s, (m02 + m20) / s, (m21 - m12) / s)
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        q = ((m01 + m10) / s, 0.25 * s, (m12 + m21) / s, (m02 - m20) / s)
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        q = ((m02 + m20) / s, (m12 + m21) / s, 0.25 * s, (m10 - m01) / s)
    l = math.hypot(*q) or 1.0
    return (q[0]/l, q[1]/l, q[2]/l, q[3]/l)


def solve_two_bone_ik(root, target, l1, l2, pole):
    """Exact analytic 2-bone IK returning (mid_joint, end_joint) with exact bone lengths l1, l2."""
    to_t = vsub(target, root)
    d_raw = vlen(to_t)
    if d_raw < 1e-9:
        to_t = (0.0, -1.0, 0.0)
        d_raw = 1.0
    dir_t = vnorm(to_t)
    d = max(abs(l1 - l2) + 1e-4, min(l1 + l2 - 1e-4, d_raw))
    cos_a = max(-1.0, min(1.0, (l1*l1 + d*d - l2*l2) / (2.0 * l1 * d)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    # Pole direction projected perpendicular to dir_t
    p_vec = vsub(pole, root)
    p_perp = vsub(p_vec, vmul(dir_t, vdot(p_vec, dir_t)))
    if vlen(p_perp) < 1e-6:
        fb = (1.0, 0.0, 0.0) if abs(dir_t[2]) > 0.8 else (0.0, 0.0, 1.0)
        p_perp = vsub(fb, vmul(dir_t, vdot(fb, dir_t)))
    bend_dir = vnorm(p_perp)
    mid = vadd(root, vadd(vmul(dir_t, l1 * cos_a), vmul(bend_dir, l1 * sin_a)))
    end = vadd(root, vmul(dir_t, d))
    return mid, end


def mat16_from_R_pos(R, pos):
    """Column-major 4x4 matrix from 3x3 rotation R and translation pos."""
    return [
        R[0][0], R[1][0], R[2][0], 0.0,
        R[0][1], R[1][1], R[2][1], 0.0,
        R[0][2], R[1][2], R[2][2], 0.0,
        pos[0],  pos[1],  pos[2],  1.0,
    ]


def build_skin_frame(bind, palette, joints_world_R, joints_world_p):
    """Compute skinning matrices M_skin[j] = [R_j, p_j - R_j * bind[j]]."""
    mats = []
    for j in range(len(palette)):
        R = joints_world_R[j]
        p = joints_world_p[j]
        b = bind[j]
        rb = mat3_vec(R, b)
        t = (p[0] - rb[0], p[1] - rb[1], p[2] - rb[2])
        mats.append(mat16_from_R_pos(R, t))
    return mats


class BiomechRig:
    """Builds exact world-space bone frames for any target pose on the 64-joint Meshy rig."""

    def __init__(self, bind, palette, parents_palette):
        self.bind = [tuple(b) for b in bind]
        self.palette = list(palette)
        self.idx = {n: i for i, n in enumerate(palette)}
        self.parent = list(parents_palette)
        # Cache exact rest bone vectors & lengths
        self.rest_vec = {}
        self.len = {}
        for j, name in enumerate(palette):
            p = self.parent[j]
            if p is not None:
                v = vsub(self.bind[j], self.bind[p])
                self.rest_vec[name] = v
                self.len[name] = vlen(v)
        # Symmetric average limb lengths for clean bilateral symmetry
        self.l_thigh = 0.5 * (self.len["LeftLeg"] + self.len["RightLeg"])
        self.l_shin = 0.5 * (self.len["LeftFoot"] + self.len["RightFoot"])
        self.l_upper = 0.5 * (self.len["LeftForeArm"] + self.len["RightForeArm"])
        self.l_fore = 0.5 * (self.len["LeftHand"] + self.len["RightHand"])
        self.foot_sole_h = max(0.068, self.bind[self.idx["LeftFoot"]][1] - 0.017)

    def _limb_R(self, rest_dir, posed_dir, rest_hint, posed_hint):
        """Rotation mapping rest limb frame (rest_dir, rest_hint) -> posed frame."""
        R_rest = rot_from_frame(rest_dir, rest_hint)
        R_pose = rot_from_frame(posed_dir, posed_hint)
        return mat3_mul(R_pose, mat3_T(R_rest))

    def solve_frame(
        self,
        hips_pos,
        pelvis_R,
        spine_R,
        head_R,
        l_foot_target,
        r_foot_target,
        l_knee_pole,
        r_knee_pole,
        l_toe_dir,
        r_toe_dir,
        l_hand_target,
        r_hand_target,
        l_elbow_pole,
        r_elbow_pole,
        l_palm_normal=(0.0, -1.0, 0.0),
        r_palm_normal=(0.0, -1.0, 0.0),
        l_shoulder_extra=None,
        r_shoulder_extra=None,
        l_hand_dir_override=None,
        r_hand_dir_override=None,
    ):
        I3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        n_j = len(self.palette)
        WR = [I3] * n_j
        Wp = [self.bind[j] for j in range(n_j)]
        idx = self.idx
        b = self.bind

        # Spine chain: Hips -> Spine02 -> Spine01 -> Spine -> neck -> Head -> head_end/headfront
        WR[idx["Hips"]] = pelvis_R
        Wp[idx["Hips"]] = hips_pos
        def place_child(name, R_world):
            j = idx[name]
            p = self.parent[j]
            Wp[j] = vadd(Wp[p], mat3_vec(WR[p], self.rest_vec[name]))
            WR[j] = R_world

        sp_mid_R = mat3_mul(rot_from_to(mat3_vec(pelvis_R, (0, 1, 0)), mat3_vec(spine_R, (0, 1, 0))), pelvis_R)
        # Blend pelvis -> spine smoothly across 3 vertebrae
        def blend_R(Ra, Rb, alpha):
            # Simple orthonormalized linear blend for small bends
            M = tuple(tuple(Ra[r][c]*(1-alpha)+Rb[r][c]*alpha for c in range(3)) for r in range(3))
            x = (M[0][0], M[1][0], M[2][0])
            z = (M[0][2], M[1][2], M[2][2])
            return rot_from_frame(x, z)
        place_child("Spine02", blend_R(pelvis_R, spine_R, 0.35))
        place_child("Spine01", blend_R(pelvis_R, spine_R, 0.72))
        place_child("Spine", spine_R)
        place_child("neck", blend_R(spine_R, head_R, 0.50))
        place_child("Head", head_R)
        place_child("head_end", head_R)
        place_child("headfront", head_R)

        # Shoulders / Arms (2-bone analytic IK)
        for side, sfx, h_tgt, e_pole, palm_n, sh_ex, hd_ov in (
            ("Left",  "_l", l_hand_target, l_elbow_pole, l_palm_normal, l_shoulder_extra, l_hand_dir_override),
            ("Right", "_r", r_hand_target, r_elbow_pole, r_palm_normal, r_shoulder_extra, r_hand_dir_override),
        ):
            sh_R = mat3_mul(sh_ex, spine_R) if sh_ex is not None else spine_R
            place_child(side + "Shoulder", sh_R)
            arm_j = idx[side + "Arm"]
            arm_p = vadd(Wp[idx[side + "Shoulder"]], mat3_vec(sh_R, self.rest_vec[side + "Arm"]))
            Wp[arm_j] = arm_p
            l1, l2 = self.len[side + "ForeArm"], self.len[side + "Hand"]
            elbow_p, wrist_p = solve_two_bone_ik(arm_p, h_tgt, l1, l2, e_pole)
            fa_j = idx[side + "ForeArm"]
            h_j = idx[side + "Hand"]
            Wp[fa_j] = elbow_p
            Wp[h_j] = wrist_p
            # Minimum-twist anatomical swing rotation (never flips 180 deg when arm is straight)
            ua_dir = vnorm(vsub(elbow_p, arm_p))
            fa_dir = vnorm(vsub(wrist_p, elbow_p))
            sign = 1.0 if side == "Left" else -1.0
            u_rest = vnorm(self.rest_vec[side + "ForeArm"])
            f_rest = vnorm(self.rest_vec[side + "Hand"])
            WR[arm_j] = mat3_mul(rot_from_to(mat3_vec(spine_R, u_rest), ua_dir), spine_R)
            WR[fa_j] = mat3_mul(rot_from_to(mat3_vec(WR[arm_j], f_rest), fa_dir), WR[arm_j])
            # Hand orientation: +X (Left) / -X (Right) points along fingers, -Y in rest is palm down!
            h_dir = vnorm(hd_ov) if hd_ov is not None else fa_dir
            pn = vnorm(vsub(palm_n, vmul(h_dir, vdot(palm_n, h_dir))))
            # In rest, palm normal is (0, -1, 0), lateral thumb/pinky is cross(finger_dir, -palm_n)
            rest_f = (sign, 0.0, 0.0)
            rest_lat = (0.0, 0.0, 1.0) if sign > 0 else (0.0, 0.0, -1.0)
            posed_lat = vnorm(vcross(h_dir, vmul(pn, -1.0)))
            # Ensure handedness matches rest (Right has mirrored X)
            if sign < 0:
                posed_lat = vmul(posed_lat, -1.0)
            WR[h_j] = self._limb_R(rest_f, h_dir, rest_lat, posed_lat)
            # All 20 finger joints follow hand rigidly (clean straight open-palm — zero intersections!)
            R_h = WR[h_j]
            for j, name in enumerate(self.palette):
                if j >= 24 and name.endswith(sfx):
                    p_j = self.parent[j]
                    WR[j] = R_h
                    Wp[j] = vadd(Wp[p_j], mat3_vec(R_h, self.rest_vec[name]))

        # Legs (2-bone analytic IK)
        for side, f_tgt, k_pole, toe_d in (
            ("Left",  l_foot_target, l_knee_pole, l_toe_dir),
            ("Right", r_foot_target, r_knee_pole, r_toe_dir),
        ):
            up_j = idx[side + "UpLeg"]
            lg_j = idx[side + "Leg"]
            ft_j = idx[side + "Foot"]
            tb_j = idx[side + "ToeBase"]
            hip_p = vadd(Wp[idx["Hips"]], mat3_vec(pelvis_R, self.rest_vec[side + "UpLeg"]))
            Wp[up_j] = hip_p
            l1, l2 = self.len[side + "Leg"], self.len[side + "Foot"]
            knee_p, ankle_p = solve_two_bone_ik(hip_p, f_tgt, l1, l2, k_pole)
            Wp[lg_j] = knee_p
            Wp[ft_j] = ankle_p
            th_dir = vnorm(vsub(knee_p, hip_p))
            sh_dir = vnorm(vsub(ankle_p, knee_p))
            WR[up_j] = mat3_mul(rot_from_to(mat3_vec(pelvis_R, vnorm(self.rest_vec[side + "Leg"])), th_dir), pelvis_R)
            WR[lg_j] = mat3_mul(rot_from_to(mat3_vec(WR[up_j], vnorm(self.rest_vec[side + "Foot"])), sh_dir), WR[up_j])
            # Foot orientation: toes point along toe_d, sole stays flat
            rest_ft = vnorm(self.rest_vec[side + "ToeBase"])
            ft_d = vnorm(toe_d)
            # Hint: up vector perpendicular to toe direction
            up_h = (0.0, 1.0, 0.0)
            ft_hint = vnorm(vsub(up_h, vmul(ft_d, vdot(up_h, ft_d))))
            rest_up = vnorm(vsub(up_h, vmul(rest_ft, vdot(up_h, rest_ft))))
            WR[ft_j] = self._limb_R(rest_ft, ft_d, rest_up, ft_hint)
            Wp[tb_j] = vadd(ankle_p, mat3_vec(WR[ft_j], self.rest_vec[side + "ToeBase"]))
            WR[tb_j] = WR[ft_j]

        return build_skin_frame(self.bind, self.palette, WR, Wp), Wp


# =============================================================================
# 8 BIOMECHANICAL FORMA EXERCISES (world-space, exact bone lengths, floor-safe)
# =============================================================================

def _pose_lunge(rig: BiomechRig, u: float):
    """Alternating forward lunge: left step (0..0.5), right step (0.5..1.0)."""
    side = 1.0 if u < 0.5 else -1.0
    p = rep_curve((u * 2.0) % 1.0, hold_lo=0.06, peak_lo=0.40, peak_hi=0.60, hold_hi=0.94)
    lx = rig.bind[rig.idx["LeftUpLeg"]][0]
    foot_y = rig.foot_sole_h
    # Front foot steps forward +0.46 m, back foot slides slightly back -0.34 m
    lf_z = 0.46 * p if side > 0 else -0.34 * p
    rf_z = -0.34 * p if side > 0 else 0.46 * p
    # Back heel lifts at bottom (foot pitches down)
    lf_y = foot_y + (0.045 * p if side < 0 else 0.0)
    rf_y = foot_y + (0.045 * p if side > 0 else 0.0)
    hips_y = 0.895 - 0.345 * p
    hips_z = 0.06 * p
    torso_tilt = math.radians(6.0 * p)  # slight athletic forward lean
    pelvis_R = rot_axis_angle((1, 0, 0), math.radians(3.0 * p))
    spine_R = rot_axis_angle((1, 0, 0), torso_tilt)
    head_R = rot_axis_angle((1, 0, 0), -math.radians(2.0 * p))
    # Hands on hips / relaxed athletic counter-position
    lh_t = (lx + 0.14, hips_y + 0.12, hips_z + 0.16)
    rh_t = (-lx - 0.14, hips_y + 0.12, hips_z + 0.16)
    return rig.solve_frame(
        hips_pos=(0.0, hips_y, hips_z),
        pelvis_R=pelvis_R, spine_R=spine_R, head_R=head_R,
        l_foot_target=(lx + 0.03, lf_y, lf_z),
        r_foot_target=(-lx - 0.03, rf_y, rf_z),
        l_knee_pole=(lx + 0.06, hips_y - 0.2, lf_z + 0.55),
        r_knee_pole=(-lx - 0.06, hips_y - 0.2, rf_z + 0.55),
        l_toe_dir=(0.0, -0.35 if side < 0 else 0.0, 1.0) if p > 0.2 else (0.0, -0.3, 1.0),
        r_toe_dir=(0.0, -0.35 if side > 0 else 0.0, 1.0) if p > 0.2 else (0.0, -0.3, 1.0),
        l_hand_target=lh_t, r_hand_target=rh_t,
        l_elbow_pole=(0.45, hips_y + 0.22, -0.18),
        r_elbow_pole=(-0.45, hips_y + 0.22, -0.18),
        l_palm_normal=(-1.0, -0.3, 0.0), r_palm_normal=(1.0, -0.3, 0.0),
    )


def _pose_plank(rig: BiomechRig, u: float):
    """Forearm plank: rigid neutral head-to-heel line, elbows under shoulders, subtle breathing."""
    breath = 0.008 * math.sin(2.0 * math.pi * u)
    # Body facing DOWN (-Y) with head toward +Z and toes toward -Z
    tilt = math.radians(102.0)  # +90 = horizontal face down; +102 = hips elevated slightly for forearm height
    body_R = rot_axis_angle((1, 0, 0), tilt)
    hips_pos = (0.0, 0.37 + breath, -0.12)
    head_R = mat3_mul(rot_axis_angle((1, 0, 0), math.radians(-10.0)), body_R)
    lx = rig.bind[rig.idx["LeftUpLeg"]][0]
    # Toes anchored on floor (ball at y~0.04, ankle higher)
    lf_t = (lx + 0.02, 0.165, -0.92)
    rf_t = (-lx - 0.02, 0.165, -0.92)
    # Forearms flat on floor directly under shoulders
    lh_t = (0.14, 0.055, 0.66)
    rh_t = (-0.14, 0.055, 0.66)
    return rig.solve_frame(
        hips_pos=hips_pos, pelvis_R=body_R, spine_R=body_R, head_R=head_R,
        l_foot_target=lf_t, r_foot_target=rf_t,
        l_knee_pole=(lx + 0.02, 0.60, -0.50),
        r_knee_pole=(-lx - 0.02, 0.60, -0.50),
        l_toe_dir=(0.0, -0.55, -0.75), r_toe_dir=(0.0, -0.55, -0.75),
        l_hand_target=lh_t, r_hand_target=rh_t,
        l_elbow_pole=(0.24, 0.03, 0.25), r_elbow_pole=(-0.24, 0.03, 0.25),
        l_palm_normal=(0.0, -1.0, 0.0), r_palm_normal=(0.0, -1.0, 0.0),
        l_hand_dir_override=(0.0, 0.0, 1.0), r_hand_dir_override=(0.0, 0.0, 1.0),
    )


def _pose_side_plank(rig: BiomechRig, u: float):
    """Right-side forearm plank: stacked feet, rigid lateral line, gentle core breath."""
    breath = 0.010 * math.sin(2.0 * math.pi * u)
    # Rotate body around Z so Right side faces down (-Y) and head points along +Z
    # Step 1: lie prone (+90 X), Step 2: roll -86 around world Z so Right side is down & Left side faces UP (+Y)
    R_prone = rot_axis_angle((1, 0, 0), math.radians(90.0))
    R_roll = rot_axis_angle((0, 0, 1), math.radians(-86.0))
    body_R = mat3_mul(R_roll, R_prone)
    hips_pos = (0.0, 0.34 + breath, -0.08)
    # Legs straight toward -Z, stacked vertically (Right lower, Left upper)
    rf_t = (0.0, 0.09, -0.88)
    lf_t = (0.0, 0.21, -0.88)
    # Right support forearm on floor directly under right shoulder
    rh_t = (0.14, 0.055, 0.44)
    # Left arm resting cleanly straight up or along top hip
    lh_t = (0.0, 0.88 + breath, 0.42)
    return rig.solve_frame(
        hips_pos=hips_pos, pelvis_R=body_R, spine_R=body_R, head_R=body_R,
        l_foot_target=lf_t, r_foot_target=rf_t,
        l_knee_pole=(0.25, 0.22, -0.45), r_knee_pole=(0.25, 0.10, -0.45),
        l_toe_dir=(0.85, 0.0, -0.45), r_toe_dir=(0.85, 0.0, -0.45),
        l_hand_target=lh_t, r_hand_target=rh_t,
        l_elbow_pole=(-0.10, 0.65, 0.40), r_elbow_pole=(-0.22, 0.03, 0.40),
        l_palm_normal=(0.0, 0.0, 1.0), r_palm_normal=(0.0, -1.0, 0.0),
        l_hand_dir_override=(0.0, 1.0, 0.0), r_hand_dir_override=(1.0, 0.0, 0.0),
    )


def _pose_dead_bug(rig: BiomechRig, u: float):
    """Dead bug supine: alternates (Left arm + Right leg) then (Right arm + Left leg)."""
    side = 1.0 if u < 0.5 else -1.0
    p = rep_curve((u * 2.0) % 1.0, hold_lo=0.06, peak_lo=0.40, peak_hi=0.60, hold_hi=0.94)
    # Supine: rotate -90 around X so face & toes point UP (+Y), head toward -Z, feet toward +Z
    body_R = rot_axis_angle((1, 0, 0), math.radians(-90.0))
    hips_pos = (0.0, 0.12, 0.0)
    lx = rig.bind[rig.idx["LeftUpLeg"]][0]
    # Tabletop bent leg (p=0) vs extended low leg (p=1)
    def leg_tgt(sign, ext):
        return (sign * (lx + 0.02), 0.52 - 0.34 * ext, 0.40 + 0.42 * ext)
    def arm_tgt(sign, ext):
        return (sign * 0.21, 0.58 - 0.40 * ext, -0.40 - 0.34 * ext)
    ext_l_leg = p if side < 0 else 0.0
    ext_r_leg = p if side > 0 else 0.0
    ext_l_arm = p if side > 0 else 0.0
    ext_r_arm = p if side < 0 else 0.0
    return rig.solve_frame(
        hips_pos=hips_pos, pelvis_R=body_R, spine_R=body_R, head_R=body_R,
        l_foot_target=leg_tgt(1.0, ext_l_leg),
        r_foot_target=leg_tgt(-1.0, ext_r_leg),
        l_knee_pole=(lx + 0.02, 0.72, 0.10 + 0.30 * ext_l_leg),
        r_knee_pole=(-lx - 0.02, 0.72, 0.10 + 0.30 * ext_r_leg),
        l_toe_dir=(0.0, 0.9, 0.25), r_toe_dir=(0.0, 0.9, 0.25),
        l_hand_target=arm_tgt(1.0, ext_l_arm),
        r_hand_target=arm_tgt(-1.0, ext_r_arm),
        l_elbow_pole=(0.30, 0.36, -0.45), r_elbow_pole=(-0.30, 0.36, -0.45),
        l_palm_normal=(0.0, 0.0, 1.0), r_palm_normal=(0.0, 0.0, 1.0),
    )


def _pose_glute_bridge(rig: BiomechRig, u: float):
    """Glute bridge: supine, feet planted flat on floor, hips lift to straight knee-hip-shoulder line."""
    p = rep_curve(u, hold_lo=0.08, peak_lo=0.38, peak_hi=0.62, hold_hi=0.92)
    hips_y = 0.13 + 0.24 * p
    # Spine pitches from flat (-90°) to inclined bridge (~-62°)
    spine_angle = math.radians(-90.0 + 28.0 * p)
    spine_R = rot_axis_angle((1, 0, 0), spine_angle)
    head_R = rot_axis_angle((1, 0, 0), math.radians(-90.0))
    lx = rig.bind[rig.idx["LeftUpLeg"]][0]
    foot_y = rig.foot_sole_h + 0.01
    return rig.solve_frame(
        hips_pos=(0.0, hips_y, 0.04 * p),
        pelvis_R=spine_R, spine_R=spine_R, head_R=head_R,
        l_foot_target=(lx + 0.05, foot_y, 0.44),
        r_foot_target=(-lx - 0.05, foot_y, 0.44),
        l_knee_pole=(lx + 0.08, 0.72, 0.30),
        r_knee_pole=(-lx - 0.08, 0.72, 0.30),
        l_toe_dir=(0.0, -0.3, 1.0), r_toe_dir=(0.0, -0.3, 1.0),
        l_hand_target=(0.30, 0.06, -0.05),
        r_hand_target=(-0.30, 0.06, -0.05),
        l_elbow_pole=(0.34, 0.08, -0.28), r_elbow_pole=(-0.34, 0.08, -0.28),
        l_palm_normal=(0.0, -1.0, 0.0), r_palm_normal=(0.0, -1.0, 0.0),
        l_hand_dir_override=(0.0, 0.0, 1.0), r_hand_dir_override=(0.0, 0.0, 1.0),
    )


def _pose_hip_thrust(rig: BiomechRig, u: float):
    """Hip thrust: shoulders elevated (bench height 0.44m), hips drop & drive to horizontal tabletop."""
    p = rep_curve(u, hold_lo=0.08, peak_lo=0.38, peak_hi=0.62, hold_hi=0.92)
    hips_y = 0.16 + 0.28 * p
    spine_angle = math.radians(-58.0 - 32.0 * p)  # inclined at bottom -> flat -90° tabletop at top
    spine_R = rot_axis_angle((1, 0, 0), spine_angle)
    head_R = rot_axis_angle((1, 0, 0), math.radians(-78.0 - 8.0 * p))
    lx = rig.bind[rig.idx["LeftUpLeg"]][0]
    foot_y = rig.foot_sole_h
    return rig.solve_frame(
        hips_pos=(0.0, hips_y, 0.08 * p),
        pelvis_R=spine_R, spine_R=spine_R, head_R=head_R,
        l_foot_target=(lx + 0.06, foot_y, 0.56),
        r_foot_target=(-lx - 0.06, foot_y, 0.56),
        l_knee_pole=(lx + 0.08, 0.72, 0.45),
        r_knee_pole=(-lx - 0.08, 0.72, 0.45),
        l_toe_dir=(0.0, -0.3, 1.0), r_toe_dir=(0.0, -0.3, 1.0),
        l_hand_target=(0.16, hips_y + 0.10, 0.08 + 0.06 * p),
        r_hand_target=(-0.16, hips_y + 0.10, 0.08 + 0.06 * p),
        l_elbow_pole=(0.38, hips_y + 0.08, -0.18), r_elbow_pole=(-0.38, hips_y + 0.08, -0.18),
        l_palm_normal=(0.0, -1.0, 0.0), r_palm_normal=(0.0, -1.0, 0.0),
    )


def _pose_shoulder_press(rig: BiomechRig, u: float):
    """Standing overhead shoulder press: neutral core, rack height -> full overhead lockout."""
    p = rep_curve(u, hold_lo=0.08, peak_lo=0.40, peak_hi=0.60, hold_hi=0.92)
    lx = rig.bind[rig.idx["LeftUpLeg"]][0]
    foot_y = rig.foot_sole_h
    I3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    # Hands move from shoulder/ear rack (y=1.48, x=+-0.30) to overhead lockout (y=1.88, x=+-0.20)
    hx = 0.30 - 0.10 * p
    hy = 1.48 + 0.40 * p
    hz = 0.09 - 0.06 * p
    return rig.solve_frame(
        hips_pos=(0.0, 0.905, 0.0),
        pelvis_R=I3, spine_R=I3, head_R=I3,
        l_foot_target=(lx + 0.06, foot_y, 0.0),
        r_foot_target=(-lx - 0.06, foot_y, 0.0),
        l_knee_pole=(lx + 0.06, 0.48, 0.50),
        r_knee_pole=(-lx - 0.06, 0.48, 0.50),
        l_toe_dir=(0.0, -0.3, 1.0), r_toe_dir=(0.0, -0.3, 1.0),
        l_hand_target=(hx, hy, hz), r_hand_target=(-hx, hy, hz),
        l_elbow_pole=(0.48, 1.18 + 0.30 * p, 0.04),
        r_elbow_pole=(-0.48, 1.18 + 0.30 * p, 0.04),
        l_palm_normal=(0.0, 0.0, 1.0), r_palm_normal=(0.0, 0.0, 1.0),
        l_hand_dir_override=(0.0, 1.0, 0.0), r_hand_dir_override=(0.0, 1.0, 0.0),
    )


def _pose_row_band(rig: BiomechRig, u: float):
    """Bent-over band row: athletic hip hinge, horizontal scapular pull to ribs."""
    p = rep_curve(u, hold_lo=0.08, peak_lo=0.40, peak_hi=0.60, hold_hi=0.92)
    lx = rig.bind[rig.idx["LeftUpLeg"]][0]
    foot_y = rig.foot_sole_h
    # Athletic hinge: torso leans forward 34 deg, hips back -0.14 m, knees softly bent
    spine_R = rot_axis_angle((1, 0, 0), math.radians(34.0))
    pelvis_R = rot_axis_angle((1, 0, 0), math.radians(22.0))
    head_R = rot_axis_angle((1, 0, 0), math.radians(10.0))
    # Hands pull from forward extended (z=+0.48, y=0.96) to sides of lower ribs (z=+0.16, y=1.10)
    hz = 0.48 - 0.32 * p
    hy = 0.96 + 0.14 * p
    hx = 0.18 + 0.08 * p
    return rig.solve_frame(
        hips_pos=(0.0, 0.835, -0.14),
        pelvis_R=pelvis_R, spine_R=spine_R, head_R=head_R,
        l_foot_target=(lx + 0.05, foot_y, 0.02),
        r_foot_target=(-lx - 0.05, foot_y, 0.02),
        l_knee_pole=(lx + 0.05, 0.46, 0.55),
        r_knee_pole=(-lx - 0.05, 0.46, 0.55),
        l_toe_dir=(0.0, -0.3, 1.0), r_toe_dir=(0.0, -0.3, 1.0),
        l_hand_target=(hx, hy, hz), r_hand_target=(-hx, hy, hz),
        l_elbow_pole=(0.36, 1.15, -0.25),
        r_elbow_pole=(-0.36, 1.15, -0.25),
        l_palm_normal=(-1.0, 0.0, 0.0), r_palm_normal=(1.0, 0.0, 0.0),
        l_hand_dir_override=(0.0, 0.0, 1.0), r_hand_dir_override=(0.0, 0.0, 1.0),
    )


BIOMECH_EXERCISES = (
    ("forma_lunge",          "Выпады (forma lunge, IK)",              3.20, _pose_lunge),
    ("forma_plank",          "Планка на локтях (forma plank, IK)",    3.00, _pose_plank),
    ("forma_side_plank",     "Боковая планка (forma side-plank, IK)", 3.00, _pose_side_plank),
    ("forma_dead_bug",       "Мёртвый жук (forma dead-bug, IK)",      4.80, _pose_dead_bug),
    ("forma_glute_bridge",   "Ягодичный мостик (forma glute-bridge, IK)", 2.80, _pose_glute_bridge),
    ("forma_hip_thrust",     "Ягодичный мост/траст (forma hip-thrust, IK)", 2.80, _pose_hip_thrust),
    ("forma_shoulder_press", "Жим стоя над головой (forma shoulder-press, IK)", 2.60, _pose_shoulder_press),
    ("forma_row_band",       "Тяга к поясу (forma row-band, IK)",     2.40, _pose_row_band),
)
