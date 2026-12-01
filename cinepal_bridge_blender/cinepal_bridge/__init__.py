"""CinePal Bridge — Cinema 4D 2027 MoGraph-to-Blender Receiver Extension (Blender 4.2-5.3+)."""

import json
import queue

import bpy  # type: ignore

from . import importer
from .server import CinePalTCPServer, DEFAULT_HOST, DEFAULT_PORT
from .ui import CINEPAL_PT_BridgePanel

_SERVER = None
_TIMER_ACTIVE = False
_LAST_PAYLOAD = None


def _blender_version_str():
    return ".".join(str(x) for x in bpy.app.version)


def _poll_queue_timer():
    """Main-thread bpy.app.timers callback draining incoming C4D bridge jobs."""
    global _TIMER_ACTIVE, _LAST_PAYLOAD

    if _SERVER is None or not _SERVER.is_running:
        _TIMER_ACTIVE = False
        return None

    wm = bpy.context.window_manager
    scene = bpy.context.scene
    processed = False

    while True:
        try:
            payload = _SERVER.incoming_queue.get_nowait()
        except queue.Empty:
            break

        _LAST_PAYLOAD = payload
        ok, msg, _count = importer.handle_import(payload, scene=scene, force_reimport=False)
        wm.cinepal_status_msg = msg
        wm.cinepal_last_filepath = str(payload.get("filepath") or "")
        wm.cinepal_last_scene = str(payload.get("scene_name") or "scene")
        wm.cinepal_last_time = importer.format_timestamp()
        wm.cinepal_last_payload_json = json.dumps(payload)
        processed = True
        print(f"[CinePal Bridge] {'OK' if ok else 'ERR'}: {msg}")

    if processed:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()

    return 0.15


def _start_listener(context):
    global _SERVER, _TIMER_ACTIVE

    wm = context.window_manager
    scene = context.scene
    port = int(scene.cinepal_port)

    if _SERVER is not None and _SERVER.is_running:
        wm.cinepal_listening = True
        return True, f"Listening on {DEFAULT_HOST}:{port}"

    _SERVER = CinePalTCPServer(
        host=DEFAULT_HOST,
        port=port,
        blender_version=_blender_version_str(),
    )
    ok, msg = _SERVER.start()
    wm.cinepal_listening = ok
    wm.cinepal_status_msg = msg

    if ok and not _TIMER_ACTIVE:
        _TIMER_ACTIVE = True
        bpy.app.timers.register(_poll_queue_timer, first_interval=0.15, persistent=True)

    return ok, msg


def _stop_listener(context=None):
    global _SERVER, _TIMER_ACTIVE

    if _SERVER is not None:
        _SERVER.stop()
        _SERVER = None
    _TIMER_ACTIVE = False

    if context is not None and hasattr(context, "window_manager") and context.window_manager is not None:
        context.window_manager.cinepal_listening = False
        context.window_manager.cinepal_status_msg = "Listener stopped"


class CINEPAL_OT_ToggleListener(bpy.types.Operator):
    bl_idname = "cinepal.toggle_listener"
    bl_label = "Start / Stop CinePal Bridge Listener"
    bl_description = "Start or stop listening on localhost TCP for Cinema 4D CinePal exports"

    def execute(self, context):
        if _SERVER is not None and _SERVER.is_running:
            _stop_listener(context)
            self.report({"INFO"}, "CinePal Bridge listener stopped")
        else:
            ok, msg = _start_listener(context)
            self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"}


class CINEPAL_OT_ReloadLast(bpy.types.Operator):
    bl_idname = "cinepal.reload_last"
    bl_label = "Reload Last CinePal Import"
    bl_description = "Reload the last Cinema 4D Alembic/USD export in place (keeping materials)"

    def execute(self, context):
        payload = _get_last_payload(context)
        if not payload:
            self.report({"WARNING"}, "No previous CinePal import found")
            return {"CANCELLED"}
        ok, msg, _count = importer.handle_import(payload, scene=context.scene, force_reimport=False)
        context.window_manager.cinepal_status_msg = msg
        context.window_manager.cinepal_last_time = importer.format_timestamp()
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"}


class CINEPAL_OT_ReimportLast(bpy.types.Operator):
    bl_idname = "cinepal.reimport_last"
    bl_label = "Force Re-import (Keep Materials)"
    bl_description = "Replace the CinePal_Import collection and automatically restore Blender materials (use when Cloner count/topology changes)"

    def execute(self, context):
        payload = _get_last_payload(context)
        if not payload:
            self.report({"WARNING"}, "No previous CinePal import found")
            return {"CANCELLED"}
        ok, msg, _count = importer.handle_import(payload, scene=context.scene, force_reimport=True)
        context.window_manager.cinepal_status_msg = msg
        context.window_manager.cinepal_last_time = importer.format_timestamp()
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"}


def _get_last_payload(context):
    if _LAST_PAYLOAD:
        return _LAST_PAYLOAD
    raw = getattr(context.window_manager, "cinepal_last_payload_json", "")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    fp = getattr(context.window_manager, "cinepal_last_filepath", "")
    if fp:
        return {"action": "import", "filepath": fp, "scene_name": context.window_manager.cinepal_last_scene}
    return None


CLASSES = (
    CINEPAL_OT_ToggleListener,
    CINEPAL_OT_ReloadLast,
    CINEPAL_OT_ReimportLast,
    CINEPAL_PT_BridgePanel,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.Scene.cinepal_port = bpy.props.IntProperty(
        name="TCP Port",
        default=DEFAULT_PORT,
        min=1024,
        max=65535,
        description="Localhost TCP port for Cinema 4D CinePal Bridge",
    )
    bpy.types.Scene.cinepal_auto_scale = bpy.props.BoolProperty(
        name="Auto Scale (cm -> m)",
        default=True,
        description="Use the scale factor sent by Cinema 4D (0.01 for cm -> m)",
    )
    bpy.types.Scene.cinepal_custom_scale = bpy.props.FloatProperty(
        name="Scale",
        default=0.01,
        min=0.0001,
        max=100.0,
        precision=4,
        description="Custom import scale when Auto Scale is disabled",
    )
    bpy.types.Scene.cinepal_sync_timeline = bpy.props.BoolProperty(
        name="Sync Scene FPS & Frame Range",
        default=True,
        description="Match Blender scene FPS and start/end frames to the Cinema 4D export",
    )
    bpy.types.Scene.cinepal_update_in_place = bpy.props.BoolProperty(
        name="Update in Place (Keep Materials)",
        default=True,
        description="Reload existing Alembic CacheFiles in place and preserve Blender materials on re-import",
    )

    bpy.types.WindowManager.cinepal_listening = bpy.props.BoolProperty(default=False)
    bpy.types.WindowManager.cinepal_status_msg = bpy.props.StringProperty(default="")
    bpy.types.WindowManager.cinepal_last_filepath = bpy.props.StringProperty(default="")
    bpy.types.WindowManager.cinepal_last_scene = bpy.props.StringProperty(default="")
    bpy.types.WindowManager.cinepal_last_time = bpy.props.StringProperty(default="")
    bpy.types.WindowManager.cinepal_last_payload_json = bpy.props.StringProperty(default="")


def unregister():
    _stop_listener()
    for prop in (
        "cinepal_listening",
        "cinepal_status_msg",
        "cinepal_last_filepath",
        "cinepal_last_scene",
        "cinepal_last_time",
        "cinepal_last_payload_json",
    ):
        if hasattr(bpy.types.WindowManager, prop):
            delattr(bpy.types.WindowManager, prop)

    for prop in (
        "cinepal_port",
        "cinepal_auto_scale",
        "cinepal_custom_scale",
        "cinepal_sync_timeline",
        "cinepal_update_in_place",
    ):
        if hasattr(bpy.types.Scene, prop):
            delattr(bpy.types.Scene, prop)

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
