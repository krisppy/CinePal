"""Alembic (.abc) / USD (.usdc) importer with in-place CacheFile reload and material preservation.

All functions in this module MUST run on Blender's main thread.
"""

import os
import re
import time

COLLECTION_NAME = "CinePal_Import"
_NUMERIC_SUFFIX_RE = re.compile(r"\.\d{3}$")


def _norm_path(path):
    """Normalize a filesystem path for reliable cross-platform comparison."""
    return os.path.normcase(os.path.normpath(os.path.abspath(str(path))))


def _base_obj_name(name):
    """Strip Blender's .001/.002 duplicate suffix for material snapshot matching."""
    return _NUMERIC_SUFFIX_RE.sub("", str(name or ""))


def get_or_create_collection(name=COLLECTION_NAME):
    """Return the target Blender collection, linking it to the active scene if needed."""
    import bpy  # type: ignore

    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    else:
        # Ensure it is linked in the active scene hierarchy
        scene_root = bpy.context.scene.collection
        if col.name not in scene_root.children:
            try:
                scene_root.children.link(col)
            except RuntimeError:
                pass
    return col


def snapshot_collection_materials(col):
    """Capture existing material assignments for all objects in a collection.

    Returns a dict mapping base object name -> list of bpy.types.Material (or None).
    """
    snapshot = {}
    if col is None:
        return snapshot
    for obj in col.all_objects:
        if not hasattr(obj, "material_slots"):
            continue
        mats = [slot.material for slot in obj.material_slots]
        if any(m is not None for m in mats):
            snapshot[obj.name] = mats
            base = _base_obj_name(obj.name)
            snapshot.setdefault(base, mats)
    return snapshot


def restore_collection_materials(objects, snapshot):
    """Re-apply saved Blender materials onto freshly imported objects by name/slot."""
    if not snapshot:
        return 0
    restored = 0
    for obj in objects:
        if not hasattr(obj, "data") or obj.data is None or not hasattr(obj.data, "materials"):
            continue
        mats = snapshot.get(obj.name) or snapshot.get(_base_obj_name(obj.name))
        if not mats:
            continue
        obj.data.materials.clear()
        for mat in mats:
            obj.data.materials.append(mat)
        restored += 1
    return restored


def _find_matching_cachefile(filepath, col):
    """Find an existing Blender CacheFile data-block referencing filepath inside col."""
    import bpy  # type: ignore

    target = _norm_path(filepath)
    col_objs = set(col.all_objects) if col is not None else set()
    if not col_objs:
        return None

    for cf in bpy.data.cache_files:
        cf_path = bpy.path.abspath(cf.filepath) if cf.filepath else ""
        if not cf_path:
            continue
        if _norm_path(cf_path) == target:
            # Verify at least one object in our collection actually uses this CacheFile
            for obj in col_objs:
                for mod in getattr(obj, "modifiers", ()):
                    if getattr(mod, "cache_file", None) == cf:
                        return cf
                for con in getattr(obj, "constraints", ()):
                    if getattr(con, "cache_file", None) == cf:
                        return cf
    return None


def _clear_collection_objects(col):
    """Remove all objects inside a collection cleanly without touching saved materials."""
    import bpy  # type: ignore

    if col is None:
        return
    objs = list(col.all_objects)
    for obj in objs:
        try:
            bpy.data.objects.remove(obj, do_unlink=True)
        except Exception:
            pass


def _move_objects_to_collection(objects, target_col):
    """Ensure every object in `objects` lives exclusively inside `target_col`."""
    for obj in objects:
        for existing_col in list(obj.users_collection):
            if existing_col != target_col:
                try:
                    existing_col.objects.unlink(obj)
                except RuntimeError:
                    pass
        if obj.name not in target_col.objects:
            try:
                target_col.objects.link(obj)
            except RuntimeError:
                pass


def handle_import(payload, scene=None, force_reimport=False):
    """Import or reload a C4D Alembic/USD export into Blender.

    Returns (ok: bool, summary_message: str, object_count: int).
    """
    import bpy  # type: ignore

    scene = scene or bpy.context.scene
    filepath = str(payload.get("filepath") or "").strip()
    if not filepath or not os.path.isfile(filepath):
        return False, f"File not found: {filepath}", 0

    fmt = str(payload.get("format") or "").lower()
    if not fmt:
        fmt = "usdc" if filepath.lower().endswith((".usd", ".usdc", ".usda", ".usdz")) else "abc"

    # Sync FPS & Frame Range if enabled
    if getattr(scene, "cinepal_sync_timeline", True):
        fps = payload.get("fps")
        if isinstance(fps, (int, float)) and fps > 0:
            scene.render.fps = int(round(fps))
        f_start = payload.get("frame_start")
        f_end = payload.get("frame_end")
        if isinstance(f_start, int) and isinstance(f_end, int) and f_end >= f_start:
            scene.frame_start = f_start
            scene.frame_end = f_end

    # Resolve scale factor
    if getattr(scene, "cinepal_auto_scale", True):
        scale = float(payload.get("scale_factor") or 0.01)
    else:
        scale = float(getattr(scene, "cinepal_custom_scale", 0.01))

    update_in_place = bool(getattr(scene, "cinepal_update_in_place", True)) and not force_reimport
    col = get_or_create_collection(COLLECTION_NAME)

    # Fast path: In-place Alembic CacheFile reload (zero disruption to shaders/modifiers)
    if fmt == "abc" and update_in_place:
        existing_cf = _find_matching_cachefile(filepath, col)
        if existing_cf is not None:
            existing_cf.filepath = filepath
            try:
                existing_cf.reload()
            except AttributeError:
                # Fallback for Blender builds where reload is triggered via update_tag
                existing_cf.update_tag()
            bpy.context.view_layer.update()
            obj_count = len(col.all_objects)
            return True, f"Reloaded Alembic in place ({obj_count} objs, materials kept)", obj_count

    # Full import / material-preserving replace path
    mat_snapshot = snapshot_collection_materials(col) if getattr(scene, "cinepal_update_in_place", True) else {}
    if col.all_objects:
        _clear_collection_objects(col)

    before_objs = set(bpy.data.objects)

    try:
        if fmt == "abc":
            bpy.ops.wm.alembic_import(
                filepath=filepath,
                scale=scale,
                as_background_job=False,
            )
        else:
            bpy.ops.wm.usd_import(
                filepath=filepath,
                scale=scale,
            )
    except Exception as exc:
        return False, f"Import failed ({fmt.upper()}): {exc}", 0

    new_objs = [o for o in bpy.data.objects if o not in before_objs]
    _move_objects_to_collection(new_objs, col)

    restored_count = restore_collection_materials(new_objs, mat_snapshot)
    bpy.context.view_layer.update()

    msg = f"Imported {len(new_objs)} objs ({fmt.upper()}, scale {scale:g})"
    if restored_count > 0:
        msg += f" — restored materials on {restored_count}"
    return True, msg, len(new_objs)


def format_timestamp():
    """Return a compact local HH:MM:SS timestamp for the N-panel status box."""
    return time.strftime("%H:%M:%S")
