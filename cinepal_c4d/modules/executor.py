"""Safe, undoable Python script executor for CinePal inside Cinema 4D 2027.

Must be called on Cinema 4D's main thread.
"""

import contextlib
import io
import re
import traceback

_PYTHON_FENCE_RE = re.compile(
    r"```(?:python|py)\s*\n(.*?)```",
    re.DOTALL | re.IGNORECASE,
)


def extract_last_python_block(markdown_text):
    """Return the last fenced ```python ... ``` code block from an AI response, or ''."""
    if not markdown_text:
        return ""
    matches = _PYTHON_FENCE_RE.findall(markdown_text)
    if not matches:
        return ""
    return matches[-1].strip()


def execute_c4d_script(code, doc=None):
    """Execute a Python snippet in Cinema 4D with Undo wrapping and stdout/traceback capture.

    Returns:
        (ok: bool, output_text: str, traceback_text: str)
    """
    if not code or not code.strip():
        return False, "", "No Python code to execute."

    try:
        import c4d  # type: ignore
    except ImportError:
        c4d = None

    if doc is None and c4d is not None:
        doc = c4d.documents.GetActiveDocument()

    exec_globals = {
        "__name__": "__main__",
        "__builtins__": __builtins__,
        "doc": doc,
        "op": doc.GetActiveObject() if (doc is not None and hasattr(doc, "GetActiveObject")) else None,
    }
    if c4d is not None:
        exec_globals["c4d"] = c4d
        try:
            from c4d.modules import mograph  # type: ignore

            exec_globals["mograph"] = mograph
        except Exception:
            pass

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()

    undo_started = False
    if doc is not None and hasattr(doc, "StartUndo"):
        try:
            doc.StartUndo()
            undo_started = True
        except Exception:
            undo_started = False

    ok = True
    tb_text = ""
    try:
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            compiled = compile(code, "<cinepal_ai_script>", "exec")
            exec(compiled, exec_globals, exec_globals)
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException:
        # Cinema 4D's C++ SDK raises raw BaseException for missing plugin IDs, etc.
        ok = False
        tb_text = traceback.format_exc()
    finally:
        if undo_started:
            try:
                doc.EndUndo()
            except Exception:
                pass
        if c4d is not None and hasattr(c4d, "EventAdd"):
            try:
                c4d.EventAdd()
            except Exception:
                pass

    out_parts = []
    if stdout_buf.getvalue().strip():
        out_parts.append(stdout_buf.getvalue().strip())
    if stderr_buf.getvalue().strip():
        out_parts.append("[stderr]\n" + stderr_buf.getvalue().strip())

    return ok, "\n".join(out_parts), tb_text
