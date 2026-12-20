bl_info = {
    "name" : "Quick Finger Collision",
    "author" : "zemalate.2.b",
    "description" : "Easy fingers Collision for blender",
    "blender" : (4, 0, 0),
    "version" : (0, 6, 0),
    "location" : "N-Panel > Quick Finger Collision",
    "warning" : "",
    "doc_url": "",
    "tracker_url": "",
    "category" : "3D View"
}

import bpy
from .                  import prop
from .ui                import ui_main_panel
from .op                import op

########################################################################################################################################################
########################################################################################################################################################
########################################################################################################################################################
########################################################################################################################################################

classes = (
        prop.quick_finger_collision,
        prop.quick_finger_collision_scene,
        op.QFC_OT_finger_collision,
        op.QFC_OT_finger_grab_it,
        op.QFC_OT_finger_select,
        ui_main_panel.OBJECT_PT_QUICK_FINGER_COLLISION_PANEL,
        ui_main_panel.OBJECT_PT_QUICK_FINGER_COLLISION_SUB_PANEL,
        )


def register():
    from bpy.utils import register_class
    for c in classes:
        register_class(c)

    bpy.types.PoseBone.quick_finger_collision = bpy.props.PointerProperty(type=prop.quick_finger_collision)
    bpy.types.Scene.quick_finger_collision = bpy.props.PointerProperty(type=prop.quick_finger_collision_scene)


def unregister():
    from bpy.utils import unregister_class
    for c in classes:
        try:
            unregister_class(c)
        except RuntimeError:
            pass

    del bpy.types.PoseBone.quick_finger_collision
    del bpy.types.Scene.quick_finger_collision
