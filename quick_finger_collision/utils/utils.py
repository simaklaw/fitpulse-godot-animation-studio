import bpy
import bmesh, mathutils, math
from mathutils import Vector, Matrix, Quaternion
from mathutils.bvhtree import BVHTree

###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################

def get_scene_settings(context=None):
    if context is None:
        context = bpy.context
    scene = context.scene
    return scene.quick_finger_collision

###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################

def bone_is_not_boundary(pb):
    if pb.parent is None:
        return False
    pb_parent = pb.parent
    if pb_parent.quick_finger_collision.enable is True and pb_parent.quick_finger_collision.collider is not None:
        return True
    else:
        return bone_is_not_boundary(pb_parent)

def get_all_boundary_bones(rig):
    bbones = []
    for pb in rig.pose.bones:
        if pb.quick_finger_collision.enable is False or pb.quick_finger_collision.collider is None: continue
        if bone_is_not_boundary(pb) is True: continue
        bbones.append(pb)
    return bbones

def get_rec_finger_bones(pb, arr):
    if len(pb.children) == 0:
        return arr
    for ch in pb.children:
        if ch.quick_finger_collision.enable is True and ch.quick_finger_collision.collider is not None:
            arr.append(ch)
        arr = get_rec_finger_bones(ch, arr)
    return arr

def get_all_finger_bones():
    # rigs = []
    # for obj in bpy.context.selected_objects:
    #     if obj.type != "ARMATURE": continue
    #     rigs.append(obj)

    rigs = [bpy.context.view_layer.objects.active]

    finger_chains = []
    for i, rig in enumerate(rigs):
        bbones = get_all_boundary_bones(rig)
        for bbone in bbones:
            finger_chain = get_rec_finger_bones(bbone, [bbone])
            finger_chains.append([i, finger_chain])

    return rigs, finger_chains

###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################

def create_capsule_mesh(length=1.0, margin=0.1, resolution=8):

    bm = bmesh.new()
    hh = max(length, 0) / 2
    offset = length / 2

    verts = []
    for ring in range(resolution):
        phi = (math.pi / 2) * (ring / resolution)
        z = hh + margin * math.sin(phi) + offset
        xy = margin * math.cos(phi)
        row = []
        for seg in range(resolution):
            theta = 2 * math.pi * seg / resolution
            row.append(bm.verts.new((xy * math.cos(theta), xy * math.sin(theta), z)))
        verts.append(row)

    top_pole = bm.verts.new((0, 0, hh + margin + offset))

    bottom_verts = []
    for ring in range(resolution):
        phi = (math.pi / 2) * (ring / resolution)
        z = -hh - margin * math.sin(phi) + offset
        xy = margin * math.cos(phi)
        row = []
        for seg in range(resolution):
            theta = 2 * math.pi * seg / resolution
            row.append(bm.verts.new((xy * math.cos(theta), xy * math.sin(theta), z)))
        bottom_verts.append(row)

    bot_pole = bm.verts.new((0, 0, -hh - margin + offset))

    for ring in range(resolution - 1):
        for seg in range(resolution):
            ns = (seg + 1) % resolution
            bm.faces.new([verts[ring][seg], verts[ring][ns], verts[ring + 1][ns], verts[ring + 1][seg]])

    for seg in range(resolution):
        ns = (seg + 1) % resolution
        bm.faces.new([verts[-1][seg], verts[-1][ns], top_pole])

    top_eq = verts[0]
    bot_eq = bottom_verts[0]
    for seg in range(resolution):
        ns = (seg + 1) % resolution
        bm.faces.new([top_eq[seg], bot_eq[seg], bot_eq[ns], top_eq[ns]])

    for ring in range(resolution - 1):
        for seg in range(resolution):
            ns = (seg + 1) % resolution
            bm.faces.new([bottom_verts[ring][seg], bottom_verts[ring + 1][seg], bottom_verts[ring + 1][ns], bottom_verts[ring][ns]])

    for seg in range(resolution):
        ns = (seg + 1) % resolution
        bm.faces.new([bottom_verts[-1][seg], bot_pole, bottom_verts[-1][ns]])

    bm.normal_update()
    bm.transform(mathutils.Matrix.Rotation(math.radians(-90), 4, 'X'))
    return bm

def merge_bmesh(bm1, bm2):
    vert_map = {}
    for v in bm2.verts:
        vert_map[v] = bm1.verts.new(v.co)
    bm1.verts.ensure_lookup_table()
    for e in bm2.edges:
        bm1.edges.new((vert_map[e.verts[0]], vert_map[e.verts[1]]))
    for f in bm2.faces:
        bm1.faces.new([vert_map[v] for v in f.verts])
    return bm1

def create_finger_chains_collider_bm(finger_chains):
    main_bm = None
    for i, finger_chain in enumerate(finger_chains):
        qfc = finger_chain.quick_finger_collision
        margin = qfc.margin
        bm = create_capsule_mesh(length=finger_chain.length, margin=margin * 1.1, resolution=8)
        bm.transform(finger_chain.matrix)
        if i == 0:
            main_bm = bm
        else:
            main_bm = merge_bmesh(main_bm, bm)
            bm.free()
    return main_bm

def create_mesh_collider_bvhtree(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    obj_eval = obj.evaluated_get(depsgraph)
    mesh_eval = obj_eval.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(mesh_eval)
    obj_eval.to_mesh_clear()
    bm.transform(obj.matrix_world)
    bvh = BVHTree.FromBMesh(bm)
    bm.free()
    return bvh

def collider_is_overapped(bm_fc, bvh_collider, backwards_direction, axis_id, rig, pose_bone):
    for i in range(1, 91):
        bm_temp = bm_fc.copy()
        angle = math.radians(i * backwards_direction)
        rot = Matrix.Rotation(angle, 4, 'XYZ'[axis_id])
        matrix_temp = pose_bone.matrix @ rot
        bm_temp.transform(pose_bone.matrix.inverted())
        bm_temp.transform(matrix_temp)
        bm_temp.transform(rig.matrix_world)
        bvh_finger = BVHTree.FromBMesh(bm_temp)
        if len(bvh_collider.overlap(bvh_finger)) == 0:
            pose_bone.matrix_basis = pose_bone.matrix_basis @ rot
            bpy.context.view_layer.update()
            break

def correct_finger_postion(rig, finger_chains):
    base_finger = finger_chains[0]
    qfc = base_finger.quick_finger_collision
    collider = qfc.collider
    axis_id = int(qfc.axis)
    backwards_direction = int(qfc.backwards_direction)
    bvh_collider = create_mesh_collider_bvhtree(collider)
    bm_fc = create_finger_chains_collider_bm(finger_chains)
    collider_is_overapped(bm_fc, bvh_collider, backwards_direction, axis_id, rig, base_finger)

###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################

def dt_rot_to_target(rig, pose_bone, target_point, bone_matrix):
    if pose_bone.parent:
        parent_world = rig.matrix_world @ pose_bone.parent.matrix
    else:
        parent_world = rig.matrix_world.copy()

    bone_world = rig.matrix_world @ bone_matrix
    current    = bone_world.col[1].to_3d().normalized()

    head_world = rig.matrix_world @ bone_matrix.translation
    target_dir = (target_point - head_world).normalized()

    dot  = max(-1.0, min(1.0, current.dot(target_dir)))
    axis = current.cross(target_dir)
    axis_len = axis.length

    if axis_len < 1e-6:
        if dot > 0:
            q_world = Quaternion()
        else:
            perp = current.orthogonal().normalized()
            q_world = Quaternion(perp, math.pi)
    else:
        axis.normalize()
        angle   = math.acos(dot)
        q_world = Quaternion(axis, angle)

    parent_rot = parent_world.to_3x3().normalized().to_quaternion()
    q_local    = parent_rot.inverted() @ q_world @ parent_rot

    pb_matrix = pose_bone.parent.matrix @ q_local.to_matrix().to_4x4() @ pose_bone.matrix_basis
    return pb_matrix

###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################

def any_finger_inside(rig, finger_chains):
    for finger_chain in finger_chains:
        qfc = finger_chain.quick_finger_collision
        collider = qfc.collider
        margin = qfc.margin
        head, tail = get_head_tail(rig, finger_chain, finger_chain.matrix)
        is_exist, closest, normal = get_closest_point(collider, tail)
        tail_vec = tail - closest
        finger_outside = (tail_vec.dot(normal) > 0 and (tail_vec).length >= margin)
        if finger_outside is False:
            return True
    return False

def get_base_rotation(pose_bone, axis_id):
    if pose_bone.parent:
        matrix = pose_bone.parent.matrix.inverted() @ pose_bone.matrix
    else:
        matrix = pose_bone.matrix
    rot_full = matrix.to_euler('XYZ')
    rot_basis = pose_bone.matrix_basis.to_euler('XYZ')
    return math.degrees(rot_full[axis_id]), math.degrees(rot_full[axis_id] - rot_basis[axis_id])

def set_current_angle(pose_bone, angle):
    if pose_bone.parent:
        parent_matrix = pose_bone.parent.matrix
        local_mat = parent_matrix.inverted() @ pose_bone.matrix
    else:
        local_mat = pose_bone.matrix

    rot = local_mat.to_euler('XYZ')
    rot.x = math.radians(angle)

    local_mat_new = rot.to_matrix().to_4x4()
    local_mat_new.translation = local_mat.translation

    if pose_bone.parent:
        local_mat_new = parent_matrix @ local_mat_new

    pose_bone.matrix = local_mat_new

def get_head_tail(rig, pose_bone, matrix):
    pb_world_matrix = rig.matrix_world @ matrix
    head = pb_world_matrix.translation
    tail = pb_world_matrix @ Vector((0, pose_bone.length, 0))
    return head, tail

def get_closest_point(obj, point):
    point = obj.matrix_world.inverted() @ point
    is_exist, closest_point, closest_normal, closest_face = obj.closest_point_on_mesh(point)

    if is_exist:
        closest_point   = obj.matrix_world @ closest_point
        closest_normal  = (obj.matrix_world.to_3x3() @ closest_normal).normalized()
        return True, closest_point, closest_normal

    return False, None, None

def angle_rot_to_target(rig, head, tail, matrix, target, axis_id):

    current_vec     = (tail - head).normalized()
    target_vec      = (target - head).normalized()
    matrix_inv      = (rig.matrix_world @ matrix).inverted()
    current_local   = matrix_inv.to_3x3() @ current_vec
    target_local    = matrix_inv.to_3x3() @ target_vec

    current_local[axis_id]  = 0.0
    target_local[axis_id]   = 0.0

    if current_local.length < 1e-6 or target_local.length < 1e-6:
        return 0

    angle = current_local.normalized().angle(target_local)
    cross = current_local.normalized().cross(target_local)
    if cross[axis_id] < 0:
        angle *= -1

    return angle

def finger_collision(rig, finger_chains, qfc_scene, grab_it=False):
    one_enable_limits = False
    for finger_chain in finger_chains:

        qfc = finger_chain.quick_finger_collision
        collider = qfc.collider
        margin = qfc.margin
        axis_id = int(qfc.axis)
        rot_limit_enable = bool(qfc.rot_limit_enable)
        if rot_limit_enable: one_enable_limits = True
        backwards_direction = int(qfc.backwards_direction)
        rot_min_limit = float(qfc.rot_min_limit)
        rot_max_limit = float(qfc.rot_max_limit)

        pb_matrix = finger_chain.matrix.copy()
        base_angle, constraints_angle = get_base_rotation(finger_chain, axis_id)
        final_angle = 0

        iterations = qfc_scene.iterations

        use_limits = 0
        for _ in range(iterations):
            head, tail = get_head_tail(rig, finger_chain, pb_matrix)

            is_exist, closest, normal = get_closest_point(collider, tail)
            if is_exist is False: continue

            tail_vec = tail - closest
            finger_outside = (tail_vec.dot(normal) > 0 and (tail_vec).length >= margin)
            if grab_it is False and finger_outside is True: continue

            target_point = closest + (normal * (margin * 1.1))
            angle = angle_rot_to_target(rig, head, tail, pb_matrix, target_point, axis_id)

            if finger_outside is False and angle == 0.0:
                if rot_limit_enable:
                    angle = math.radians(backwards_direction)
                else:
                    angle = math.radians(1)

            if angle != 0:
                final_angle += angle
                total_angle = base_angle + math.degrees(final_angle)
                if rot_limit_enable and total_angle < rot_min_limit:
                    use_limits = 1
                    break
                elif rot_limit_enable and total_angle > rot_max_limit:
                    use_limits = 2
                    break
                else:
                    rot = Matrix.Rotation(angle, 4, 'XYZ'[axis_id])
                    pb_matrix = pb_matrix @ rot

        if use_limits == 0:
            rot = Matrix.Rotation(final_angle, 4, 'XYZ'[axis_id])
            finger_chain.matrix_basis = finger_chain.matrix_basis @ rot
        elif use_limits == 1:
            set_current_angle(finger_chain, rot_min_limit + (constraints_angle * -1))
        elif use_limits == 2:
            set_current_angle(finger_chain, rot_max_limit + (constraints_angle * -1))
        bpy.context.view_layer.update()

    if len(finger_chains) > 1 and one_enable_limits and any_finger_inside(rig, finger_chains):
        correct_finger_postion(rig, finger_chains)
        # base_bone = finger_chains[0]
        # qfc = base_bone.quick_finger_collision
        # axis_id = int(qfc.axis)
        # backwards_direction = int(qfc.backwards_direction) * 2
        # rot = Matrix.Rotation(math.radians(backwards_direction), 4, 'XYZ'[axis_id])
        # for i in range(45):
        #     base_bone.matrix_basis = base_bone.matrix_basis @ rot
        #     bpy.context.view_layer.update()
        #     if any_finger_inside(rig, finger_chains) is False:
        #         break


###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################

def collide_all_fingers(grab_it):
    rigs, finger_chains = get_all_finger_bones()
    if len(finger_chains) == 0: return "Select Armature With Fingers"
    qfc_scene = get_scene_settings(context=None)
    for fc in finger_chains:
        rig = rigs[fc[0]]
        finger_chain = fc[1]
        finger_collision(rig, finger_chain, qfc_scene, grab_it=grab_it)

###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################

def select_bone(pb, select=True):
    if (5, 0, 0) <= bpy.app.version:
        pb.select = select
    else:
        pb.bone.select = select

def select_fingers():
    obj = bpy.context.view_layer.objects.active
    for pb in obj.pose.bones:
        if pb.quick_finger_collision.enable is True:
            select_bone(pb, select=True)
            obj.data.bones.active = pb.bone
        else:
            select_bone(pb, select=False)

###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
###################################################################################################################################################
