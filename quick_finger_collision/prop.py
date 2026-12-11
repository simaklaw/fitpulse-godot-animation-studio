import bpy
from .utils             import utils

################################################################################################################################################
################################################################################################################################################
################################################################################################################################################

def collider_object_update(self, object):
    if object is None or object.type != "MESH":
        return False
    return True

def update_prop(self, context, prop_name):
    active_pose_bone = context.active_pose_bone
    qfc_scene = utils.get_scene_settings(context=context)
    if qfc_scene.lock_update is False:
        if active_pose_bone is not None and context.selected_pose_bones is not None:
            qfc_scene.lock_update = True
            for b in context.selected_pose_bones:
                if b.name == active_pose_bone.name: continue
                setattr(b.quick_finger_collision, prop_name, getattr(self, prop_name))
            qfc_scene.lock_update = False

################################################################################################################################################
################################################################################################################################################
################################################################################################################################################

class quick_finger_collision(bpy.types.PropertyGroup):

    enable : bpy.props.BoolProperty(
                        name="Enable",
                        default=False,
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'enable'))

    collider : bpy.props.PointerProperty(
                        name="Object",
                        type=bpy.types.Object,
                        poll=collider_object_update,
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'collider'))

    axis : bpy.props.EnumProperty(
                        name="Target Axis",
                        items=[
                            ("0", "X Axis", "", 1),
                            ("2", "Z Axis", "", 2)
                        ],
                        default="0",
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'axis'))

    margin : bpy.props.FloatProperty(
                        name="Margin",
                        default=0.001,
                        precision=3,
                        min=0.0001,
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'margin'))

    rot_limit_enable : bpy.props.BoolProperty(
                        name="Enable limits",
                        default=False,
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'rot_limit_enable'))

    rot_min_limit : bpy.props.FloatProperty(
                        name="Minimum rotation angle(Axis)",
                        default=-90,
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'rot_min_limit'))

    rot_max_limit : bpy.props.FloatProperty(
                        name="Maximum rotation angle(Axis)",
                        default=90,
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'rot_max_limit'))

    backwards_direction : bpy.props.EnumProperty(
                        name="Finger backward bend direction(Axis)",
                        items=[
                            ("-1", "Negative", "Finger backward bend direction(negative axis)", 1),
                            ("1", "Positive", "Finger backward bend direction(positive axis)", 2)
                        ],
                        default="-1",
                        override={'LIBRARY_OVERRIDABLE'},
                        update=lambda s, c: update_prop(s, c, 'backwards_direction'))

################################################################################################################################################
################################################################################################################################################
################################################################################################################################################

class quick_finger_collision_scene(bpy.types.PropertyGroup):

    iterations : bpy.props.IntProperty(
                        name="Iterations",
                        default=20,
                        min=10,
                        max=100)

    lock_update : bpy.props.BoolProperty(
                        name="Lock Update",
                        default=False)
