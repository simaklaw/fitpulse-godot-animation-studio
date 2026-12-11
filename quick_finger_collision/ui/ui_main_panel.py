import bpy
from ..utils            import utils

###################################################################################################################
###################################################################################################################
###################################################################################################################

class OBJECT_PT_QUICK_FINGER_COLLISION_PANEL(bpy.types.Panel):
    bl_category = 'Quick Finger Collision'
    bl_label = 'Quick Finger Collision'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'

    @classmethod
    def poll(cls,context):
        obj = context.view_layer.objects.active
        if not obj or obj.type != "ARMATURE" or obj.mode != "POSE" or context.selected_pose_bones is None:
            return False
        return True

    def draw(self, context):
        layout = self.layout

        # qfc_scene = utils.get_scene_settings(context=None)
        # row = layout.row(align=True)
        # row.prop(qfc_scene, "iterations", text="Iterations")

        row = layout.row(align=True)
        row.operator(
            operator='qfc.select_fingers',
            text='Select Enabled Bones',
            icon='RESTRICT_SELECT_OFF')

        row = layout.row(align=True)
        row.operator(
            operator='qfc.collide_fingers',
            text='Collide',
            icon='BONE_DATA')

        row = layout.row(align=True)
        row.operator(
            operator='qfc.grab_it',
            text='Grab',
            icon='BONE_DATA')


class OBJECT_PT_QUICK_FINGER_COLLISION_SUB_PANEL(bpy.types.Panel):
    bl_label = 'Bone Settings'
    bl_parent_id = 'OBJECT_PT_QUICK_FINGER_COLLISION_PANEL'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_order = 1
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls,context):
        obj = context.view_layer.objects.active
        if not obj or obj.type != "ARMATURE" or obj.mode != "POSE" or context.selected_pose_bones is None:
            return False
        return True

    def draw(self, context):
        layout = self.layout

        pbone = bpy.context.active_pose_bone

        qfc = pbone.quick_finger_collision

        row = draw_label(layout, "Enable")
        row.prop(qfc, "enable", text="")

        row = draw_label(layout, "Collider")
        row.prop(qfc, "collider", text="")
        row = draw_label(layout, "Margin")
        row.prop(qfc, "margin", text="")

        row = draw_label(layout, "Axis")
        row.prop(qfc, "axis", text="")

        row = draw_label(layout, "Limits Enable")
        row.prop(qfc, "rot_limit_enable", text="")

        if qfc.rot_limit_enable is True:
            row = draw_label(layout, "Backwards Direction")
            row.prop(qfc, "backwards_direction", text="")
            row = draw_label(layout, "Rotation Limit Min")
            row.prop(qfc, "rot_min_limit", text="")
            row = draw_label(layout, "Rotation Limit Max")
            row.prop(qfc, "rot_max_limit", text="")

def draw_label(layout, text):
    row = layout.row(align=True)
    col01 = row.column()
    col01.ui_units_x = 6
    col02 = row.column()
    col01.label(text=text)
    return col02
