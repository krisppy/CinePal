"""Cinema 4D -> Blender Bridge sender (Alembic .abc / USD .usdc + localhost TCP).

Exports MoGraph/animated scenes natively from Cinema 4D 2027 and pings the
Blender CinePal Bridge receiver over 127.0.0.1:19895 with newline-delimited JSON.
"""

import json
import os
import re
import socket
import tempfile


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 19895

# Fallback C4D plugin IDs if constants are not exposed on the c4d module
_FORMAT_ABCEXPORT_FALLBACK = 1028082
_FORMAT_USDEXPORT_FALLBACK = 1055179


def _sanitize_name(name):
    """Turn a C4D document name into a safe filename stem."""
    stem = os.path.splitext(str(name or "cinepal_scene"))[0]
    cleaned = re.sub(r"[^A-Za-z0-9_\-]+", "_", stem).strip("_")
    return cleaned or "cinepal_scene"


def _resolve_frame_range(doc, range_mode):
    """Return (fps, start_frame, end_frame, is_animated) from the active C4D document."""
    fps = int(doc.GetFps()) if hasattr(doc, "GetFps") else 24
    cur = int(doc.GetTime().GetFrame(fps)) if hasattr(doc, "GetTime") else 0
    if range_mode == "current":
        return fps, cur, cur, False
    if range_mode == "timeline":
        start = int(doc.GetMinTime().GetFrame(fps)) if hasattr(doc, "GetMinTime") else 0
        end = int(doc.GetMaxTime().GetFrame(fps)) if hasattr(doc, "GetMaxTime") else 90
        return fps, start, end, (end > start)
    # Default: "preview"
    start = int(doc.GetLoopMinTime().GetFrame(fps)) if hasattr(doc, "GetLoopMinTime") else 0
    end = int(doc.GetLoopMaxTime().GetFrame(fps)) if hasattr(doc, "GetLoopMaxTime") else 90
    return fps, start, end, (end > start)


def _configure_alembic_exporter(c4d_mod, scope, start_frame, end_frame):
    """Configure C4D's native Alembic exporter BaseContainer defensively."""
    fmt_id = getattr(c4d_mod, "FORMAT_ABCEXPORT", _FORMAT_ABCEXPORT_FALLBACK)
    plug = c4d_mod.plugins.FindPlugin(fmt_id, c4d_mod.PLUGINTYPE_SCENESAVER)
    if plug is None:
        return fmt_id

    data = {}
    if not plug.Message(c4d_mod.MSG_RETRIEVEPRIVATEDATA, data):
        return fmt_id

    imexporter = data.get("imexporter")
    if imexporter is None:
        return fmt_id

    def _set_if_exists(const_name, value):
        pid = getattr(c4d_mod, const_name, None)
        if pid is not None:
            try:
                imexporter[pid] = value
            except Exception:
                pass

    _set_if_exists("ABCEXPORT_FRAME_START", start_frame)
    _set_if_exists("ABCEXPORT_FRAME_END", end_frame)
    _set_if_exists("ABCEXPORT_FRAME_STEP", 1)
    _set_if_exists("ABCEXPORT_SUBFRAMES", 1)
    _set_if_exists("ABCEXPORT_SELECTION_ONLY", scope == "selected")
    _set_if_exists("ABCEXPORT_CAMERAS", True)
    _set_if_exists("ABCEXPORT_SPLINES", True)
    _set_if_exists("ABCEXPORT_UVS", True)
    _set_if_exists("ABCEXPORT_NORMALS", True)
    _set_if_exists("ABCEXPORT_VERTEX_COLORS", True)
    _set_if_exists("ABCEXPORT_VERTEX_MAPS", True)
    _set_if_exists("ABCEXPORT_VISIBILITY", True)
    _set_if_exists("ABCEXPORT_POLYGONSELECTIONS", True)
    _set_if_exists("ABCEXPORT_HAIR", False)
    _set_if_exists("ABCEXPORT_GLOBAL_MATRIX", False)
    return fmt_id


def _configure_usd_exporter(c4d_mod, scope):
    """Configure C4D's native USD exporter BaseContainer defensively."""
    fmt_id = getattr(c4d_mod, "FORMAT_USDEXPORT", _FORMAT_USDEXPORT_FALLBACK)
    plug = c4d_mod.plugins.FindPlugin(fmt_id, c4d_mod.PLUGINTYPE_SCENESAVER)
    if plug is None:
        return fmt_id

    data = {}
    if not plug.Message(c4d_mod.MSG_RETRIEVEPRIVATEDATA, data):
        return fmt_id

    imexporter = data.get("imexporter")
    if imexporter is None:
        return fmt_id

    def _set_if_exists(const_name, value):
        pid = getattr(c4d_mod, const_name, None)
        if pid is not None:
            try:
                imexporter[pid] = value
            except Exception:
                pass

    _set_if_exists("USDEXPORTER_FILEFORMAT", 1)  # binary .usdc where supported
    _set_if_exists("USDEXPORTER_GEOMETRY", True)
    _set_if_exists("USDEXPORTER_NORMALS", True)
    _set_if_exists("USDEXPORTER_UV", True)
    _set_if_exists("USDEXPORTER_VERTEXCOLORS", True)
    _set_if_exists("USDEXPORTER_CAMERAS", True)
    _set_if_exists("USDEXPORTER_MATERIALS", True)
    _set_if_exists("USDEXPORTER_SELECTED_ONLY", scope == "selected")
    return fmt_id


def export_document_for_bridge(
    doc,
    export_dir=None,
    fmt="abc",
    scope="selected",
    range_mode="preview",
    scale_factor=0.01,
):
    """Export the active C4D document to Alembic or USD and return (ok, message, payload).

    Must be called on Cinema 4D's main thread.
    """
    if doc is None:
        return False, "No active Cinema 4D document.", None

    try:
        import c4d  # type: ignore
    except ImportError:
        return False, "Cinema 4D module not available.", None

    out_dir = (export_dir or "").strip() or os.path.join(tempfile.gettempdir(), "CinePalBridge")
    os.makedirs(out_dir, exist_ok=True)

    fmt_clean = "usdc" if str(fmt).lower() in ("usd", "usdc") else "abc"
    scene_name = _sanitize_name(doc.GetDocumentName() if hasattr(doc, "GetDocumentName") else "cinepal_scene")
    filepath = os.path.join(out_dir, f"{scene_name}.{fmt_clean}")

    fps, start_frame, end_frame, is_animated = _resolve_frame_range(doc, range_mode)

    if scope == "selected":
        active_objs = doc.GetActiveObjects(getattr(c4d, "GETACTIVEOBJECTFLAGS_CHILDREN", 1))
        if not active_objs:
            return False, "No objects selected. Select objects or switch Scope to Entire Scene.", None

    if fmt_clean == "abc":
        fmt_id = _configure_alembic_exporter(c4d, scope, start_frame, end_frame)
    else:
        fmt_id = _configure_usd_exporter(c4d, scope)

    save_flags = getattr(c4d, "SAVEDOCUMENTFLAGS_DONTADDTORECENTLIST", 1)
    saved = c4d.documents.SaveDocument(doc, filepath, save_flags, fmt_id)
    if not saved or not os.path.isfile(filepath):
        return False, f"Cinema 4D failed to export {fmt_clean.upper()} to {filepath}.", None

    payload = {
        "action": "import",
        "format": fmt_clean,
        "filepath": filepath.replace("\\", "/"),
        "scene_name": scene_name,
        "fps": fps,
        "frame_start": start_frame,
        "frame_end": end_frame,
        "scale_factor": float(scale_factor),
        "is_animated": bool(is_animated),
    }
    return True, f"Exported {os.path.basename(filepath)}", payload


def send_tcp_message(payload, host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=3.0):
    """Send a newline-delimited JSON message to Blender's CinePal Bridge listener.

    Returns (ok: bool, response_dict_or_none, status_message: str).
    """
    raw_line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        with socket.create_connection((host, int(port)), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(raw_line)
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break
        reply_raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not reply_raw:
            return True, {"status": "ok"}, "Sent to Blender"
        parsed = json.loads(reply_raw.splitlines()[0])
        if parsed.get("status") == "ok":
            return True, parsed, parsed.get("message") or "Sent to Blender"
        return False, parsed, parsed.get("message") or "Blender returned an error"
    except (ConnectionRefusedError, TimeoutError, OSError):
        return False, None, "Blender listener offline"
    except Exception as exc:
        return False, None, f"Bridge error: {exc}"


def ping_blender(host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=1.5):
    """Check whether Blender's CinePal Bridge TCP listener is online."""
    ok, data, msg = send_tcp_message({"action": "ping"}, host=host, port=port, timeout=timeout)
    if ok:
        ver = (data or {}).get("blender_version", "")
        return True, f"Blender online ({ver})" if ver else "Blender online"
    return False, msg


def export_and_send(
    doc,
    export_dir=None,
    fmt="abc",
    scope="selected",
    range_mode="preview",
    scale_factor=0.01,
    host=DEFAULT_HOST,
    port=DEFAULT_PORT,
):
    """Export active C4D scene/selection and notify Blender in one step.

    Returns (exported_ok, sent_ok, status_text, filepath_or_empty).
    """
    ok, msg, payload = export_document_for_bridge(
        doc=doc,
        export_dir=export_dir,
        fmt=fmt,
        scope=scope,
        range_mode=range_mode,
        scale_factor=scale_factor,
    )
    if not ok or payload is None:
        return False, False, msg, ""

    sent_ok, _resp, tcp_msg = send_tcp_message(payload, host=host, port=port)
    if sent_ok:
        return True, True, f"Sent to Blender ({os.path.basename(payload['filepath'])})", payload["filepath"]
    return True, False, f"Exported to disk — {tcp_msg} ({payload['filepath']})", payload["filepath"]
