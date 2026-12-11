import bpy
from ..utils                import utils

#################################################################################################################################################################
#################################################################################################################################################################
#################################################################################################################################################################

class QFC_OT_finger_collision(bpy.types.Operator):
    bl_idname = "qfc.collide_fingers"
    bl_label = "Collider Fingers"
    bl_description = "Moves finger bones outside the collider"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        if not obj or obj.type != "ARMATURE" or obj.mode != "POSE":
            return False
        return True

    def execute(self, context):
        utils.collide_all_fingers(grab_it=False)
        return {'FINISHED'}


class QFC_OT_finger_grab_it(bpy.types.Operator):
    bl_idname = "qfc.grab_it"
    bl_label = "Grab It"
    bl_description = "Moves finger bones toward the object surface"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        if not obj or obj.type != "ARMATURE" or obj.mode != "POSE":
            return False
        return True

    def execute(self, context):
        utils.collide_all_fingers(grab_it=True)
        return {'FINISHED'}

#################################################################################################################################################################
#################################################################################################################################################################
#################################################################################################################################################################

class QFC_OT_finger_select(bpy.types.Operator):
    bl_idname = "qfc.select_fingers"
    bl_label = "Select Fingers"
    bl_description = "Select enabled finger bones"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        if not obj or obj.type != "ARMATURE" or obj.mode != "POSE":
            return False
        return True

    def execute(self, context):
        utils.select_fingers()
        return {'FINISHED'}
