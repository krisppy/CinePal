"""Cinema 4D 2027 scene/MoGraph inspector and viewport screenshot capture.

All functions in this module MUST be called on Cinema 4D's main thread.
"""

import base64
import math
import os
import tempfile

# Well-known Cinema 4D MoGraph object type IDs (defensive fallbacks if constants vary)
OMGCLONER = 1018544
OMGMATRIX = 1018545
OMGFRACTURE = 1018791
OMGTEXT = 1019268
OMGTRACER = 1018655
OMGINSTANCE = 1018957
OMGVORONOI = 1036557

CLONER_MODE_NAMES = {
    0: "Object",
    1: "Linear",
    2: "Radial",
    3: "Grid Array",
    4: "Honeycomb Array",
}


def _safe_param(node, param_id, default=None):
    """Safely read a C4D BaseList2D parameter without raising on missing IDs."""
    if node is None or param_id is None:
        return default
    try:
        val = node[param_id]
        return default if val is None else val
    except Exception:
        return default


def _format_vec(vec):
    """Format a c4d.Vector or 3-tuple cleanly."""
    if vec is None:
        return "(0, 0, 0)"
    try:
        return f"({vec.x:.2f}, {vec.y:.2f}, {vec.z:.2f})"
    except AttributeError:
        try:
            return f"({vec[0]:.2f}, {vec[1]:.2f}, {vec[2]:.2f})"
        except Exception:
            return str(vec)


def _describe_mograph(obj, c4d_mod):
    """Extract key MoGraph Cloner / Effector / Field details for an object."""
    details = []
    try:
        obj_type = obj.GetType()
        type_name = obj.GetTypeName()
    except Exception:
        return ""

    # Cloner parameters
    if obj_type == getattr(c4d_mod, "Omgcloner", OMGCLONER) or "cloner" in type_name.lower():
        mode_id = getattr(c4d_mod, "ID_MG_MOTIONGENERATOR_MODE", 1000)
        mode_val = _safe_param(obj, mode_id)
        if mode_val is not None:
            details.append(f"mode={CLONER_MODE_NAMES.get(mode_val, mode_val)}")

        for label, const_name in (
            ("count", "MG_LINEAR_COUNT"),
            ("radial_count", "MG_RADIAL_COUNT"),
            ("grid_count", "MG_GRID_RESOLUTION"),
        ):
            pid = getattr(c4d_mod, const_name, None)
            val = _safe_param(obj, pid)
            if val is not None:
                if hasattr(val, "x"):
                    details.append(f"{label}={_format_vec(val)}")
                elif isinstance(val, int) and val > 0:
                    details.append(f"{label}={val}")

        # Linked Effectors
        eff_pid = getattr(c4d_mod, "ID_MG_MOTIONGENERATOR_EFFECTORLIST", 2009)
        inex = _safe_param(obj, eff_pid)
        if inex is not None and hasattr(inex, "GetObjectCount"):
            eff_names = []
            try:
                doc = obj.GetDocument()
                for idx in range(inex.GetObjectCount()):
                    eff = inex.ObjectFromIndex(doc, idx)
                    if eff is not None:
                        eff_names.append(eff.GetName())
            except Exception:
                pass
            if eff_names:
                details.append("effectors=[" + ", ".join(eff_names) + "]")

    # Effector strength + Fields
    if "effector" in type_name.lower() or "field" in type_name.lower():
        strength_pid = getattr(c4d_mod, "ID_MG_BASEEFFECTOR_STRENGTH", None)
        strength = _safe_param(obj, strength_pid)
        if isinstance(strength, (int, float)):
            details.append(f"strength={strength:.2f}")

        # Fields list (available on Effectors, Deformers, Vertex Maps, etc.)
        fields_pid = getattr(c4d_mod, "FIELDS", None)
        field_list = _safe_param(obj, fields_pid)
        if field_list is not None and hasattr(field_list, "GetLayersRoot"):
            try:
                root = field_list.GetLayersRoot()
                layer_names = []
                if root is not None:
                    layer = root.GetFirst()
                    while layer is not None and len(layer_names) < 8:
                        layer_names.append(layer.GetName())
                        layer = layer.GetNext()
                if layer_names:
                    details.append("fields=[" + ", ".join(layer_names) + "]")
            except Exception:
                pass

    return "; ".join(details)


def _describe_tags(obj):
    """Return a concise list of tag names/types attached to an object."""
    tags = []
    try:
        tag = obj.GetFirstTag()
        while tag is not None and len(tags) < 10:
            tname = tag.GetTypeName()
            name = tag.GetName()
            tags.append(name if name == tname else f"{tname}({name})")
            tag = tag.GetNext()
    except Exception:
        pass
    return tags


def collect_scene_context(doc, max_objects=120):
    """Serialize active Cinema 4D document metadata, hierarchy, selection, and MoGraph state."""
    if doc is None:
        return "No active Cinema 4D document."

    try:
        import c4d  # type: ignore
    except ImportError:
        c4d = None

    lines = []

    # C4D Version & Document Header
    c4d_ver = "Unknown"
    if c4d is not None and hasattr(c4d, "GetC4DVersion"):
        try:
            raw_ver = c4d.GetC4DVersion()
            c4d_ver = str(raw_ver)
        except Exception:
            pass

    doc_name = doc.GetDocumentName() if hasattr(doc, "GetDocumentName") else "Untitled"
    fps = doc.GetFps() if hasattr(doc, "GetFps") else 30
    cur_frame = doc.GetTime().GetFrame(fps) if hasattr(doc, "GetTime") else 0
    min_frame = doc.GetMinTime().GetFrame(fps) if hasattr(doc, "GetMinTime") else 0
    max_frame = doc.GetMaxTime().GetFrame(fps) if hasattr(doc, "GetMaxTime") else 90
    loop_min = doc.GetLoopMinTime().GetFrame(fps) if hasattr(doc, "GetLoopMinTime") else min_frame
    loop_max = doc.GetLoopMaxTime().GetFrame(fps) if hasattr(doc, "GetLoopMaxTime") else max_frame

    renderer_name = "Standard/Physical"
    try:
        rd = doc.GetActiveRenderData()
        if rd is not None and c4d is not None:
            eng = rd[getattr(c4d, "RDATA_RENDERENGINE", 5300)]
            known_renderers = {
                getattr(c4d, "RDATA_RENDERENGINE_STANDARD", 0): "Standard",
                getattr(c4d, "RDATA_RENDERENGINE_PHYSICAL", 1023342): "Physical",
                getattr(c4d, "RDATA_RENDERENGINE_PREVIEWHARDWARE", 300001061): "Viewport Renderer",
                1036219: "Redshift",
                1030480: "Chaos Corona",
                1029525: "Octane Render",
                1029988: "Arnold (C4DtoA)",
                1053272: "V-Ray",
                1019782: "V-Ray",
            }
            if eng in known_renderers:
                renderer_name = known_renderers[eng]
            else:
                plug = None
                plugins_mod = getattr(c4d, "plugins", None)
                if plugins_mod is not None and hasattr(plugins_mod, "FindPlugin"):
                    vp_type = getattr(c4d, "PLUGINTYPE_VIDEOPOST", None)
                    if vp_type is not None:
                        plug = plugins_mod.FindPlugin(eng, vp_type)
                    if plug is None:
                        plug = plugins_mod.FindPlugin(eng)
                plug_name = plug.GetName().strip() if (plug is not None and hasattr(plug, "GetName")) else ""
                renderer_name = plug_name or f"Engine ID {eng}"
    except Exception:
        pass

    lines.append(f"Cinema 4D Version: {c4d_ver}")
    lines.append(f"Document: {doc_name} | Renderer: {renderer_name}")
    lines.append(
        f"Timeline: {fps} FPS | Current Frame: {cur_frame} | "
        f"Range: {min_frame}-{max_frame} (Preview: {loop_min}-{loop_max})"
    )

    # Active Editor Camera info
    try:
        bd = doc.GetActiveBaseDraw() if hasattr(doc, "GetActiveBaseDraw") else None
        if bd is not None:
            cam = bd.GetSceneCamera(doc) or bd.GetEditorCamera()
            if cam is not None:
                mg = cam.GetMg()
                pos = mg.off
                rot = cam.GetRelRot()
                rot_deg = (math.degrees(rot.x), math.degrees(rot.y), math.degrees(rot.z))
                lines.append(
                    f"Active Viewport Camera ({cam.GetName()}): "
                    f"Pos={_format_vec(pos)}, HPB(deg)={_format_vec(rot_deg)}"
                )
    except Exception:
        pass

    # Selected objects summary
    selected_objs = []
    try:
        if c4d is not None and hasattr(doc, "GetActiveObjects"):
            flags = getattr(c4d, "GETACTIVEOBJECTFLAGS_CHILDREN", 1)
            selected_objs = doc.GetActiveObjects(flags) or []
    except Exception:
        selected_objs = []

    selected_ids = {id(o) for o in selected_objs}
    if selected_objs:
        sel_summary = ", ".join(f"{o.GetName()} ({o.GetTypeName()})" for o in selected_objs[:15])
        if len(selected_objs) > 15:
            sel_summary += f" (+{len(selected_objs) - 15} more)"
        lines.append(f"Selected ({len(selected_objs)}): {sel_summary}")
    else:
        lines.append("Selected: None")

    # Hierarchy walk (capped for large scenes)
    lines.append("\nObject Hierarchy:")
    count = [0]
    truncated = [False]

    def walk(obj, depth=0):
        while obj is not None:
            if count[0] >= max_objects:
                truncated[0] = True
                return
            count[0] += 1
            indent = "  " * depth
            sel_mark = " [*]" if id(obj) in selected_ids else ""
            try:
                name = obj.GetName()
                tname = obj.GetTypeName()
            except Exception:
                name, tname = "Object", "Unknown"

            parts = [f"{indent}- {name} ({tname}){sel_mark}"]

            tags = _describe_tags(obj)
            if tags:
                parts.append("tags=[" + ", ".join(tags) + "]")

            if c4d is not None:
                mg_info = _describe_mograph(obj, c4d)
                if mg_info:
                    parts.append(mg_info)

            lines.append(" | ".join(parts))

            child = obj.GetDown() if hasattr(obj, "GetDown") else None
            if child is not None:
                walk(child, depth + 1)
                if truncated[0]:
                    return
            obj = obj.GetNext() if hasattr(obj, "GetNext") else None

    first_obj = doc.GetFirstObject() if hasattr(doc, "GetFirstObject") else None
    if first_obj is None:
        lines.append("  (empty scene)")
    else:
        walk(first_obj, 0)
        if truncated[0]:
            lines.append(f"  ... (hierarchy capped at {max_objects} objects)")

    # Extra transform detail for the primary active object
    active_obj = doc.GetActiveObject() if hasattr(doc, "GetActiveObject") else None
    if active_obj is not None:
        try:
            mg = active_obj.GetMg()
            pos = mg.off if hasattr(mg, "off") else active_obj.GetRelPos()
            rot = active_obj.GetRelRot()
            scl = active_obj.GetRelScale()
            lines.append(
                f"\nActive Object Transform ({active_obj.GetName()}): "
                f"Pos={_format_vec(pos)}, RelRot(rad)={_format_vec(rot)}, RelScale={_format_vec(scl)}"
            )
        except Exception:
            pass

    return "\n".join(lines)


def capture_viewport_base64(doc, max_width=1024):
    """Capture the active C4D viewport to a base64 PNG data URL for Vision queries.

    Returns (data_url_or_None, status_or_error_message).
    Must be called on Cinema 4D's main thread.
    """
    if doc is None:
        return None, "No active document."

    try:
        import c4d  # type: ignore
    except ImportError:
        return None, "Cinema 4D module not available."

    tmp_path = None
    try:
        rd_obj = doc.GetActiveRenderData()
        if rd_obj is None:
            return None, "No active render settings."

        copy_flags = getattr(c4d, "COPYFLAGS_NONE", 0)
        base_bc = rd_obj.GetDataInstance().GetClone(copy_flags)
        width = int(base_bc[c4d.RDATA_XRES]) if base_bc[c4d.RDATA_XRES] else 1280
        height = int(base_bc[c4d.RDATA_YRES]) if base_bc[c4d.RDATA_YRES] else 720

        # Scale down cleanly for fast Vision API transfer
        if width > max_width and width > 0:
            scale = max_width / float(width)
            width = max_width
            height = max(1, int(round(height * scale)))

        bmp = c4d.bitmaps.BaseBitmap()
        if bmp.Init(width, height, 24) != c4d.IMAGERESULT_OK:
            return None, "Could not initialize viewport bitmap."

        hw_engine = getattr(c4d, "RDATA_RENDERENGINE_PREVIEWHARDWARE", 300001061)
        std_engine = getattr(c4d, "RDATA_RENDERENGINE_STANDARD", 0)
        ext_flag = getattr(c4d, "RENDERFLAGS_EXTERNAL", 0)
        none_flag = getattr(c4d, "RENDERFLAGS_NONE", 0)

        attempts = [
            ("Viewport Hardware", hw_engine, ext_flag),
            ("Standard Fallback", std_engine, ext_flag),
            ("Default Fallback", None, none_flag),
        ]

        res = None
        used_label = ""
        for label, engine_id, rflags in attempts:
            rd_bc = rd_obj.GetDataInstance().GetClone(copy_flags)
            rd_bc[c4d.RDATA_XRES] = width
            rd_bc[c4d.RDATA_YRES] = height
            if engine_id is not None:
                rd_bc[c4d.RDATA_RENDERENGINE] = engine_id
            res = c4d.documents.RenderDocument(doc, rd_bc, bmp, rflags)
            if res == c4d.RENDERRESULT_OK:
                used_label = label
                break
            print(f"[CinePal] Viewport capture attempt '{label}' returned code {res}")

        if res != c4d.RENDERRESULT_OK:
            msg = f"Viewport capture failed (code {res})."
            print(f"[CinePal] {msg}")
            return None, msg

        fd, tmp_path = tempfile.mkstemp(prefix="cinepal_vp_", suffix=".png")
        os.close(fd)

        save_res = bmp.Save(tmp_path, c4d.FILTER_PNG)
        if save_res != c4d.IMAGERESULT_OK:
            msg = f"Failed to encode viewport PNG (code {save_res})."
            print(f"[CinePal] {msg}")
            return None, msg

        with open(tmp_path, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode("ascii")
        msg = f"Captured viewport ({width}x{height}, {used_label})"
        print(f"[CinePal] {msg}")
        return f"data:image/png;base64,{b64}", msg
    except Exception as exc:
        msg = f"Viewport capture error: {exc}"
        print(f"[CinePal] {msg}")
        return None, msg
    finally:
        if tmp_path and os.path.isfile(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
