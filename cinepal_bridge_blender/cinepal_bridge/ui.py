"""N-Panel UI for CinePal Bridge (Blender 4.2 LTS - 5.3+)."""

import bpy  # type: ignore


class CINEPAL_PT_BridgePanel(bpy.types.Panel):
    bl_label = "CinePal Bridge (v0.1.0)"
    bl_idname = "CINEPAL_PT_BridgePanel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "CinePal"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        wm = context.window_manager

        # Status & Start/Stop pill
        box = layout.box()
        row = box.row(align=True)
        is_running = bool(wm.cinepal_listening)
        status_icon = "RADIOBUT_ON" if is_running else "RADIOBUT_OFF"
        status_label = f"Listening :{scene.cinepal_port}" if is_running else "Offline"
        row.label(text=status_label, icon=status_icon)
        row.operator(
            "cinepal.toggle_listener",
            text="Stop" if is_running else "Start",
            icon="PAUSE" if is_running else "PLAY",
            depress=is_running,
        )

        if wm.cinepal_status_msg:
            sub = box.row()
            sub.scale_y = 0.85
            sub.label(text=wm.cinepal_status_msg, icon="INFO")

        # Scale & Sync options
        col = layout.column(align=True)
        scale_split = col.split(factor=0.52, align=True)
        scale_split.prop(scene, "cinepal_auto_scale", text="Auto (cm -> m)", toggle=True)
        sub_scale = scale_split.row(align=True)
        sub_scale.enabled = not scene.cinepal_auto_scale
        sub_scale.prop(scene, "cinepal_custom_scale", text="Scale")

        col.separator(factor=0.5)
        col.prop(scene, "cinepal_sync_timeline", text="Sync Scene FPS & Frame Range")
        col.prop(scene, "cinepal_update_in_place", text="Update in Place (Keep Materials)")

        # Port configuration
        port_row = layout.row(align=True)
        port_row.enabled = not is_running
        port_row.prop(scene, "cinepal_port", text="TCP Port")

        # Last import controls
        if wm.cinepal_last_filepath:
            imp_box = layout.box()
            imp_box.label(text=f"Last: {wm.cinepal_last_scene} ({wm.cinepal_last_time})", icon="FILE_CACHE")
            btn_row = imp_box.row(align=True)
            btn_row.operator("cinepal.reload_last", text="Reload", icon="FILE_REFRESH")
            btn_row.operator("cinepal.reimport_last", text="Re-import (Keep Mats)", icon="IMPORT")
