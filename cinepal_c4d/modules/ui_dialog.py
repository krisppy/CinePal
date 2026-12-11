"""Dockable GeDialog UI, Settings, and MoGraph Idea Roller for CinePal (Cinema 4D 2027).

Thread-safety model:
- Network/CLI streaming, OpenRouter credit checks, Antigravity quota checks,
  and MoGraph Idea Roller requests run on background daemon threading.Thread workers.
- Background threads NEVER touch c4d scene/UI APIs directly; they push events
  into a thread-safe queue.Queue and call c4d.SpecialEventAdd(PLUGIN_ID) (or
  poll via Timer() in modal sub-dialogs).
- CinePalDialog.CoreMessage() drains the queue on Cinema 4D's main thread.
"""

from datetime import datetime
import os
import queue
import re
import threading
import time

import c4d  # type: ignore

from . import PLUGIN_ID, __version__
from . import api_client
from . import chat_history
from . import config
from . import context_c4d
from . import executor
from . import materials_c4d
from . import prompts

# ---------------------------------------------------------------------------
# Gadget IDs — Main Dockable Dialog
# ---------------------------------------------------------------------------
ID_GRP_ROOT = 1000
ID_GRP_HEADER = 1001
ID_LBL_STATUS_HEADER = 1002
ID_BTN_SETTINGS = 1003
ID_BTN_NEW_CHAT = 1008
ID_BTN_HISTORY = 1009

ID_GRP_METER = 1004
ID_UA_CHAT_GEM = 1005
ID_UA_CHAT_3P = 1006
ID_BTN_REFRESH_METER = 1007

ID_SCROLL_CHAT = 1010
ID_UA_CHAT_VIEW = 1011

ID_GRP_SCRIPT_BAR = 1020
ID_BTN_RUN_SCRIPT = 1021
ID_BTN_FIX_SCRIPT = 1022
ID_BTN_COPY_LAST = 1023
ID_BTN_STOP = 1024

ID_GRP_CONTEXT = 1030
ID_CHK_SCENE_CTX = 1031
ID_CHK_VIEWPORT = 1032
ID_BTN_ROLL_IDEAS = 1033
ID_BTN_AI_MATERIAL = 1034

ID_TXT_PROMPT = 1040
ID_GRP_PROMPT_BTNS = 1041
ID_BTN_SEND = 1042
ID_BTN_CLEAR = 1043
ID_CMB_ROUTE_MODE = 1120

ID_LBL_AI_STATUS = 1045

# Route mode dropdown IDs
ROUTE_AUTO = 0
ROUTE_CHAT = 1
ROUTE_SCRIPT = 2
_ROUTE_KEYS = ("auto", "chat", "script")

STYLE_KEYS = ("concise", "balanced", "detailed")
FONT_SIZE_CHOICES = [
    (0, "Default (C4D UI)"),
    (14, "Medium (14 pt)"),
    (15, "Large (15 pt)"),
    (17, "Extra Large (17 pt)"),
]
STYLE_LABELS = {
    "concise": "Concise",
    "balanced": "Balanced",
    "detailed": "Detailed",
}

# ---------------------------------------------------------------------------
# Gadget IDs — Settings Modal Dialog
# ---------------------------------------------------------------------------
ID_SET_PROVIDER = 2001
ID_SET_BASE_URL = 2002
ID_SET_API_KEY = 2003
ID_SET_MODEL = 2004
ID_SET_TEST_BTN = 2005
ID_SET_TEST_STATUS = 2006
ID_SET_MODEL_PICKER = 2007
ID_SET_CREDITS_GRP = 2008
ID_SET_CREDITS_LBL = 2009
ID_SET_CREDITS_BTN = 2011
ID_SET_RESPONSE_STYLE = 2012
ID_SET_FONT_SIZE = 2013
ID_SET_CUSTOM_INSTRUCTIONS = 2014
ID_SET_AGY_GEM_BAR = 2015
ID_SET_AGY_3P_BAR = 2016
ID_SET_PERSONA_TAG = 2017

ID_SET_MODEL_CHAT_GRP = 2030
ID_SET_MODEL_VISION_GRP = 2031
ID_SET_VISION_MODEL = 2032
ID_SET_VISION_PICKER = 2033
ID_SET_MODEL_CODE_GRP = 2034
ID_SET_CODE_MODEL = 2035
ID_SET_CODE_PICKER = 2036
ID_SET_MODEL_IMAGE_GRP = 2037
ID_SET_IMAGE_MODEL = 2038
ID_SET_IMAGE_PICKER = 2039
ID_SET_IMAGE_PROVIDER = 2040
ID_SET_IMAGE_API_KEY = 2041
ID_SET_IMAGE_FETCH_BTN = 2042
ID_SET_MODEL_FILTER = 2043
ID_SET_MODEL_FILTER_CLR = 2044

ID_SET_SAVE = 2050
ID_SET_CANCEL = 2051

# ---------------------------------------------------------------------------
# Gadget IDs — MoGraph Idea Roller Modal Dialog
# ---------------------------------------------------------------------------
ID_IDEA_ROOT = 4000
ID_IDEA_SEED = 4001
ID_IDEA_CAT = 4002
ID_IDEA_ROLL_BTN = 4003
ID_IDEA_STATUS = 4004
ID_IDEA_CLOSE = 4005
ID_IDEA_CHK_SELECTED = 4006

ID_IDEA_CARD_BASE = 4100   # + i*10
ID_IDEA_TITLE_BASE = 4101  # + i*10
ID_IDEA_USE_BASE = 4102    # + i*10
ID_IDEA_DESC_BASE = 4103   # + i*10

# ---------------------------------------------------------------------------
# Gadget IDs — AI Image / Material Generator Modal Dialog
# ---------------------------------------------------------------------------
ID_MAT_ROOT = 5000
ID_MAT_HEADER = 5001
ID_MAT_PROMPT = 5002
ID_MAT_NAME = 5003
ID_MAT_ASPECT = 5004
ID_MAT_FINISH = 5005
ID_MAT_PROJECTION = 5006
ID_MAT_TILES = 5007
ID_MAT_CHK_SEAMLESS = 5008
ID_MAT_CHK_BUMP = 5009
ID_MAT_CHK_ASSIGN = 5010
ID_MAT_CHK_AUTOCREATE = 5011
ID_MAT_PREVIEW = 5012
ID_MAT_STATUS = 5013
ID_MAT_PATH = 5014
ID_MAT_BTN_GEN = 5015
ID_MAT_BTN_STOP = 5016
ID_MAT_BTN_APPLY = 5017
ID_MAT_BTN_CLOSE = 5018

# ---------------------------------------------------------------------------
# Gadget IDs — Chat History Modal Dialog
# ---------------------------------------------------------------------------
ID_HIST_ROOT = 6000
ID_HIST_SEARCH = 6001
ID_HIST_BTN_CLEAR_SEARCH = 6002
ID_HIST_SCROLL = 6003
ID_HIST_LIST_UA = 6004
ID_HIST_STATUS = 6005
ID_HIST_BTN_NEW = 6006
ID_HIST_BTN_OPEN = 6007
ID_HIST_BTN_RENAME = 6008
ID_HIST_BTN_DELETE = 6009
ID_HIST_BTN_CLOSE = 6010


# ---------------------------------------------------------------------------
# Plain-Text Display Cleaner & OS Hotkey Helper
# ---------------------------------------------------------------------------
_CODE_SPLIT_RE = re.compile(r"(```[\s\S]*?```)", re.MULTILINE)
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
_HANDOFF_TOKEN = "<HANDOFF:SCRIPT>"
_HANDOFF_SYSTEM_ADDON = (
    "\n\nROUTING RULE: You are the fast Chat model. A dedicated Script model is configured for writing Cinema 4D Python code.\n"
    "If the user genuinely wants you to write, generate, or fix a runnable Cinema 4D Python script "
    '(and did NOT say "no code", "no python", "no script", or ask for an explanation/learning steps only), '
    "reply ONLY with the exact token <HANDOFF:SCRIPT> and nothing else.\n"
    "Otherwise, answer the user directly with NO handoff token."
)


def is_script_handoff(text):
    """Return True when the Chat model emitted the <HANDOFF:SCRIPT> routing token."""
    if not text:
        return False
    cleaned = str(text).strip().strip("`").strip()
    return cleaned.upper().startswith(_HANDOFF_TOKEN)


def format_chat_plain_text(text):
    """Strip Markdown clutter (**, ###, ---, pipe tables, inline `) outside code blocks."""
    if not text:
        return ""
    segments = _CODE_SPLIT_RE.split(text)
    cleaned_segments = []
    for idx, seg in enumerate(segments):
        if idx % 2 == 1:
            cleaned_segments.append(seg)
            continue

        out_lines = []
        for raw_line in seg.splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()

            if re.match(r"^[-*_]{3,}$", stripped):
                continue
            if _TABLE_SEP_RE.match(stripped):
                continue

            if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                cells = [c for c in cells if c]
                if cells:
                    line = " • " + " -> ".join(cells) if len(cells) <= 2 else " • " + " | ".join(cells)

            hm = re.match(r"^\s{0,3}#{1,6}\s+(.*)$", line)
            if hm:
                title = hm.group(1).strip()
                line = f"\n[ {title} ]"

            line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
            line = re.sub(r"__(.+?)__", r"\1", line)
            line = re.sub(r"`([^`\n]+)`", r"\1", line)
            out_lines.append(line)

        cleaned_segments.append("\n".join(out_lines))

    joined = "".join(cleaned_segments)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _split_display_blocks(text):
    """Split formatted chat text into alternating 'text' and 'code' blocks (handles open streaming fences)."""
    if not text:
        return [{"kind": "text", "text": ""}]
    blocks = []
    in_code = False
    code_lang = ""
    buf = []

    def _flush():
        if not buf:
            return
        if in_code:
            blocks.append({
                "kind": "code",
                "lang": (code_lang or "CODE").upper(),
                "text": "\n".join(buf),
            })
        else:
            joined = "\n".join(buf).strip("\n")
            if joined:
                blocks.append({"kind": "text", "text": joined})

    for line in text.splitlines():
        m = re.match(r"^\s*```([A-Za-z0-9_+-]*)\s*$", line)
        if m:
            _flush()
            buf = []
            if not in_code:
                in_code = True
                code_lang = (m.group(1) or "CODE").strip()
            else:
                in_code = False
                code_lang = ""
            continue
        buf.append(line)

    _flush()
    return blocks or [{"kind": "text", "text": ""}]


def wrap_text_lines(text, max_px, measure_fn):
    """Word-wrap `text` into display lines fitting within `max_px` using `measure_fn(str)`."""
    if not text:
        return [""]
    max_px = max(80, int(max_px))
    out = []
    for para in text.splitlines():
        if not para:
            out.append("")
            continue
        if measure_fn(para) <= max_px:
            out.append(para)
            continue

        lead_match = re.match(r"^(\s+)", para)
        indent = lead_match.group(1) if lead_match else ""
        words = para.split(" ")
        cur = ""
        for w in words:
            candidate = w if not cur else (cur + " " + w)
            if measure_fn(candidate) <= max_px:
                cur = candidate
            else:
                if cur:
                    out.append(cur)
                    cur = indent + w if indent and not w.startswith(indent) else w
                else:
                    cur = w
                while measure_fn(cur) > max_px and len(cur) > 12:
                    cut = max(8, int(len(cur) * (max_px / max(1, measure_fn(cur)))) - 1)
                    out.append(cur[:cut])
                    cur = indent + cur[cut:]
        if cur:
            out.append(cur)
    return out or [""]


def _is_windows_ctrl_key_down(vk_code):
    """Check OS-level Ctrl+<vk> state on Windows when Cinema 4D is the foreground window."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        ctrl_down = bool(user32.GetAsyncKeyState(0x11) & 0x8000)  # VK_CONTROL
        key_down = bool(user32.GetAsyncKeyState(vk_code) & 0x8000)
        if not (ctrl_down and key_down):
            return False

        hwnd = user32.GetForegroundWindow()
        if hwnd:
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value and pid.value != os.getpid():
                return False
        return True
    except Exception:
        return False


def _is_windows_ctrl_enter_down():
    """Check OS-level Ctrl+Enter state on Windows (bypasses MultiLineEditText swallowing)."""
    return _is_windows_ctrl_key_down(0x0D)  # VK_RETURN


def _is_windows_ctrl_c_down():
    """Check OS-level Ctrl+C state on Windows for ChatViewArea selection copy."""
    return _is_windows_ctrl_key_down(0x43)  # 'C'


def _mask_api_key(key):
    """Mask an API key for display in GeDialog without relying on EDITTEXT_PASSWORD."""
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 12:
        return "*" * len(k)
    return ("*" * 20) + "..." + ("*" * 20)


def _is_masked_placeholder(val):
    s = (val or "").strip()
    return bool(s) and set(s) <= {"*", "."}


def _apply_chat_font(user_area, size_mode):
    """Apply Cinema 4D's native Default or Large font preset to a GeUserArea."""
    try:
        use_large = int(size_mode or 0) > 0
        font_id = getattr(c4d, "FONT_BIG", c4d.FONT_DEFAULT) if use_large else c4d.FONT_DEFAULT
        user_area.DrawSetFont(font_id)
    except Exception:
        pass


def _fmt_bucket_label(prefix, frac, reset_str):
    if frac is None or frac < 0.0:
        return f"{prefix} —"
    pct = int(round(max(0.0, min(1.0, float(frac))) * 100.0))
    if reset_str:
        return f"{prefix} {pct}% ({reset_str})"
    return f"{prefix} {pct}%"


class QuotaBarArea(c4d.gui.GeUserArea):
    """Custom dual progress bar (5h + Weekly) mirroring BlendPal's Antigravity meter."""

    def __init__(self, left_prefix="5h", right_prefix="Wk", min_w=240):
        super().__init__()
        self.left_prefix = left_prefix
        self.right_prefix = right_prefix
        self._min_w = min_w
        self.left_frac = -1.0
        self.left_label = f"{left_prefix} —"
        self.right_frac = -1.0
        self.right_label = f"{right_prefix} —"

    def set_values(self, f5, r5, fw, rw, left_prefix=None, right_prefix=None):
        lp = left_prefix or self.left_prefix
        rp = right_prefix or self.right_prefix
        self.left_frac = float(f5) if isinstance(f5, (int, float)) else -1.0
        self.left_label = _fmt_bucket_label(lp, self.left_frac, r5)
        self.right_frac = float(fw) if isinstance(fw, (int, float)) else -1.0
        self.right_label = _fmt_bucket_label(rp, self.right_frac, rw)
        self.Redraw()

    def set_single_banner(self, text, frac=1.0):
        self.left_frac = frac
        self.left_label = str(text or "—")
        self.right_frac = -1.0
        self.right_label = ""
        self.Redraw()

    def clear_values(self, placeholder="—"):
        self.left_frac = -1.0
        self.left_label = placeholder
        self.right_frac = -1.0
        self.right_label = placeholder
        self.Redraw()

    def GetMinSize(self):
        return self._min_w, 20

    @staticmethod
    def _fill_color(frac):
        if frac < 0.12:
            return c4d.Vector(0.72, 0.22, 0.22)
        if frac < 0.25:
            return c4d.Vector(0.74, 0.48, 0.14)
        return c4d.Vector(0.11, 0.42, 0.62)

    def _draw_bar(self, x0, y0, x1, y1, frac, label):
        self.DrawSetPen(c4d.Vector(0.15, 0.15, 0.16))
        self.DrawRectangle(x0, y0, x1, y1)

        if frac >= 0.0:
            fill_w = int(round((x1 - x0 - 2) * max(0.0, min(1.0, frac))))
            if fill_w > 0:
                self.DrawSetPen(self._fill_color(frac))
                self.DrawRectangle(x0 + 1, y0 + 1, x0 + 1 + fill_w, y1 - 1)

        self.DrawSetPen(c4d.Vector(0.30, 0.30, 0.33))
        self.DrawLine(x0, y0, x1, y0)
        self.DrawLine(x1, y0, x1, y1)
        self.DrawLine(x1, y1, x0, y1)
        self.DrawLine(x0, y1, x0, y0)

        try:
            self.DrawSetFont(c4d.FONT_DEFAULT)
        except Exception:
            pass
        self.DrawSetTextCol(c4d.Vector(0.96, 0.96, 0.97), c4d.COLOR_TRANS)
        tw = self.DrawGetTextWidth(label)
        th = self.DrawGetFontHeight()
        tx = x0 + max(4, int((x1 - x0 - tw) / 2))
        ty = y0 + max(1, int((y1 - y0 - th) / 2))
        self.DrawText(label, tx, ty)

    def DrawMsg(self, x1, y1, x2, y2, msg):
        self.OffScreenOn()
        w = max(self.GetWidth(), 10)
        h = max(self.GetHeight(), 10)
        self.DrawSetPen(c4d.COLOR_BG)
        self.DrawRectangle(0, 0, w, h)

        if self.right_label == "":
            self._draw_bar(0, 1, w - 1, h - 2, self.left_frac, self.left_label)
            return

        gap = 6
        mid = max(2, (w - gap) // 2)
        self._draw_bar(0, 1, mid, h - 2, self.left_frac, self.left_label)
        self._draw_bar(mid + gap, 1, w - 1, h - 2, self.right_frac, self.right_label)


class MessageInspectDialog(c4d.gui.GeDialog):
    """Selectable read-only popup for copying any exact snippet from a chat card."""

    def __init__(self, role_label, text):
        super().__init__()
        self._role_label = role_label
        self._text = text or ""

    def CreateLayout(self):
        self.SetTitle(f"Select & Copy — {self._role_label}")
        if self.GroupBegin(3000, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, cols=1, rows=0):
            self.GroupBorderSpace(8, 8, 8, 8)
            ro_style = getattr(c4d, "DR_MULTILINE_READONLY", 0) | getattr(c4d, "DR_MULTILINE_WORDWRAP", 0)
            self.AddMultiLineEditText(
                3001,
                c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT,
                inith=260,
                style=ro_style,
            )
            if self.GroupBegin(3002, c4d.BFH_RIGHT, cols=2, rows=0):
                self.AddButton(3003, c4d.BFH_RIGHT, initw=95, name="Copy All")
                self.AddButton(3004, c4d.BFH_RIGHT, initw=80, name="Close")
                self.GroupEnd()
            self.GroupEnd()
        return True

    def InitValues(self):
        self.SetString(3001, self._text)
        return True

    def Command(self, cid, msg):
        if cid == 3003:
            try:
                c4d.CopyStringToClipboard(self._text)
            except Exception:
                pass
            return True
        if cid == 3004:
            self.Close()
            return True
        return True


class MoGraphIdeasDialog(c4d.gui.GeDialog):
    """BlendPal-style modal MoGraph Idea Roller generating 3 clickable starter prompts."""

    def __init__(self, cfg, seed_text="", scene_context="", selected_objects=None):
        super().__init__()
        self.cfg = cfg
        self._seed_text = (seed_text or "").strip()
        self._scene_context = scene_context or ""
        self._selected_objects = list(selected_objects or [])
        self.selected_prompt = ""
        self._ideas = []
        self._rolling = False
        self._q = queue.Queue()

    def CreateLayout(self):
        self.SetTitle("CinePal — Roll MoGraph Ideas")
        ro_style = getattr(c4d, "DR_MULTILINE_READONLY", 0) | getattr(c4d, "DR_MULTILINE_WORDWRAP", 0)

        if self.GroupBegin(ID_IDEA_ROOT, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, cols=1, rows=0):
            self.GroupBorderSpace(10, 10, 10, 10)

            self.AddStaticText(0, c4d.BFH_LEFT, name="Optional Topic / Seed (leave blank for fresh ideas):")
            self.AddEditText(ID_IDEA_SEED, c4d.BFH_SCALEFIT)

            if self._selected_objects:
                preview = ", ".join(self._selected_objects[:3])
                if len(self._selected_objects) > 3:
                    preview += f" (+{len(self._selected_objects) - 3} more)"
                chk_label = f"Use Selected Object(s): {preview}"
            else:
                chk_label = "Use Selected Object(s) (none selected)"
            self.AddCheckbox(ID_IDEA_CHK_SELECTED, c4d.BFH_LEFT, initw=0, inith=0, name=chk_label)

            if self.GroupBegin(4010, c4d.BFH_SCALEFIT, cols=2, rows=0):
                self.AddComboBox(ID_IDEA_CAT, c4d.BFH_SCALEFIT)
                for idx, (_key, label) in enumerate(prompts.MOGRAPH_IDEA_CATEGORIES):
                    self.AddChild(ID_IDEA_CAT, idx, label)
                self.AddButton(ID_IDEA_ROLL_BTN, c4d.BFH_RIGHT, initw=155, name="Roll 3 Ideas")
                self.GroupEnd()

            self.AddStaticText(ID_IDEA_STATUS, c4d.BFH_SCALEFIT, name="Pick options above and click 'Roll 3 Ideas'.")

            for idx in range(3):
                base = ID_IDEA_CARD_BASE + (idx * 10)
                if self.GroupBegin(base, c4d.BFH_SCALEFIT, cols=1, rows=0):
                    self.GroupBorder(c4d.BORDER_GROUP_IN)
                    self.GroupBorderSpace(8, 6, 8, 6)
                    if self.GroupBegin(base + 5, c4d.BFH_SCALEFIT, cols=2, rows=0):
                        self.AddStaticText(ID_IDEA_TITLE_BASE + (idx * 10), c4d.BFH_SCALEFIT, name=f"Idea {idx + 1} —")
                        self.AddButton(ID_IDEA_USE_BASE + (idx * 10), c4d.BFH_RIGHT, initw=75, name="Use")
                        self.GroupEnd()
                    self.AddMultiLineEditText(
                        ID_IDEA_DESC_BASE + (idx * 10),
                        c4d.BFH_SCALEFIT,
                        inith=58,
                        style=ro_style,
                    )
                    self.GroupEnd()

            if self.GroupBegin(4020, c4d.BFH_RIGHT, cols=1, rows=0):
                self.AddButton(ID_IDEA_CLOSE, c4d.BFH_RIGHT, initw=85, name="Close")
                self.GroupEnd()

            self.GroupEnd()
        return True

    def InitValues(self):
        self.SetString(ID_IDEA_SEED, self._seed_text)
        self.SetInt32(ID_IDEA_CAT, 0)
        has_sel = bool(self._selected_objects)
        self.SetBool(ID_IDEA_CHK_SELECTED, has_sel)
        self.Enable(ID_IDEA_CHK_SELECTED, has_sel)
        for idx in range(3):
            self.Enable(ID_IDEA_USE_BASE + (idx * 10), False)
            self.SetString(ID_IDEA_DESC_BASE + (idx * 10), "")
        try:
            self.SetTimer(80)
        except Exception:
            pass
        return True

    def DestroyWindow(self):
        try:
            self.SetTimer(0)
        except Exception:
            pass

    def _start_roll(self):
        if self._rolling:
            return
        provider, base_url, api_key, model, _role = config.get_model_for_task(self.cfg, "chat")
        if not api_client.is_cli_provider(provider) and provider != "OLLAMA" and not api_key:
            self.SetString(ID_IDEA_STATUS, f"Set an API key for {provider} in Settings first.")
            return
        if not model:
            self.SetString(ID_IDEA_STATUS, "Set a Chat Model ID in Settings first.")
            return

        cat_idx = self.GetInt32(ID_IDEA_CAT)
        if 0 <= cat_idx < len(prompts.MOGRAPH_IDEA_CATEGORIES):
            cat_label = prompts.MOGRAPH_IDEA_CATEGORIES[cat_idx][1]
        else:
            cat_label = "Any MoGraph"
        seed = self.GetString(ID_IDEA_SEED).strip()
        focus_selected = bool(self._selected_objects and self.GetBool(ID_IDEA_CHK_SELECTED))
        messages = prompts.build_mograph_ideas_messages(
            category_label=cat_label,
            seed_text=seed,
            scene_context_text=self._scene_context,
            selected_objects=self._selected_objects,
            focus_selected=focus_selected,
        )

        self._rolling = True
        self.Enable(ID_IDEA_ROLL_BTN, False)
        for idx in range(3):
            self.Enable(ID_IDEA_USE_BASE + (idx * 10), False)
        target_note = f" for {self._selected_objects[0]}" if focus_selected else ""
        self.SetString(ID_IDEA_STATUS, f"Rolling 3 {cat_label} ideas{target_note} [Chat: {model}]...")

        def worker():
            try:
                result = api_client.chat_completion_stream(
                    provider=provider,
                    base_url=base_url,
                    api_key=api_key,
                    model=model,
                    messages=messages,
                    use_web_docs=False,
                    on_chunk=None,
                    cancel_event=None,
                    timeout=90,
                )
                if isinstance(result, tuple):
                    ok = bool(result[0])
                    full_text = str(result[1] if len(result) > 1 else "")
                else:
                    ok = True
                    full_text = str(result or "")
                self._q.put(("done", (ok, full_text)))
            except Exception as exc:
                self._q.put(("done", (False, str(exc))))

        threading.Thread(target=worker, daemon=True, name="CinePalIdeasWorker").start()

    def Timer(self, msg):
        while True:
            try:
                kind, payload = self._q.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                ok, full_text = payload
                self._rolling = False
                self.Enable(ID_IDEA_ROLL_BTN, True)
                if not ok:
                    self.SetString(ID_IDEA_STATUS, f"Roll failed: {full_text[:90]}")
                    continue
                ideas = prompts.parse_mograph_ideas_response(full_text)
                if not ideas:
                    self.SetString(ID_IDEA_STATUS, "Could not parse ideas — click Roll 3 Ideas to retry.")
                    continue
                self._ideas = ideas
                for idx in range(3):
                    t_id = ID_IDEA_TITLE_BASE + (idx * 10)
                    u_id = ID_IDEA_USE_BASE + (idx * 10)
                    d_id = ID_IDEA_DESC_BASE + (idx * 10)
                    if idx < len(ideas):
                        self.SetString(t_id, f"•  {ideas[idx]['title']}")
                        self.SetString(d_id, ideas[idx]["prompt"])
                        self.Enable(u_id, True)
                    else:
                        self.SetString(t_id, f"Idea {idx + 1} —")
                        self.SetString(d_id, "")
                        self.Enable(u_id, False)
                self.SetString(ID_IDEA_STATUS, f"Rolled {len(ideas)} ideas (click Use or Roll again)")

    def Command(self, cid, msg):
        if cid == ID_IDEA_ROLL_BTN:
            self._start_roll()
            return True
        if cid == ID_IDEA_CLOSE:
            self.Close()
            return True
        for idx in range(3):
            if cid == ID_IDEA_USE_BASE + (idx * 10):
                if idx < len(self._ideas):
                    self.selected_prompt = self._ideas[idx]["prompt"]
                    self.Close()
                return True
        return True


class TexturePreviewArea(c4d.gui.GeUserArea):
    """Aspect-preserving live preview area for AI-generated textures."""

    def __init__(self, min_w=300, min_h=220):
        super().__init__()
        self._min_w = min_w
        self._min_h = min_h
        self._bmp = None
        self._placeholder = "Generated texture preview will appear here"

    def set_image_path(self, filepath):
        self._bmp = None
        if filepath and os.path.isfile(filepath):
            try:
                bmp = c4d.bitmaps.BaseBitmap()
                res, _is_movie = bmp.InitWith(filepath)
                if res == c4d.IMAGERESULT_OK and bmp.GetBw() > 0 and bmp.GetBh() > 0:
                    self._bmp = bmp
            except Exception:
                self._bmp = None
        self.Redraw()

    def set_placeholder(self, text):
        self._bmp = None
        self._placeholder = str(text or "")
        self.Redraw()

    def GetMinSize(self):
        return self._min_w, self._min_h

    def DrawMsg(self, x1, y1, x2, y2, msg):
        self.OffScreenOn()
        w = max(self.GetWidth(), 40)
        h = max(self.GetHeight(), 40)
        self.DrawSetPen(c4d.Vector(0.11, 0.11, 0.12))
        self.DrawRectangle(0, 0, w, h)
        self.DrawSetPen(c4d.Vector(0.24, 0.25, 0.28))
        self.DrawLine(0, 0, w - 1, 0)
        self.DrawLine(w - 1, 0, w - 1, h - 1)
        self.DrawLine(w - 1, h - 1, 0, h - 1)
        self.DrawLine(0, h - 1, 0, 0)

        if self._bmp is not None:
            bw = max(1, self._bmp.GetBw())
            bh = max(1, self._bmp.GetBh())
            avail_w = max(16, w - 12)
            avail_h = max(16, h - 12)
            scale = min(avail_w / float(bw), avail_h / float(bh))
            dw = max(1, int(round(bw * scale)))
            dh = max(1, int(round(bh * scale)))
            dx = (w - dw) // 2
            dy = (h - dh) // 2
            self.DrawBitmap(self._bmp, dx, dy, dw, dh, 0, 0, bw, bh, c4d.BMP_NORMAL)
            return

        try:
            self.DrawSetFont(c4d.FONT_DEFAULT)
        except Exception:
            pass
        self.DrawSetTextCol(c4d.Vector(0.62, 0.65, 0.70), c4d.COLOR_TRANS)
        tw = self.DrawGetTextWidth(self._placeholder)
        th = self.DrawGetFontHeight()
        self.DrawText(self._placeholder, max(8, (w - tw) // 2), max(8, (h - th) // 2))


class ImageMaterialDialog(c4d.gui.GeDialog):
    """Modal AI Texture & Native Cinema 4D Material Generator."""

    def __init__(self, cfg, seed_text="", selected_objects=None):
        super().__init__()
        self.cfg = cfg
        self._seed_text = (seed_text or "").strip()
        self._selected_objects = list(selected_objects or [])
        self._preview = TexturePreviewArea(min_w=320, min_h=220)
        self._generating = False
        self._cancel_event = threading.Event()
        self._q = queue.Queue()
        self._last_image_path = ""
        self._last_prompt_used = ""
        self.did_generate = False
        self.created_summary = ""

    def CreateLayout(self):
        self.SetTitle("CinePal — AI Material & Texture Generator")
        wrap_style = getattr(c4d, "DR_MULTILINE_WORDWRAP", 0)

        if self.GroupBegin(ID_MAT_ROOT, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, cols=1, rows=0):
            self.GroupBorderSpace(10, 10, 10, 10)

            self.AddStaticText(ID_MAT_HEADER, c4d.BFH_SCALEFIT, name="Provider | Image Model")

            self.AddStaticText(0, c4d.BFH_LEFT, name="Describe the surface / material texture:")
            self.AddMultiLineEditText(ID_MAT_PROMPT, c4d.BFH_SCALEFIT, inith=54, style=wrap_style)

            if self.GroupBegin(5020, c4d.BFH_SCALEFIT, cols=2, rows=0):
                self.AddStaticText(0, c4d.BFH_LEFT, name="Material Name (optional):")
                self.AddEditText(ID_MAT_NAME, c4d.BFH_SCALEFIT)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Aspect Ratio:")
                self.AddComboBox(ID_MAT_ASPECT, c4d.BFH_SCALEFIT)
                for idx, (_k, lbl) in enumerate(materials_c4d.IMAGE_ASPECT_RATIOS):
                    self.AddChild(ID_MAT_ASPECT, idx, lbl)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Surface Finish:")
                self.AddComboBox(ID_MAT_FINISH, c4d.BFH_SCALEFIT)
                for idx, (_k, lbl) in enumerate(materials_c4d.MATERIAL_FINISHES):
                    self.AddChild(ID_MAT_FINISH, idx, lbl)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Projection / Tiles:")
                if self.GroupBegin(5021, c4d.BFH_SCALEFIT, cols=2, rows=0):
                    self.AddComboBox(ID_MAT_PROJECTION, c4d.BFH_SCALEFIT)
                    for idx, (_k, lbl) in enumerate(materials_c4d.TEXTURE_PROJECTIONS):
                        self.AddChild(ID_MAT_PROJECTION, idx, lbl)
                    self.AddEditNumberArrows(ID_MAT_TILES, c4d.BFH_RIGHT, initw=75)
                    self.GroupEnd()
                self.GroupEnd()

            if self.GroupBegin(5022, c4d.BFH_SCALEFIT, cols=2, rows=0):
                self.AddCheckbox(ID_MAT_CHK_SEAMLESS, c4d.BFH_LEFT, initw=0, inith=0, name="Seamless / Tileable")
                self.AddCheckbox(ID_MAT_CHK_BUMP, c4d.BFH_LEFT, initw=0, inith=0, name="Add Bump Channel")
                self.AddCheckbox(ID_MAT_CHK_AUTOCREATE, c4d.BFH_LEFT, initw=0, inith=0, name="Auto-Create Material")
                if self._selected_objects:
                    preview = ", ".join(self._selected_objects[:2])
                    if len(self._selected_objects) > 2:
                        preview += f" (+{len(self._selected_objects) - 2})"
                    assign_lbl = f"Apply to Selected: {preview}"
                else:
                    assign_lbl = "Apply to Selected (none selected)"
                self.AddCheckbox(ID_MAT_CHK_ASSIGN, c4d.BFH_LEFT, initw=0, inith=0, name=assign_lbl)
                self.GroupEnd()

            self.AddUserArea(ID_MAT_PREVIEW, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, initw=320, inith=220)
            self.AttachUserArea(self._preview, ID_MAT_PREVIEW)

            self.AddStaticText(ID_MAT_STATUS, c4d.BFH_SCALEFIT, name="Enter a material prompt and click Generate Texture.")
            self.AddStaticText(ID_MAT_PATH, c4d.BFH_SCALEFIT, name="")

            if self.GroupBegin(5025, c4d.BFH_SCALEFIT, cols=4, rows=0):
                self.AddButton(ID_MAT_BTN_GEN, c4d.BFH_SCALEFIT, name="Generate Texture")
                self.AddButton(ID_MAT_BTN_STOP, c4d.BFH_RIGHT, initw=60, name="Stop")
                self.AddButton(ID_MAT_BTN_APPLY, c4d.BFH_RIGHT, initw=155, name="Create / Apply Material")
                self.AddButton(ID_MAT_BTN_CLOSE, c4d.BFH_RIGHT, initw=75, name="Close")
                self.GroupEnd()

            self.GroupEnd()
        return True

    def InitValues(self):
        provider, _base_url, _api_key, img_model, _role = config.get_model_for_task(self.cfg, "image")
        model_disp = img_model or ("built-in" if provider in ("ANTIGRAVITY_CLI", "CODEX_CLI") else "(not set — configure in Settings)")
        self.SetString(ID_MAT_HEADER, f"Image Generator: {provider} | {model_disp}")
        self.SetString(ID_MAT_PROMPT, self._seed_text)
        self.SetString(ID_MAT_NAME, "")
        self.SetInt32(ID_MAT_ASPECT, 0)
        self.SetInt32(ID_MAT_FINISH, 0)
        self.SetInt32(ID_MAT_PROJECTION, 0)
        self.SetFloat(ID_MAT_TILES, 1.0, min=0.1, max=50.0, step=0.5)
        self.SetBool(ID_MAT_CHK_SEAMLESS, True)
        self.SetBool(ID_MAT_CHK_BUMP, True)
        self.SetBool(ID_MAT_CHK_AUTOCREATE, True)
        has_sel = bool(self._selected_objects)
        self.SetBool(ID_MAT_CHK_ASSIGN, has_sel)
        self.Enable(ID_MAT_CHK_ASSIGN, has_sel)
        self.Enable(ID_MAT_BTN_STOP, False)
        self.Enable(ID_MAT_BTN_APPLY, False)
        try:
            self.SetTimer(80)
        except Exception:
            pass
        return True

    def DestroyWindow(self):
        try:
            self.SetTimer(0)
        except Exception:
            pass
        self._cancel_event.set()

    def _selected_finish_key(self):
        idx = self.GetInt32(ID_MAT_FINISH)
        if 0 <= idx < len(materials_c4d.MATERIAL_FINISHES):
            return materials_c4d.MATERIAL_FINISHES[idx][0]
        return "satin"

    def _selected_aspect_key(self):
        idx = self.GetInt32(ID_MAT_ASPECT)
        if 0 <= idx < len(materials_c4d.IMAGE_ASPECT_RATIOS):
            return materials_c4d.IMAGE_ASPECT_RATIOS[idx][0]
        return "1:1"

    def _selected_projection_key(self):
        idx = self.GetInt32(ID_MAT_PROJECTION)
        if 0 <= idx < len(materials_c4d.TEXTURE_PROJECTIONS):
            return materials_c4d.TEXTURE_PROJECTIONS[idx][0]
        return "cubic"

    def _apply_material_now(self):
        if not self._last_image_path or not os.path.isfile(self._last_image_path):
            self.SetString(ID_MAT_STATUS, "Generate a texture first.")
            return
        user_prompt = self.GetString(ID_MAT_PROMPT).strip() or self._last_prompt_used
        mat_name = materials_c4d.derive_material_name(user_prompt, self.GetString(ID_MAT_NAME))
        finish_key = self._selected_finish_key()
        proj_key = self._selected_projection_key()
        tiles = float(self.GetFloat(ID_MAT_TILES) or 1.0)
        add_bump = bool(self.GetBool(ID_MAT_CHK_BUMP))
        assign_sel = bool(self._selected_objects and self.GetBool(ID_MAT_CHK_ASSIGN))

        doc = c4d.documents.GetActiveDocument()
        ok, msg, final_name, assigned = materials_c4d.create_c4d_material_from_texture(
            doc=doc,
            image_path=self._last_image_path,
            mat_name=mat_name,
            finish_key=finish_key,
            add_bump=add_bump,
            assign_to_selected=assign_sel,
            projection=proj_key,
            tiles=tiles,
        )
        self.SetString(ID_MAT_STATUS, msg)
        if ok:
            self.created_summary = (
                f"Material '{final_name}' ({finish_key}, {proj_key} x{tiles:g}"
                + (f", applied to {assigned} object(s)" if assigned else "")
                + f")\nTexture: {self._last_image_path}"
            )

    def _start_generate(self):
        if self._generating:
            return
        user_prompt = self.GetString(ID_MAT_PROMPT).strip()
        if not user_prompt:
            self.SetString(ID_MAT_STATUS, "Describe the material texture you want to generate first.")
            return

        provider, base_url, api_key, img_model, _role = config.get_model_for_task(self.cfg, "image")
        if provider in ("ANTHROPIC", "CLAUDE_CLI", "DEEPSEEK", "OLLAMA"):
            self.SetString(
                ID_MAT_STATUS,
                f"{provider} does not support image generation. Switch to Antigravity CLI, OpenRouter, OpenAI, or Gemini in Settings.",
            )
            return
        if not api_client.is_cli_provider(provider) and not api_key:
            self.SetString(ID_MAT_STATUS, f"Set an API key for {provider} in Settings first.")
            return
        if not api_client.is_cli_provider(provider) and not img_model:
            self.SetString(ID_MAT_STATUS, f"Set an Image Gen Model for {provider} in Settings first.")
            return

        finish_key = self._selected_finish_key()
        aspect_ratio = self._selected_aspect_key()
        seamless = bool(self.GetBool(ID_MAT_CHK_SEAMLESS))
        full_prompt = materials_c4d.build_texture_prompt(user_prompt, finish_key=finish_key, seamless=seamless)
        mat_name = materials_c4d.derive_material_name(user_prompt, self.GetString(ID_MAT_NAME))

        doc = c4d.documents.GetActiveDocument()
        # Resolve target directory on main thread before spawning worker
        tex_dir = materials_c4d.resolve_textures_dir(doc=doc)

        self._generating = True
        self._cancel_event.clear()
        self._last_prompt_used = user_prompt
        self.Enable(ID_MAT_BTN_GEN, False)
        self.Enable(ID_MAT_BTN_STOP, True)
        self.Enable(ID_MAT_BTN_APPLY, False)
        self._preview.set_placeholder("Generating texture...")
        self.SetString(ID_MAT_STATUS, f"Generating texture [{provider}: {img_model or 'built-in'}]...")

        def worker():
            try:
                img_bytes, ext = api_client.generate_image(
                    provider=provider,
                    base_url=base_url,
                    api_key=api_key,
                    model=img_model,
                    prompt=full_prompt,
                    aspect_ratio=aspect_ratio,
                    timeout=150,
                    cancel_event=self._cancel_event,
                )
                clean_ext = (ext or "png").lstrip(".").lower()
                if clean_ext not in ("png", "jpg", "jpeg", "webp"):
                    clean_ext = "png"
                stamp = time.strftime("%Y%m%d_%H%M%S")
                fname = f"{materials_c4d._slugify(mat_name)}_{stamp}.{clean_ext}"
                out_path = os.path.join(tex_dir, fname)
                with open(out_path, "wb") as fh:
                    fh.write(img_bytes)
                self._q.put(("done", (True, out_path)))
            except Exception as exc:
                self._q.put(("done", (False, str(exc))))

        threading.Thread(target=worker, daemon=True, name="CinePalImageWorker").start()

    def Timer(self, msg):
        while True:
            try:
                kind, payload = self._q.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                ok, value = payload
                self._generating = False
                self.Enable(ID_MAT_BTN_GEN, True)
                self.Enable(ID_MAT_BTN_STOP, False)
                if not ok:
                    self._preview.set_placeholder("Generation failed")
                    self.SetString(ID_MAT_STATUS, f"Error: {value[:110]}")
                    self.Enable(ID_MAT_BTN_APPLY, bool(self._last_image_path))
                    continue

                self._last_image_path = value
                self.did_generate = True
                self._preview.set_image_path(value)
                self.SetString(ID_MAT_PATH, f"Saved: {value}")
                self.Enable(ID_MAT_BTN_APPLY, True)
                if self.GetBool(ID_MAT_CHK_AUTOCREATE):
                    self._apply_material_now()
                else:
                    self.SetString(ID_MAT_STATUS, "Texture generated! Click 'Create / Apply Material' to build C4D material.")

    def Command(self, cid, msg):
        if cid == ID_MAT_BTN_GEN:
            self._start_generate()
            return True
        if cid == ID_MAT_BTN_STOP:
            self._cancel_event.set()
            self.SetString(ID_MAT_STATUS, "Cancelling...")
            return True
        if cid == ID_MAT_BTN_APPLY:
            self._apply_material_now()
            return True
        if cid == ID_MAT_BTN_CLOSE:
            self.Close()
            return True
        return True


class ChatViewArea(c4d.gui.GeUserArea):
    """Custom scrollable chat renderer with exact GeClipMap font sizing, highlighted YOU cards & auto-scroll."""

    def __init__(self, font_size_pt=14, on_status=None, on_run_code=None):
        super().__init__()
        self._font_size_pt = int(font_size_pt or 0)
        self._on_status = on_status
        self._on_run_code = on_run_code
        self._cards = []
        self._vis_lines = []
        self._sel_start = None  # (vis_line_idx, char_idx)
        self._sel_end = None    # (vis_line_idx, char_idx)
        self._total_h = 240
        self._wrap_w = 360
        self._raw_turns = []
        self._measure_cm = None
        self._font_bc = None

    def _ensure_clipmap_font(self):
        """Prepare a GeClipMap + BaseContainer font for exact point-size measurement & rendering."""
        if self._font_size_pt <= 0:
            return None
        try:
            gcm_cls = c4d.bitmaps.GeClipMap
            if self._measure_cm is None:
                cm = gcm_cls()
                if cm.Init(64, 64, 32) not in (c4d.IMAGERESULT_OK, True):
                    return None
                self._measure_cm = cm
            if self._font_bc is None:
                for def_id in (getattr(c4d, "GE_FONT_DEFAULT_SYSTEM", 0), 0, 1):
                    try:
                        bc = gcm_cls.GetDefaultFont(def_id)
                        if bc is not None:
                            self._font_bc = bc
                            break
                    except Exception:
                        continue
            if self._font_bc is not None:
                self._measure_cm.BeginDraw()
                try:
                    self._measure_cm.SetFont(self._font_bc, float(self._font_size_pt))
                    th = self._measure_cm.TextHeight()
                finally:
                    self._measure_cm.EndDraw()
                if th > 0:
                    return self._measure_cm
        except Exception:
            pass
        return None

    def set_font_size(self, size_pt):
        new_pt = int(size_pt or 0)
        if new_pt != self._font_size_pt:
            self._font_size_pt = new_pt
            self._reflow()
            self.LayoutChanged()
            self.Redraw()

    def set_turns(self, turns):
        self._raw_turns = list(turns or [])
        self._sel_start = None
        self._sel_end = None
        self._reflow()
        self.Redraw()
        return self._total_h

    def has_selection(self):
        return (
            self._sel_start is not None
            and self._sel_end is not None
            and self._sel_start != self._sel_end
            and bool(self._vis_lines)
        )

    def clear_selection(self):
        if self._sel_start is not None or self._sel_end is not None:
            self._sel_start = None
            self._sel_end = None
            self.Redraw()

    def _ordered_selection(self):
        if not self.has_selection():
            return None
        a = self._sel_start
        b = self._sel_end
        return (a, b) if a <= b else (b, a)

    def get_selected_text(self):
        sel = self._ordered_selection()
        if not sel:
            return ""
        (l0, c0), (l1, c1) = sel
        n = len(self._vis_lines)
        l0 = max(0, min(l0, n - 1))
        l1 = max(0, min(l1, n - 1))
        if l0 == l1:
            return self._vis_lines[l0]["text"][c0:c1]
        parts = [self._vis_lines[l0]["text"][c0:]]
        for li in range(l0 + 1, l1):
            parts.append(self._vis_lines[li]["text"])
        parts.append(self._vis_lines[l1]["text"][:c1])
        return "\n".join(parts)

    def copy_selection(self):
        txt = self.get_selected_text()
        if not txt:
            return False
        try:
            c4d.CopyStringToClipboard(txt)
            if self._on_status:
                self._on_status(f"Copied selection ({len(txt)} chars)")
            return True
        except Exception:
            return False

    def _hit_test_pos(self, mx, my):
        """Map local (mx, my) to (vis_line_idx, char_idx) using exact font metrics."""
        if not self._vis_lines:
            return None
        # Find visual line containing my, or nearest line
        chosen = None
        best_dist = 10**9
        for vl in self._vis_lines:
            if vl["y0"] <= my <= vl["y1"]:
                chosen = vl
                break
            d = (vl["y0"] - my) if my < vl["y0"] else (my - vl["y1"])
            if d < best_dist:
                best_dist = d
                chosen = vl
        if chosen is None:
            return None

        text = chosen["text"]
        rel_x = mx - chosen["x0"]
        if rel_x <= 0 or not text:
            return (chosen["idx"], 0)

        # Binary search character boundary closest to rel_x
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._measure_px(text[:mid + 1]) < rel_x:
                lo = mid + 1
            else:
                hi = mid
        # Snap to nearer side of character lo
        if 0 < lo <= len(text):
            prev_w = self._measure_px(text[:lo - 1])
            cur_w = self._measure_px(text[:lo])
            if (rel_x - prev_w) < (cur_w - rel_x):
                lo -= 1
        elif lo < len(text):
            cur_w = self._measure_px(text[:lo])
            nxt_w = self._measure_px(text[:lo + 1])
            if (nxt_w - rel_x) < (rel_x - cur_w):
                lo += 1
        return (chosen["idx"], max(0, min(lo, len(text))))

    def GetMinSize(self):
        return 260, max(240, self._total_h)

    def Sized(self, w, h):
        if w > 80 and abs(w - self._wrap_w) > 6:
            self._wrap_w = w
            old_h = self._total_h
            self._reflow()
            if abs(self._total_h - old_h) > 2:
                self.LayoutChanged()
            self.Redraw()

    def _measure_px(self, s):
        cm = self._ensure_clipmap_font()
        if cm is not None:
            try:
                cm.BeginDraw()
                try:
                    cm.SetFont(self._font_bc, float(self._font_size_pt))
                    return cm.TextWidth(s)
                finally:
                    cm.EndDraw()
            except Exception:
                pass
        try:
            return self.DrawGetTextWidth(s)
        except Exception:
            return len(s) * 7

    def _line_h(self):
        cm = self._ensure_clipmap_font()
        if cm is not None:
            try:
                cm.BeginDraw()
                try:
                    cm.SetFont(self._font_bc, float(self._font_size_pt))
                    fh = cm.TextHeight()
                finally:
                    cm.EndDraw()
                if fh and fh > 6:
                    return fh + 4
            except Exception:
                pass
        try:
            fh = self.DrawGetFontHeight()
            if fh and fh > 6:
                return fh + 4
        except Exception:
            pass
        return 18

    def _reflow(self):
        if self._ensure_clipmap_font() is None:
            _apply_chat_font(self, self._font_size_pt)

        w = max(self.GetWidth() or self._wrap_w, 240)
        self._wrap_w = w
        lh = self._line_h()
        pad_x = 12
        pad_y = 8
        margin_x = 6
        code_pad_x = 10
        code_pad_y = 6
        block_gap = 6
        card_gap = 8
        inner_w = max(120, w - (pad_x * 2) - 16)
        code_inner_w = max(100, inner_w - (code_pad_x * 2) - 4)

        cards = []
        vis_lines = []
        y = 8
        for card_idx, turn in enumerate(self._raw_turns):
            role = turn.get("role", "assistant")
            raw_text = turn.get("text", "")
            display_text = raw_text if role == "user" else format_chat_plain_text(raw_text)
            raw_blocks = [{"kind": "text", "text": display_text}] if role == "user" else _split_display_blocks(display_text)

            header_h = lh + 2
            cur_rel_y = pad_y + header_h
            laid_blocks = []
            for b_idx, blk in enumerate(raw_blocks):
                if b_idx > 0:
                    cur_rel_y += block_gap
                line_start_idx = len(vis_lines)
                if blk["kind"] == "code":
                    wrapped = wrap_text_lines(blk["text"], code_inner_w, self._measure_px)
                    code_hdr_h = lh + 4
                    box_h = code_hdr_h + code_pad_y + (len(wrapped) * lh) + code_pad_y
                    text_x0 = (margin_x + pad_x - 2) + code_pad_x
                    line_y = y + cur_rel_y + code_hdr_h + code_pad_y
                    for ln in wrapped:
                        vis_lines.append({
                            "idx": len(vis_lines),
                            "card_idx": card_idx,
                            "text": ln,
                            "x0": text_x0,
                            "y0": line_y,
                            "y1": line_y + lh,
                        })
                        line_y += lh
                    laid_blocks.append({
                        "kind": "code",
                        "lang": blk.get("lang") or "CODE",
                        "raw_code": blk["text"],
                        "lines": wrapped,
                        "line_start_idx": line_start_idx,
                        "rel_y0": cur_rel_y,
                        "rel_y1": cur_rel_y + box_h,
                        "hdr_h": code_hdr_h,
                        "run_rect": None,
                        "copy_rect": None,
                    })
                    cur_rel_y += box_h
                else:
                    wrapped = wrap_text_lines(blk["text"], inner_w, self._measure_px)
                    txt_h = len(wrapped) * lh
                    text_x0 = margin_x + pad_x
                    line_y = y + cur_rel_y
                    for ln in wrapped:
                        vis_lines.append({
                            "idx": len(vis_lines),
                            "card_idx": card_idx,
                            "text": ln,
                            "x0": text_x0,
                            "y0": line_y,
                            "y1": line_y + lh,
                        })
                        line_y += lh
                    laid_blocks.append({
                        "kind": "text",
                        "lines": wrapped,
                        "line_start_idx": line_start_idx,
                        "rel_y0": cur_rel_y,
                        "rel_y1": cur_rel_y + txt_h,
                    })
                    cur_rel_y += txt_h

            card_h = cur_rel_y + pad_y
            cards.append({
                "role": role,
                "meta": str(turn.get("meta") or ""),
                "persona": str(turn.get("persona") or ""),
                "display_text": display_text,
                "blocks": laid_blocks,
                "y0": y,
                "y1": y + card_h,
                "copy_rect": None,
            })
            y += card_h + card_gap

        self._cards = cards
        self._vis_lines = vis_lines
        self._total_h = max(240, y + 6)

    def _draw_via_clipmap(self, x1, y1, x2, y2):
        """Render exact point-size text at native HiDPI physical pixels via GeClipMap."""
        if self._font_size_pt <= 0 or self._ensure_clipmap_font() is None:
            return False
        vw = max(1, x2 - x1 + 1)
        vh = max(1, y2 - y1 + 1)
        w = max(self.GetWidth(), 200)
        try:
            dpr = max(1.0, float(self.GetPixelRatio())) if hasattr(self, "GetPixelRatio") else 1.0
        except Exception:
            dpr = 1.0

        pw = max(1, int(round(vw * dpr)))
        ph = max(1, int(round(vh * dpr)))

        def _s(v):
            return int(round(v * dpr))

        try:
            cm = c4d.bitmaps.GeClipMap()
            if cm.Init(pw, ph, 32) not in (c4d.IMAGERESULT_OK, True):
                return False
            cm.BeginDraw()
            try:
                cm.SetFont(self._font_bc, float(self._font_size_pt) * dpr)
                lh_logical = self._line_h()

                cm.SetColor(28, 28, 31, 255)
                cm.FillRect(0, 0, pw - 1, ph - 1)

                pad_x = 12
                pad_y = 8
                margin_x = 6

                for card in self._cards:
                    cy0 = card["y0"]
                    cy1 = card["y1"]
                    if cy1 < y1 - 20 or cy0 > y2 + 20:
                        continue

                    is_user = (card["role"] == "user")
                    rx0 = margin_x
                    rx1 = w - margin_x - 2
                    dx0 = _s(rx0 - x1)
                    dx1 = _s(rx1 - x1)
                    dy0 = _s(cy0 - y1)
                    dy1 = _s(cy1 - y1)

                    if is_user:
                        cm.SetColor(36, 59, 87, 255)
                        cm.FillRect(dx0, dy0, dx1, dy1)
                        cm.SetColor(61, 112, 168, 255)
                        cm.Rect(dx0, dy0, dx1, dy1)
                        cm.SetColor(71, 158, 240, 255)
                        cm.FillRect(dx0, dy0, dx0 + _s(3), dy1)
                        hdr_rgb = (166, 217, 255)
                        hdr_label = "YOU"
                    else:
                        cm.SetColor(38, 38, 43, 255)
                        cm.FillRect(dx0, dy0, dx1, dy1)
                        cm.SetColor(59, 59, 66, 255)
                        cm.Rect(dx0, dy0, dx1, dy1)
                        hdr_rgb = (158, 184, 209)
                        meta = card.get("meta") or ""
                        persona = card.get("persona") or ""
                        base_name = f"CINEPAL ({persona})" if persona else "CINEPAL"
                        hdr_label = f"{base_name}  •  {meta}" if meta else base_name

                    copy_lbl = "Copy"
                    cw = max(36, int(round(cm.TextWidth(copy_lbl) / dpr)) + 12)
                    ch = max(16, lh_logical - 1)
                    cx1 = rx1 - 8
                    cx0 = cx1 - cw
                    cy_btn0 = cy0 + 5
                    cy_btn1 = cy_btn0 + ch
                    card["copy_rect"] = (cx0, cy_btn0, cx1, cy_btn1)

                    max_hdr_px = max(60, (cx0 - (rx0 + pad_x)) - 8)
                    if int(round(cm.TextWidth(hdr_label) / dpr)) > max_hdr_px:
                        while len(hdr_label) > 10 and int(round(cm.TextWidth(hdr_label + "...") / dpr)) > max_hdr_px:
                            hdr_label = hdr_label[:-1]
                        hdr_label = hdr_label.rstrip() + "..."

                    ty_log = (cy0 - y1) + pad_y
                    cm.SetColor(hdr_rgb[0], hdr_rgb[1], hdr_rgb[2], 255)
                    cm.TextAt(_s(rx0 - x1 + pad_x), _s(ty_log), hdr_label)

                    cm.SetColor(51, 56, 66, 255)
                    cm.FillRect(_s(cx0 - x1), _s(cy_btn0 - y1), _s(cx1 - x1), _s(cy_btn1 - y1))
                    cm.SetColor(87, 94, 107, 255)
                    cm.Rect(_s(cx0 - x1), _s(cy_btn0 - y1), _s(cx1 - x1), _s(cy_btn1 - y1))
                    cm.SetColor(214, 222, 235, 255)
                    cm.TextAt(_s(cx0 - x1 + 6), _s(cy_btn0 - y1 + 1), copy_lbl)

                    code_pad_x = 10
                    code_pad_y = 6
                    sel_range = self._ordered_selection()
                    for blk in card.get("blocks") or []:
                        by0 = cy0 + blk["rel_y0"]
                        by1 = cy0 + blk["rel_y1"]
                        if by1 < y1 - 20 or by0 > y2 + 20:
                            continue
                        l_start = blk.get("line_start_idx", -1)
                        if blk["kind"] == "code":
                            bx0 = rx0 + pad_x - 2
                            bx1 = rx1 - pad_x + 2
                            dbx0 = _s(bx0 - x1)
                            dbx1 = _s(bx1 - x1)
                            dby0 = _s(by0 - y1)
                            dby1 = _s(by1 - y1)
                            hdr_h = blk.get("hdr_h", lh_logical + 2)
                            dby_hdr = _s(by0 + hdr_h - y1)

                            # Dark editor container + header strip + subtle border + left accent
                            cm.SetColor(22, 24, 29, 255)
                            cm.FillRect(dbx0, dby0, dbx1, dby1)
                            cm.SetColor(30, 34, 42, 255)
                            cm.FillRect(dbx0, dby0, dbx1, dby_hdr)
                            cm.SetColor(56, 62, 74, 255)
                            cm.Rect(dbx0, dby0, dbx1, dby1)
                            cm.SetColor(86, 156, 214, 255)
                            cm.FillRect(dbx0, dby0, dbx0 + _s(3), dby1)

                            cm.SetColor(145, 178, 214, 255)
                            cm.TextAt(_s(bx0 - x1 + code_pad_x), _s((by0 - y1) + 3), blk.get("lang") or "CODE")

                            # Per-code-block Copy & Run buttons in header strip
                            btn_h = max(15, hdr_h - 4)
                            btn_y0 = by0 + 2
                            btn_y1 = btn_y0 + btn_h

                            cc_lbl = "Copy"
                            cc_w = max(36, int(round(cm.TextWidth(cc_lbl) / dpr)) + 12)
                            cc_x1 = bx1 - 6
                            cc_x0 = cc_x1 - cc_w
                            blk["copy_rect"] = (cc_x0, btn_y0, cc_x1, btn_y1)

                            cm.SetColor(48, 53, 64, 255)
                            cm.FillRect(_s(cc_x0 - x1), _s(btn_y0 - y1), _s(cc_x1 - x1), _s(btn_y1 - y1))
                            cm.SetColor(82, 90, 106, 255)
                            cm.Rect(_s(cc_x0 - x1), _s(btn_y0 - y1), _s(cc_x1 - x1), _s(btn_y1 - y1))
                            cm.SetColor(214, 222, 235, 255)
                            cm.TextAt(_s(cc_x0 - x1 + 6), _s(btn_y0 - y1 + 1), cc_lbl)

                            lang_up = (blk.get("lang") or "CODE").upper()
                            if lang_up in ("PYTHON", "PY", "CODE"):
                                rn_lbl = "Run"
                                rn_w = max(36, int(round(cm.TextWidth(rn_lbl) / dpr)) + 14)
                                rn_x1 = cc_x0 - 6
                                rn_x0 = rn_x1 - rn_w
                                blk["run_rect"] = (rn_x0, btn_y0, rn_x1, btn_y1)

                                cm.SetColor(38, 96, 66, 255)
                                cm.FillRect(_s(rn_x0 - x1), _s(btn_y0 - y1), _s(rn_x1 - x1), _s(btn_y1 - y1))
                                cm.SetColor(68, 152, 108, 255)
                                cm.Rect(_s(rn_x0 - x1), _s(btn_y0 - y1), _s(rn_x1 - x1), _s(btn_y1 - y1))
                                cm.SetColor(232, 250, 240, 255)
                                cm.TextAt(_s(rn_x0 - x1 + 7), _s(btn_y0 - y1 + 1), rn_lbl)
                            else:
                                blk["run_rect"] = None

                            code_y = (by0 - y1) + hdr_h + code_pad_y
                            for li_off, ln in enumerate(blk["lines"]):
                                g_li = l_start + li_off
                                if sel_range and sel_range[0][0] <= g_li <= sel_range[1][0]:
                                    c0 = sel_range[0][1] if g_li == sel_range[0][0] else 0
                                    c1 = sel_range[1][1] if g_li == sel_range[1][0] else len(ln)
                                    px0 = cm.TextWidth(ln[:c0]) if c0 > 0 else 0
                                    px1 = cm.TextWidth(ln[:c1]) if c1 > 0 else (px0 + _s(6) if not ln else px0)
                                    if px1 > px0:
                                        cm.SetColor(52, 108, 176, 255)
                                        cm.FillRect(
                                            _s(bx0 - x1 + code_pad_x) + px0,
                                            _s(code_y) - 1,
                                            _s(bx0 - x1 + code_pad_x) + px1,
                                            _s(code_y + lh_logical) - 1,
                                        )
                                if ln:
                                    cm.SetColor(214, 226, 242, 255)
                                    cm.TextAt(_s(bx0 - x1 + code_pad_x), _s(code_y), ln)
                                code_y += lh_logical
                        else:
                            ty_log = by0 - y1
                            for li_off, ln in enumerate(blk["lines"]):
                                g_li = l_start + li_off
                                if sel_range and sel_range[0][0] <= g_li <= sel_range[1][0]:
                                    c0 = sel_range[0][1] if g_li == sel_range[0][0] else 0
                                    c1 = sel_range[1][1] if g_li == sel_range[1][0] else len(ln)
                                    px0 = cm.TextWidth(ln[:c0]) if c0 > 0 else 0
                                    px1 = cm.TextWidth(ln[:c1]) if c1 > 0 else (px0 + _s(6) if not ln else px0)
                                    if px1 > px0:
                                        cm.SetColor(52, 108, 176, 255)
                                        cm.FillRect(
                                            _s(rx0 - x1 + pad_x) + px0,
                                            _s(ty_log) - 1,
                                            _s(rx0 - x1 + pad_x) + px1,
                                            _s(ty_log + lh_logical) - 1,
                                        )
                                if ln:
                                    cm.SetColor(237, 240, 245, 255)
                                    cm.TextAt(_s(rx0 - x1 + pad_x), _s(ty_log), ln)
                                ty_log += lh_logical
            finally:
                cm.EndDraw()

            bmp = cm.GetBitmap()
            if bmp is not None:
                self.DrawBitmap(bmp, x1, y1, vw, vh, 0, 0, pw, ph, c4d.BMP_NORMAL)
                return True
        except Exception:
            pass
        return False

    def DrawMsg(self, x1, y1, x2, y2, msg):
        self.OffScreenOn()
        if self._cards and self._draw_via_clipmap(x1, y1, x2, y2):
            return

        w = max(self.GetWidth(), 200)
        h = max(self.GetHeight(), 200)

        self.DrawSetPen(c4d.Vector(0.11, 0.11, 0.12))
        self.DrawRectangle(0, 0, w, h)

        if not self._cards:
            return

        _apply_chat_font(self, self._font_size_pt)

        lh = self._line_h()
        pad_x = 12
        pad_y = 8
        margin_x = 6

        for card in self._cards:
            cy0 = card["y0"]
            cy1 = card["y1"]
            if cy1 < y1 - 20 or cy0 > y2 + 20:
                continue

            is_user = (card["role"] == "user")
            if is_user:
                bg_col = c4d.Vector(0.14, 0.23, 0.34)
                border_col = c4d.Vector(0.24, 0.44, 0.66)
                accent_col = c4d.Vector(0.28, 0.62, 0.94)
                hdr_col = c4d.Vector(0.65, 0.85, 1.00)
                hdr_label = "YOU"
            else:
                bg_col = c4d.Vector(0.15, 0.15, 0.17)
                border_col = c4d.Vector(0.23, 0.23, 0.26)
                accent_col = None
                hdr_col = c4d.Vector(0.62, 0.72, 0.82)
                meta = card.get("meta") or ""
                persona = card.get("persona") or ""
                base_name = f"CINEPAL ({persona})" if persona else "CINEPAL"
                hdr_label = f"{base_name}  •  {meta}" if meta else base_name

            rx0 = margin_x
            rx1 = w - margin_x - 2

            self.DrawSetPen(bg_col)
            self.DrawRectangle(rx0, cy0, rx1, cy1)

            self.DrawSetPen(border_col)
            self.DrawLine(rx0, cy0, rx1, cy0)
            self.DrawLine(rx1, cy0, rx1, cy1)
            self.DrawLine(rx1, cy1, rx0, cy1)
            self.DrawLine(rx0, cy1, rx0, cy0)

            if accent_col is not None:
                self.DrawSetPen(accent_col)
                self.DrawRectangle(rx0, cy0, rx0 + 3, cy1)

            ty = cy0 + pad_y
            self.DrawSetTextCol(hdr_col, c4d.COLOR_TRANS)
            self.DrawText(hdr_label, rx0 + pad_x, ty)

            copy_lbl = "Copy"
            cw = max(36, self.DrawGetTextWidth(copy_lbl) + 12)
            ch = max(16, lh - 1)
            cx1 = rx1 - 8
            cx0 = cx1 - cw
            cy_btn0 = cy0 + 5
            cy_btn1 = cy_btn0 + ch
            card["copy_rect"] = (cx0, cy_btn0, cx1, cy_btn1)
            self.DrawSetPen(c4d.Vector(0.20, 0.22, 0.26))
            self.DrawRectangle(cx0, cy_btn0, cx1, cy_btn1)
            self.DrawSetPen(c4d.Vector(0.34, 0.37, 0.42))
            self.DrawLine(cx0, cy_btn0, cx1, cy_btn0)
            self.DrawLine(cx1, cy_btn0, cx1, cy_btn1)
            self.DrawLine(cx1, cy_btn1, cx0, cy_btn1)
            self.DrawLine(cx0, cy_btn1, cx0, cy_btn0)
            self.DrawSetTextCol(c4d.Vector(0.84, 0.87, 0.92), c4d.COLOR_TRANS)
            self.DrawText(copy_lbl, cx0 + 6, cy_btn0 + 1)

            code_pad_x = 10
            code_pad_y = 6
            sel_range = self._ordered_selection()
            for blk in card.get("blocks") or []:
                by0 = cy0 + blk["rel_y0"]
                by1 = cy0 + blk["rel_y1"]
                if by1 < y1 - 20 or by0 > y2 + 20:
                    continue
                l_start = blk.get("line_start_idx", -1)
                if blk["kind"] == "code":
                    bx0 = rx0 + pad_x - 2
                    bx1 = rx1 - pad_x + 2
                    hdr_h = blk.get("hdr_h", lh + 2)
                    self.DrawSetPen(c4d.Vector(0.086, 0.094, 0.114))
                    self.DrawRectangle(bx0, by0, bx1, by1)
                    self.DrawSetPen(c4d.Vector(0.118, 0.133, 0.165))
                    self.DrawRectangle(bx0, by0, bx1, by0 + hdr_h)
                    self.DrawSetPen(c4d.Vector(0.22, 0.24, 0.29))
                    self.DrawLine(bx0, by0, bx1, by0)
                    self.DrawLine(bx1, by0, bx1, by1)
                    self.DrawLine(bx1, by1, bx0, by1)
                    self.DrawLine(bx0, by1, bx0, by0)
                    self.DrawSetPen(c4d.Vector(0.34, 0.61, 0.84))
                    self.DrawRectangle(bx0, by0, bx0 + 3, by1)
                    self.DrawSetTextCol(c4d.Vector(0.57, 0.70, 0.84), c4d.COLOR_TRANS)
                    self.DrawText(blk.get("lang") or "CODE", bx0 + code_pad_x, by0 + 3)

                    btn_h = max(15, hdr_h - 4)
                    btn_y0 = by0 + 2
                    btn_y1 = btn_y0 + btn_h
                    cc_lbl = "Copy"
                    cc_w = max(36, self.DrawGetTextWidth(cc_lbl) + 12)
                    cc_x1 = bx1 - 6
                    cc_x0 = cc_x1 - cc_w
                    blk["copy_rect"] = (cc_x0, btn_y0, cc_x1, btn_y1)
                    self.DrawSetPen(c4d.Vector(0.19, 0.21, 0.25))
                    self.DrawRectangle(cc_x0, btn_y0, cc_x1, btn_y1)
                    self.DrawSetTextCol(c4d.Vector(0.84, 0.87, 0.92), c4d.COLOR_TRANS)
                    self.DrawText(cc_lbl, cc_x0 + 6, btn_y0 + 1)

                    lang_up = (blk.get("lang") or "CODE").upper()
                    if lang_up in ("PYTHON", "PY", "CODE"):
                        rn_lbl = "Run"
                        rn_w = max(36, self.DrawGetTextWidth(rn_lbl) + 14)
                        rn_x1 = cc_x0 - 6
                        rn_x0 = rn_x1 - rn_w
                        blk["run_rect"] = (rn_x0, btn_y0, rn_x1, btn_y1)
                        self.DrawSetPen(c4d.Vector(0.15, 0.38, 0.26))
                        self.DrawRectangle(rn_x0, btn_y0, rn_x1, btn_y1)
                        self.DrawSetTextCol(c4d.Vector(0.91, 0.98, 0.94), c4d.COLOR_TRANS)
                        self.DrawText(rn_lbl, rn_x0 + 7, btn_y0 + 1)
                    else:
                        blk["run_rect"] = None

                    code_y = by0 + hdr_h + code_pad_y
                    for li_off, ln in enumerate(blk["lines"]):
                        g_li = l_start + li_off
                        if sel_range and sel_range[0][0] <= g_li <= sel_range[1][0]:
                            c0 = sel_range[0][1] if g_li == sel_range[0][0] else 0
                            c1 = sel_range[1][1] if g_li == sel_range[1][0] else len(ln)
                            px0 = self.DrawGetTextWidth(ln[:c0]) if c0 > 0 else 0
                            px1 = self.DrawGetTextWidth(ln[:c1]) if c1 > 0 else (px0 + 6 if not ln else px0)
                            if px1 > px0:
                                self.DrawSetPen(c4d.Vector(0.20, 0.42, 0.69))
                                self.DrawRectangle(
                                    bx0 + code_pad_x + px0,
                                    code_y - 1,
                                    bx0 + code_pad_x + px1,
                                    code_y + lh - 1,
                                )
                        if ln:
                            self.DrawSetTextCol(c4d.Vector(0.84, 0.89, 0.95), c4d.COLOR_TRANS)
                            self.DrawText(ln, bx0 + code_pad_x, code_y)
                        code_y += lh
                else:
                    ty = by0
                    for li_off, ln in enumerate(blk["lines"]):
                        g_li = l_start + li_off
                        if sel_range and sel_range[0][0] <= g_li <= sel_range[1][0]:
                            c0 = sel_range[0][1] if g_li == sel_range[0][0] else 0
                            c1 = sel_range[1][1] if g_li == sel_range[1][0] else len(ln)
                            px0 = self.DrawGetTextWidth(ln[:c0]) if c0 > 0 else 0
                            px1 = self.DrawGetTextWidth(ln[:c1]) if c1 > 0 else (px0 + 6 if not ln else px0)
                            if px1 > px0:
                                self.DrawSetPen(c4d.Vector(0.20, 0.42, 0.69))
                                self.DrawRectangle(
                                    rx0 + pad_x + px0,
                                    ty - 1,
                                    rx0 + pad_x + px1,
                                    ty + lh - 1,
                                )
                        if ln:
                            self.DrawSetTextCol(c4d.Vector(0.93, 0.94, 0.96), c4d.COLOR_TRANS)
                            self.DrawText(ln, rx0 + pad_x, ty)
                        ty += lh

    def InputEvent(self, msg):
        dev = msg.GetInt32(c4d.BFM_INPUT_DEVICE)
        if dev == c4d.BFM_INPUT_KEYBOARD:
            ch = msg.GetInt32(c4d.BFM_INPUT_CHANNEL)
            qual = msg.GetInt32(c4d.BFM_INPUT_QUALIFIER)
            if (qual & c4d.QCTRL) and ch in (ord("C"), ord("c")):
                if self.copy_selection():
                    return True
            return False

        if dev != c4d.BFM_INPUT_MOUSE:
            return False

        mx = msg.GetInt32(c4d.BFM_INPUT_X)
        my = msg.GetInt32(c4d.BFM_INPUT_Y)
        try:
            g2l = self.Global2Local()
            if isinstance(g2l, dict):
                mx += int(g2l.get("x", 0))
                my += int(g2l.get("y", 0))
        except Exception:
            pass
        ch = msg.GetInt32(c4d.BFM_INPUT_CHANNEL)
        is_left = (ch == getattr(c4d, "BFM_INPUT_MOUSELEFT", 1))
        is_right = (ch == getattr(c4d, "BFM_INPUT_MOUSERIGHT", 2))
        is_dbl = bool(msg.GetBool(getattr(c4d, "BFM_INPUT_DOUBLECLICK", 1768317548)))

        for card in self._cards:
            if not (card["y0"] <= my <= card["y1"]):
                continue
            if is_left:
                for blk in card.get("blocks") or []:
                    if blk.get("kind") != "code":
                        continue
                    rr = blk.get("run_rect")
                    if rr and (rr[0] <= mx <= rr[2]) and (rr[1] <= my <= rr[3]):
                        if self._on_run_code and blk.get("raw_code"):
                            self._on_run_code(blk["raw_code"])
                        return True
                    bcr = blk.get("copy_rect")
                    if bcr and (bcr[0] <= mx <= bcr[2]) and (bcr[1] <= my <= bcr[3]):
                        try:
                            c4d.CopyStringToClipboard(blk.get("raw_code", ""))
                            if self._on_status:
                                self._on_status("Copied code block to clipboard")
                        except Exception:
                            pass
                        return True
            cr = card.get("copy_rect")
            if is_left and cr and (cr[0] <= mx <= cr[2]) and (cr[1] <= my <= cr[3]):
                try:
                    c4d.CopyStringToClipboard(card.get("display_text", ""))
                    if self._on_status:
                        self._on_status("Copied message to clipboard")
                except Exception:
                    pass
                return True
            if is_right:
                if self.has_selection():
                    self.copy_selection()
                    return True
                role_lbl = "You" if card.get("role") == "user" else "CinePal"
                dlg = MessageInspectDialog(role_lbl, card.get("display_text", ""))
                dlg.Open(c4d.DLG_TYPE_MODAL_RESIZEABLE, defaultw=500, defaulth=340)
                return True
            if is_left and is_dbl:
                pos = self._hit_test_pos(mx, my)
                if pos is not None:
                    li, ci = pos
                    txt = self._vis_lines[li]["text"]
                    if txt:
                        s = min(ci, len(txt) - 1)
                        while s > 0 and (txt[s - 1].isalnum() or txt[s - 1] in "_.-"):
                            s -= 1
                        e = min(ci, len(txt))
                        while e < len(txt) and (txt[e].isalnum() or txt[e] in "_.-"):
                            e += 1
                        if e > s:
                            self._sel_start = (li, s)
                            self._sel_end = (li, e)
                            self.Redraw()
                            if self._on_status:
                                self._on_status("Word selected — Ctrl+C or right-click to copy")
                            return True
                role_lbl = "You" if card.get("role") == "user" else "CinePal"
                dlg = MessageInspectDialog(role_lbl, card.get("display_text", ""))
                dlg.Open(c4d.DLG_TYPE_MODAL_RESIZEABLE, defaultw=500, defaulth=340)
                return True
            if is_left:
                start_pos = self._hit_test_pos(mx, my)
                if start_pos is None:
                    self.clear_selection()
                    return False
                self._sel_start = start_pos
                self._sel_end = start_pos
                cur_x = float(mx)
                cur_y = float(my)
                try:
                    self.MouseDragStart(
                        c4d.KEY_MLEFT,
                        cur_x,
                        cur_y,
                        getattr(c4d, "MOUSEDRAGFLAGS_DONTHIDEMOUSE", 0),
                    )
                    cont_code = getattr(c4d, "MOUSEDRAGRESULT_CONTINUE", 2)
                    while True:
                        res, dx, dy, _channels = self.MouseDrag()
                        if res != cont_code:
                            break
                        if dx != 0 or dy != 0:
                            # C4D GeUserArea.MouseDrag() returns inverted deltas (old - new)
                            cur_x -= dx
                            cur_y -= dy
                            new_end = self._hit_test_pos(cur_x, cur_y)
                            if new_end is not None and new_end != self._sel_end:
                                self._sel_end = new_end
                                self.Redraw()
                    self.MouseDragEnd()
                except Exception:
                    pass
                if self.has_selection():
                    self.Redraw()
                    if self._on_status:
                        self._on_status("Text selected — press Ctrl+C or right-click to copy")
                else:
                    self.clear_selection()
                return True
            break
        if is_left:
            self.clear_selection()
        return False


class SettingsDialog(c4d.gui.GeDialog):
    """Modal configuration dialog for AI provider credentials, quotas, and chat preferences."""

    def __init__(self, cfg, cached_meter=None):
        super().__init__()
        self.cfg = cfg
        self._cached_meter = dict(cached_meter) if isinstance(cached_meter, dict) else {}
        self.updated_meter = None
        self.saved = False
        self._provider_keys = [p[0] for p in config.PROVIDERS]
        self._image_provider_keys = [p[0] for p in config.IMAGE_PROVIDERS]
        self._all_chat_models = []
        self._all_vision_models = []
        self._all_image_models = []
        self._fetched_chat_models = []
        self._fetched_vision_models = []
        self._fetched_image_models = []
        self._real_api_key = ""
        self._masked_display = ""
        self._real_image_api_key = ""
        self._masked_image_display = ""
        self._last_img_eff_prov = ""
        self._gem_bar = QuotaBarArea(min_w=340)
        self._tp_bar = QuotaBarArea(min_w=340)

    def CreateLayout(self):
        self.SetTitle(f"CinePal Settings (v{__version__})")

        if self.GroupBegin(2000, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, cols=1, rows=0):
            self.GroupBorderSpace(10, 10, 10, 10)

            if self.GroupBegin(2010, c4d.BFH_SCALEFIT, cols=2, rows=0, title="AI Provider & Multi-Model Routing"):
                self.GroupBorder(c4d.BORDER_GROUP_IN)
                self.GroupBorderSpace(8, 8, 8, 8)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Provider:")
                self.AddComboBox(ID_SET_PROVIDER, c4d.BFH_SCALEFIT)
                for idx, (_key, label) in enumerate(config.PROVIDERS):
                    self.AddChild(ID_SET_PROVIDER, idx, label)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Base URL / CLI Path:")
                self.AddEditText(ID_SET_BASE_URL, c4d.BFH_SCALEFIT)

                self.AddStaticText(0, c4d.BFH_LEFT, name="API Key:")
                pw_flag = getattr(c4d, "EDITTEXT_PASSWORD", 0)
                self.AddEditText(ID_SET_API_KEY, c4d.BFH_SCALEFIT, editflags=pw_flag)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Balance / Quota:")
                if self.GroupBegin(ID_SET_CREDITS_GRP, c4d.BFH_SCALEFIT, cols=2, rows=0):
                    self.AddStaticText(ID_SET_CREDITS_LBL, c4d.BFH_SCALEFIT, name="—")
                    self.AddButton(ID_SET_CREDITS_BTN, c4d.BFH_RIGHT, initw=75, name="Refresh")
                    self.GroupEnd()

                self.AddStaticText(0, c4d.BFH_LEFT, name="Gemini Quota:")
                self.AddUserArea(ID_SET_AGY_GEM_BAR, c4d.BFH_SCALEFIT, initw=340, inith=20)
                self.AttachUserArea(self._gem_bar, ID_SET_AGY_GEM_BAR)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Claude/GPT Quota:")
                self.AddUserArea(ID_SET_AGY_3P_BAR, c4d.BFH_SCALEFIT, initw=340, inith=20)
                self.AttachUserArea(self._tp_bar, ID_SET_AGY_3P_BAR)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Filter Models:")
                if self.GroupBegin(2029, c4d.BFH_SCALEFIT, cols=2, rows=0):
                    self.AddEditText(ID_SET_MODEL_FILTER, c4d.BFH_SCALEFIT)
                    self.AddButton(ID_SET_MODEL_FILTER_CLR, c4d.BFH_RIGHT, initw=56, name="Clear")
                    self.GroupEnd()

                self.AddStaticText(0, c4d.BFH_LEFT, name="Chat Model:")
                if self.GroupBegin(ID_SET_MODEL_CHAT_GRP, c4d.BFH_SCALEFIT, cols=2, rows=0):
                    self.AddEditText(ID_SET_MODEL, c4d.BFH_SCALEFIT, initw=185)
                    self.AddComboBox(ID_SET_MODEL_PICKER, c4d.BFH_SCALEFIT, initw=165)
                    self.GroupEnd()

                self.AddStaticText(0, c4d.BFH_LEFT, name="Vision Model:")
                if self.GroupBegin(ID_SET_MODEL_VISION_GRP, c4d.BFH_SCALEFIT, cols=2, rows=0):
                    self.AddEditText(ID_SET_VISION_MODEL, c4d.BFH_SCALEFIT, initw=185)
                    self.AddComboBox(ID_SET_VISION_PICKER, c4d.BFH_SCALEFIT, initw=165)
                    self.GroupEnd()

                self.AddStaticText(0, c4d.BFH_LEFT, name="Script / Code Model:")
                if self.GroupBegin(ID_SET_MODEL_CODE_GRP, c4d.BFH_SCALEFIT, cols=2, rows=0):
                    self.AddEditText(ID_SET_CODE_MODEL, c4d.BFH_SCALEFIT, initw=185)
                    self.AddComboBox(ID_SET_CODE_PICKER, c4d.BFH_SCALEFIT, initw=165)
                    self.GroupEnd()

                self.AddStaticText(0, c4d.BFH_LEFT, name="")
                self.AddButton(ID_SET_TEST_BTN, c4d.BFH_LEFT, name="Test Connection & Fetch Models")
                self.GroupEnd()

            if self.GroupBegin(2018, c4d.BFH_SCALEFIT, cols=2, rows=0, title="Image Generator (AI Materials)"):
                self.GroupBorder(c4d.BORDER_GROUP_IN)
                self.GroupBorderSpace(8, 8, 8, 8)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Image Generator:")
                self.AddComboBox(ID_SET_IMAGE_PROVIDER, c4d.BFH_SCALEFIT)
                for idx, (_key, label) in enumerate(config.IMAGE_PROVIDERS):
                    self.AddChild(ID_SET_IMAGE_PROVIDER, idx, label)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Image API Key:")
                self.AddEditText(ID_SET_IMAGE_API_KEY, c4d.BFH_SCALEFIT, editflags=pw_flag)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Image Gen Model:")
                if self.GroupBegin(ID_SET_MODEL_IMAGE_GRP, c4d.BFH_SCALEFIT, cols=3, rows=0):
                    self.AddEditText(ID_SET_IMAGE_MODEL, c4d.BFH_SCALEFIT, initw=175)
                    self.AddComboBox(ID_SET_IMAGE_PICKER, c4d.BFH_SCALEFIT, initw=140)
                    self.AddButton(ID_SET_IMAGE_FETCH_BTN, c4d.BFH_RIGHT, initw=58, name="Fetch")
                    self.GroupEnd()
                self.GroupEnd()

            if self.GroupBegin(2019, c4d.BFH_SCALEFIT, cols=2, rows=0):
                self.GroupBorderSpace(4, 2, 4, 2)
                self.AddStaticText(0, c4d.BFH_LEFT, name="Status:")
                self.AddStaticText(ID_SET_TEST_STATUS, c4d.BFH_SCALEFIT, name="Ready")
                self.GroupEnd()

            if self.GroupBegin(2020, c4d.BFH_SCALEFIT, cols=2, rows=0, title="Chat & Behavior"):
                self.GroupBorder(c4d.BORDER_GROUP_IN)
                self.GroupBorderSpace(8, 8, 8, 8)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Response Style:")
                self.AddComboBox(ID_SET_RESPONSE_STYLE, c4d.BFH_SCALEFIT)
                for idx, key in enumerate(STYLE_KEYS):
                    self.AddChild(ID_SET_RESPONSE_STYLE, idx, STYLE_LABELS[key])

                self.AddStaticText(0, c4d.BFH_LEFT, name="Chat Font Size:")
                self.AddComboBox(ID_SET_FONT_SIZE, c4d.BFH_SCALEFIT)
                for idx, (_pt, lbl) in enumerate(FONT_SIZE_CHOICES):
                    self.AddChild(ID_SET_FONT_SIZE, idx, lbl)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Custom Instructions:")
                self.AddEditText(ID_SET_CUSTOM_INSTRUCTIONS, c4d.BFH_SCALEFIT)

                self.AddStaticText(0, c4d.BFH_LEFT, name="Chat Persona Tag:")
                self.AddEditText(ID_SET_PERSONA_TAG, c4d.BFH_SCALEFIT)
                self.GroupEnd()

            if self.GroupBegin(2049, c4d.BFH_RIGHT, cols=2, rows=0):
                self.AddButton(ID_SET_CANCEL, c4d.BFH_RIGHT, initw=90, name="Cancel")
                self.AddButton(ID_SET_SAVE, c4d.BFH_RIGHT, initw=110, name="Save Settings")
                self.GroupEnd()

            self.GroupEnd()
        return True

    def InitValues(self):
        cur_prov = str(self.cfg.get("provider") or "OPENROUTER").upper()
        prov_idx = self._provider_keys.index(cur_prov) if cur_prov in self._provider_keys else 0
        self.SetInt32(ID_SET_PROVIDER, prov_idx)

        cur_img_prov = str(self.cfg.get("image_provider") or "SAME").upper()
        img_prov_idx = self._image_provider_keys.index(cur_img_prov) if cur_img_prov in self._image_provider_keys else 0
        self.SetInt32(ID_SET_IMAGE_PROVIDER, img_prov_idx)

        self._load_provider_fields(cur_prov)
        self._load_image_provider_fields()

        cur_style = str(self.cfg.get("response_style") or "balanced").lower()
        style_idx = STYLE_KEYS.index(cur_style) if cur_style in STYLE_KEYS else 1
        self.SetInt32(ID_SET_RESPONSE_STYLE, style_idx)

        cur_font = int(self.cfg.get("chat_font_size", 14))
        if cur_font == 1:
            cur_font = 14
        font_pts = [p[0] for p in FONT_SIZE_CHOICES]
        font_idx = font_pts.index(cur_font) if cur_font in font_pts else 1
        self.SetInt32(ID_SET_FONT_SIZE, font_idx)

        self.SetString(ID_SET_CUSTOM_INSTRUCTIONS, str(self.cfg.get("custom_instructions") or ""))
        self.SetString(ID_SET_PERSONA_TAG, str(self.cfg.get("persona_tag") or ""))
        return True

    def _active_provider_key(self):
        idx = self.GetInt32(ID_SET_PROVIDER)
        if 0 <= idx < len(self._provider_keys):
            return self._provider_keys[idx]
        return "OPENROUTER"

    def _active_image_provider_key(self):
        idx = self.GetInt32(ID_SET_IMAGE_PROVIDER)
        if 0 <= idx < len(self._image_provider_keys):
            return self._image_provider_keys[idx]
        return "SAME"

    def _effective_image_provider_key(self):
        sel = self._active_image_provider_key()
        if sel == "SAME":
            return self._active_provider_key()
        return sel

    def _resolved_api_key(self):
        typed = self.GetString(ID_SET_API_KEY).strip()
        if not typed:
            return ""
        if typed == self._masked_display or _is_masked_placeholder(typed):
            return self._real_api_key
        return typed

    def _resolved_image_api_key(self):
        eff_prov = self._effective_image_provider_key()
        if eff_prov == self._active_provider_key():
            return self._resolved_api_key()
        typed = self.GetString(ID_SET_IMAGE_API_KEY).strip()
        if not typed or typed.startswith("("):
            return ""
        if typed == self._masked_image_display or _is_masked_placeholder(typed):
            return self._real_image_api_key
        return typed

    def _mask_main_api_key_field(self):
        typed = self.GetString(ID_SET_API_KEY).strip()
        if typed and typed != self._masked_display and not _is_masked_placeholder(typed):
            self._real_api_key = typed
            self._masked_display = _mask_api_key(typed)
            self.SetString(ID_SET_API_KEY, self._masked_display)

    def _mask_image_api_key_field(self):
        eff_prov = self._effective_image_provider_key()
        if eff_prov == self._active_provider_key():
            self._mask_main_api_key_field()
            return
        typed = self.GetString(ID_SET_IMAGE_API_KEY).strip()
        if typed and not typed.startswith("(") and typed != self._masked_image_display and not _is_masked_placeholder(typed):
            self._real_image_api_key = typed
            self._masked_image_display = _mask_api_key(typed)
            self.SetString(ID_SET_IMAGE_API_KEY, self._masked_image_display)

    def _stash_current_provider_fields(self, prov_key):
        providers = self.cfg.setdefault("providers", {})
        entry = providers.setdefault(prov_key, {})
        entry["base_url"] = self.GetString(ID_SET_BASE_URL).strip()
        entry["api_key"] = self._resolved_api_key()
        chat_m = self.GetString(ID_SET_MODEL).strip()
        entry["chat_model"] = chat_m
        entry["model"] = chat_m
        entry["vision_model"] = self.GetString(ID_SET_VISION_MODEL).strip()
        entry["code_model"] = self.GetString(ID_SET_CODE_MODEL).strip()

    def _stash_image_provider_fields(self, eff_prov=None):
        target = eff_prov or self._last_img_eff_prov
        if not target:
            return
        providers = self.cfg.setdefault("providers", {})
        entry = providers.setdefault(target, {})
        entry["image_model"] = self.GetString(ID_SET_IMAGE_MODEL).strip()
        # Only overwrite api_key when editing a separate API-key provider
        if target != self._active_provider_key() and not api_client.is_cli_provider(target) and target != "OLLAMA":
            typed = self.GetString(ID_SET_IMAGE_API_KEY).strip()
            if not typed.startswith("("):
                if not typed:
                    entry["api_key"] = ""
                elif typed == self._masked_image_display or _is_masked_placeholder(typed):
                    entry["api_key"] = self._real_image_api_key
                else:
                    entry["api_key"] = typed

    def _load_image_provider_fields(self, fetched_models=None):
        main_prov = self._active_provider_key()
        eff_prov = self._effective_image_provider_key()
        providers = self.cfg.get("providers") or {}
        entry = providers.get(eff_prov) or config.PROVIDER_DEFAULTS.get(eff_prov) or {}
        models = config.get_provider_models(self.cfg, eff_prov)
        img_model = models["image"]

        is_cli = api_client.is_cli_provider(eff_prov)
        same_as_main = (eff_prov == main_prov)
        needs_separate_key = (not same_as_main) and (not is_cli) and (eff_prov != "OLLAMA")

        self.Enable(ID_SET_IMAGE_API_KEY, needs_separate_key)
        if needs_separate_key:
            self._real_image_api_key = str(entry.get("api_key") or "")
            self._masked_image_display = _mask_api_key(self._real_image_api_key)
            self.SetString(ID_SET_IMAGE_API_KEY, self._masked_image_display)
        elif is_cli:
            self._real_image_api_key = ""
            self._masked_image_display = ""
            self.SetString(ID_SET_IMAGE_API_KEY, "(CLI subscription — no API key needed)")
        elif same_as_main:
            self._real_image_api_key = ""
            self._masked_image_display = ""
            self.SetString(ID_SET_IMAGE_API_KEY, "(Uses main provider API key)")
        else:
            self._real_image_api_key = ""
            self._masked_image_display = ""
            self.SetString(ID_SET_IMAGE_API_KEY, "")

        self.SetString(ID_SET_IMAGE_MODEL, str(img_model))
        if fetched_models is not None:
            img_list = list(fetched_models)
        elif eff_prov == "ANTIGRAVITY_CLI":
            img_list = ["antigravity-image-generator"]
        elif eff_prov == "CODEX_CLI":
            img_list = ["codex-image-generator"]
        else:
            img_list = []
        self._all_image_models = img_list
        query = self.GetString(ID_SET_MODEL_FILTER).strip()
        self._fetched_image_models = self._filter_models(self._all_image_models, query)
        empty_lbl = f"(No match for '{query}')" if (query and self._all_image_models) else "(Click Test & Fetch)"
        self._populate_role_picker(
            ID_SET_IMAGE_PICKER,
            self._fetched_image_models,
            img_model,
            allow_same_as_chat=False,
            empty_label=empty_lbl,
        )
        self._last_img_eff_prov = eff_prov

    @staticmethod
    def _filter_models(models, query):
        items = list(models or [])
        q = (query or "").strip().lower()
        if not q:
            return items
        tokens = [tok for tok in q.split() if tok]
        if not tokens:
            return items
        return [m for m in items if all(tok in m.lower() for tok in tokens)]

    def _populate_role_picker(
        self,
        combo_id,
        models,
        current_model="",
        allow_same_as_chat=False,
        empty_label="(Click Test & Fetch)",
    ):
        self.FreeChildren(combo_id)
        items = list(models or [])
        if allow_same_as_chat:
            self.AddChild(combo_id, 0, "(Same as Chat)")
            sel_idx = 0
            for idx, mid in enumerate(items, start=1):
                self.AddChild(combo_id, idx, mid)
                if current_model and mid == current_model:
                    sel_idx = idx
            self.SetInt32(combo_id, sel_idx)
            return
        if not items:
            self.AddChild(combo_id, 0, empty_label)
            self.SetInt32(combo_id, 0)
            return
        sel_idx = 0
        for idx, mid in enumerate(items):
            self.AddChild(combo_id, idx, mid)
            if mid == current_model:
                sel_idx = idx
        self.SetInt32(combo_id, sel_idx)

    def _apply_model_filter(
        self,
        cur_chat=None,
        cur_vision=None,
        cur_code=None,
        cur_image=None,
        update_status=False,
    ):
        query = self.GetString(ID_SET_MODEL_FILTER).strip()
        if cur_chat is None:
            cur_chat = self.GetString(ID_SET_MODEL).strip()
        if cur_vision is None:
            cur_vision = self.GetString(ID_SET_VISION_MODEL).strip()
        if cur_code is None:
            cur_code = self.GetString(ID_SET_CODE_MODEL).strip()
        if cur_image is None:
            cur_image = self.GetString(ID_SET_IMAGE_MODEL).strip()

        self._fetched_chat_models = self._filter_models(self._all_chat_models, query)
        self._fetched_vision_models = self._filter_models(self._all_vision_models, query)
        self._fetched_image_models = self._filter_models(self._all_image_models, query)

        chat_empty = f"(No match for '{query}')" if (query and self._all_chat_models) else "(Click Test & Fetch)"
        img_empty = f"(No match for '{query}')" if (query and self._all_image_models) else "(Click Test & Fetch)"

        self._populate_role_picker(
            ID_SET_MODEL_PICKER,
            self._fetched_chat_models,
            cur_chat,
            allow_same_as_chat=False,
            empty_label=chat_empty,
        )
        self._populate_role_picker(
            ID_SET_VISION_PICKER,
            self._fetched_vision_models,
            cur_vision,
            allow_same_as_chat=True,
        )
        self._populate_role_picker(
            ID_SET_CODE_PICKER,
            self._fetched_chat_models,
            cur_code,
            allow_same_as_chat=True,
        )
        self._populate_role_picker(
            ID_SET_IMAGE_PICKER,
            self._fetched_image_models,
            cur_image,
            allow_same_as_chat=False,
            empty_label=img_empty,
        )

        if update_status and (self._all_chat_models or self._all_image_models):
            if query:
                self.SetString(
                    ID_SET_TEST_STATUS,
                    f"Filter '{query}': {len(self._fetched_chat_models)}/{len(self._all_chat_models)} chat, "
                    f"{len(self._fetched_vision_models)}/{len(self._all_vision_models)} vision, "
                    f"{len(self._fetched_image_models)}/{len(self._all_image_models)} image",
                )
            else:
                self.SetString(
                    ID_SET_TEST_STATUS,
                    f"Showing all {len(self._all_chat_models)} chat, "
                    f"{len(self._all_vision_models)} vision, "
                    f"{len(self._all_image_models)} image models",
                )

    def _populate_all_model_pickers(
        self,
        chat_models,
        vision_models=None,
        cur_chat="",
        cur_vision="",
        cur_code="",
        image_models=None,
        cur_image="",
    ):
        self._all_chat_models = list(chat_models or [])
        self._all_vision_models = list(vision_models or chat_models or [])
        if image_models is not None:
            self._all_image_models = list(image_models)
        self._apply_model_filter(
            cur_chat=cur_chat,
            cur_vision=cur_vision,
            cur_code=cur_code,
            cur_image=cur_image,
            update_status=False,
        )

    def _refresh_quota_or_credits(self):
        prov_key = self._active_provider_key()
        if prov_key == "OPENROUTER":
            self._gem_bar.clear_values("Antigravity only")
            self._tp_bar.clear_values("Antigravity only")
            base_url = self.GetString(ID_SET_BASE_URL).strip() or config.PROVIDER_DEFAULTS["OPENROUTER"]["base_url"]
            self._mask_main_api_key_field()
            api_key = self._resolved_api_key()
            if not api_key:
                self.SetString(ID_SET_CREDITS_LBL, "Enter API key first")
                return
            self.SetString(ID_SET_CREDITS_LBL, "Checking OpenRouter credits...")
            ok, summary, info = api_client.fetch_openrouter_credits(base_url, api_key, timeout=10)
            self.SetString(ID_SET_CREDITS_LBL, summary if ok else f"Unavailable ({summary[:45]})")
            if ok:
                frac = 1.0
                if isinstance(info, dict):
                    tot = info.get("total_credits")
                    rem = info.get("remaining")
                    if isinstance(tot, (int, float)) and tot > 0 and isinstance(rem, (int, float)):
                        frac = max(0.0, min(1.0, rem / tot))
                self.updated_meter = {
                    "kind": "openrouter",
                    "provider": "OPENROUTER",
                    "summary": summary,
                    "frac": frac,
                }
                self._cached_meter = self.updated_meter
            return

        if prov_key == "ANTIGRAVITY_CLI":
            custom_path = self.GetString(ID_SET_BASE_URL).strip()
            self.SetString(ID_SET_CREDITS_LBL, "Checking Antigravity quota...")
            ok, summary, details = api_client.fetch_antigravity_usage(custom_path, timeout=20)
            if ok and isinstance(details, dict):
                self.SetString(ID_SET_CREDITS_LBL, "Antigravity quota updated")
                self.updated_meter = {
                    "kind": "antigravity",
                    "provider": "ANTIGRAVITY_CLI",
                    "details": details,
                }
                self._cached_meter = self.updated_meter
                self._gem_bar.set_values(
                    details.get("gemini_5h", -1.0),
                    details.get("gemini_5h_reset", ""),
                    details.get("gemini_weekly", -1.0),
                    details.get("gemini_weekly_reset", ""),
                )
                self._tp_bar.set_values(
                    details.get("thirdparty_5h", -1.0),
                    details.get("thirdparty_5h_reset", ""),
                    details.get("thirdparty_weekly", -1.0),
                    details.get("thirdparty_weekly_reset", ""),
                )
            else:
                self.SetString(ID_SET_CREDITS_LBL, f"Quota error: {summary[:55]}")
                self._gem_bar.clear_values("—")
                self._tp_bar.clear_values("—")
            return

        self.SetString(ID_SET_CREDITS_LBL, "—")
        self._gem_bar.clear_values("—")
        self._tp_bar.clear_values("—")

    def _load_provider_fields(self, prov_key):
        providers = self.cfg.get("providers") or {}
        defaults = config.PROVIDER_DEFAULTS.get(prov_key, {"base_url": "", "model": ""})
        entry = providers.get(prov_key) or defaults
        base_url = entry.get("base_url") if entry.get("base_url") is not None else defaults["base_url"]
        api_key = entry.get("api_key") or ""
        models = config.get_provider_models(self.cfg, prov_key)
        chat_model = models["chat"]
        vision_model = models["vision"]
        code_model = models["code"]
        image_model = models["image"]

        self.SetString(ID_SET_BASE_URL, str(base_url))
        self._real_api_key = str(api_key or "")
        self._masked_display = _mask_api_key(self._real_api_key)
        self.SetString(ID_SET_API_KEY, self._masked_display)
        self.SetString(ID_SET_MODEL, str(chat_model))
        self.SetString(ID_SET_VISION_MODEL, str(vision_model))
        self.SetString(ID_SET_CODE_MODEL, str(code_model))
        self.SetString(ID_SET_IMAGE_MODEL, str(image_model))

        is_cli = api_client.is_cli_provider(prov_key)
        self.Enable(ID_SET_API_KEY, not is_cli and prov_key != "OLLAMA")
        supports_meter = prov_key in ("OPENROUTER", "ANTIGRAVITY_CLI")
        self.Enable(ID_SET_CREDITS_BTN, supports_meter)

        if prov_key == "OPENROUTER":
            self._gem_bar.clear_values("Antigravity only")
            self._tp_bar.clear_values("Antigravity only")
            if self._cached_meter.get("kind") == "openrouter":
                self.SetString(ID_SET_CREDITS_LBL, self._cached_meter.get("summary") or "Ready")
            elif api_key:
                self.SetString(ID_SET_CREDITS_LBL, "Click Refresh to check credits")
            else:
                self.SetString(ID_SET_CREDITS_LBL, "Enter API key and click Refresh")
        elif prov_key == "ANTIGRAVITY_CLI":
            if self._cached_meter.get("kind") == "antigravity":
                details = self._cached_meter.get("details") or {}
                self.SetString(ID_SET_CREDITS_LBL, "Cached (click Refresh to update)")
                self._gem_bar.set_values(
                    details.get("gemini_5h", -1.0),
                    details.get("gemini_5h_reset", ""),
                    details.get("gemini_weekly", -1.0),
                    details.get("gemini_weekly_reset", ""),
                )
                self._tp_bar.set_values(
                    details.get("thirdparty_5h", -1.0),
                    details.get("thirdparty_5h_reset", ""),
                    details.get("thirdparty_weekly", -1.0),
                    details.get("thirdparty_weekly_reset", ""),
                )
            else:
                self.SetString(ID_SET_CREDITS_LBL, "Click Refresh to check quota")
                self._gem_bar.clear_values("—")
                self._tp_bar.clear_values("—")
        else:
            self.SetString(ID_SET_CREDITS_LBL, "—")
            self._gem_bar.clear_values("—")
            self._tp_bar.clear_values("—")

        self.SetString(ID_SET_MODEL_FILTER, "")
        if is_cli:
            cli_models = api_client.CLI_MODELS_CATALOG.get(prov_key, [])
            self._populate_all_model_pickers(
                cli_models,
                cli_models,
                chat_model,
                vision_model,
                code_model,
            )
        else:
            self._populate_all_model_pickers([], [], chat_model, vision_model, code_model)
        self.SetString(ID_SET_TEST_STATUS, "Ready")
        self._last_prov_key = prov_key

    def _fetch_image_models(self):
        eff_prov = self._effective_image_provider_key()
        providers = self.cfg.get("providers") or {}
        entry = providers.get(eff_prov) or config.PROVIDER_DEFAULTS.get(eff_prov) or {}
        defaults = config.PROVIDER_DEFAULTS.get(eff_prov, {"base_url": ""})
        if eff_prov == self._active_provider_key():
            base_url = self.GetString(ID_SET_BASE_URL).strip() or defaults["base_url"]
        else:
            base_url = str(entry.get("base_url") or defaults["base_url"])
        self._mask_image_api_key_field()
        api_key = self._resolved_image_api_key()
        self.SetString(ID_SET_TEST_STATUS, f"Fetching image models for {eff_prov}...")
        ok, status_msg, models_dict = api_client.test_connection(
            provider=eff_prov,
            base_url=base_url,
            api_key=api_key,
            timeout=15,
        )
        self.SetString(ID_SET_TEST_STATUS, status_msg[:110])
        image_models = (models_dict or {}).get("image") or []
        if ok and image_models:
            cur_img = self.GetString(ID_SET_IMAGE_MODEL).strip()
            self._all_image_models = list(image_models)
            query = self.GetString(ID_SET_MODEL_FILTER).strip()
            self._fetched_image_models = self._filter_models(self._all_image_models, query)
            empty_lbl = f"(No match for '{query}')" if (query and self._all_image_models) else "(Click Test & Fetch)"
            self._populate_role_picker(
                ID_SET_IMAGE_PICKER,
                self._fetched_image_models,
                cur_img,
                allow_same_as_chat=False,
                empty_label=empty_lbl,
            )
            if not cur_img:
                self.SetString(ID_SET_IMAGE_MODEL, image_models[0])

    def Command(self, cid, msg):
        if cid == ID_SET_API_KEY:
            lost_focus = getattr(c4d, "BFM_ACTION_LOSTFOCUS", None)
            if lost_focus is not None and msg.GetBool(lost_focus):
                self._mask_main_api_key_field()
            return True

        if cid == ID_SET_IMAGE_API_KEY:
            lost_focus = getattr(c4d, "BFM_ACTION_LOSTFOCUS", None)
            if lost_focus is not None and msg.GetBool(lost_focus):
                self._mask_image_api_key_field()
            return True

        if cid == ID_SET_PROVIDER:
            if hasattr(self, "_last_prov_key"):
                self._stash_current_provider_fields(self._last_prov_key)
            if self._last_img_eff_prov:
                self._stash_image_provider_fields(self._last_img_eff_prov)
            new_prov = self._active_provider_key()
            self._load_provider_fields(new_prov)
            self._load_image_provider_fields()
            return True

        if cid == ID_SET_IMAGE_PROVIDER:
            if self._last_img_eff_prov:
                self._stash_image_provider_fields(self._last_img_eff_prov)
            self._load_image_provider_fields()
            return True

        if cid == ID_SET_IMAGE_FETCH_BTN:
            self._fetch_image_models()
            return True

        if cid == ID_SET_CREDITS_BTN:
            self._refresh_quota_or_credits()
            return True

        if cid == ID_SET_MODEL_FILTER:
            self._apply_model_filter(update_status=True)
            return True

        if cid == ID_SET_MODEL_FILTER_CLR:
            self.SetString(ID_SET_MODEL_FILTER, "")
            self._apply_model_filter(update_status=True)
            return True

        if cid == ID_SET_MODEL_PICKER:
            idx = self.GetInt32(ID_SET_MODEL_PICKER)
            if 0 <= idx < len(self._fetched_chat_models):
                self.SetString(ID_SET_MODEL, self._fetched_chat_models[idx])
            return True

        if cid == ID_SET_VISION_PICKER:
            idx = self.GetInt32(ID_SET_VISION_PICKER)
            if idx == 0:
                self.SetString(ID_SET_VISION_MODEL, "")
            elif 1 <= idx <= len(self._fetched_vision_models):
                self.SetString(ID_SET_VISION_MODEL, self._fetched_vision_models[idx - 1])
            return True

        if cid == ID_SET_CODE_PICKER:
            idx = self.GetInt32(ID_SET_CODE_PICKER)
            if idx == 0:
                self.SetString(ID_SET_CODE_MODEL, "")
            elif 1 <= idx <= len(self._fetched_chat_models):
                self.SetString(ID_SET_CODE_MODEL, self._fetched_chat_models[idx - 1])
            return True

        if cid == ID_SET_IMAGE_PICKER:
            idx = self.GetInt32(ID_SET_IMAGE_PICKER)
            if 0 <= idx < len(self._fetched_image_models):
                self.SetString(ID_SET_IMAGE_MODEL, self._fetched_image_models[idx])
            return True

        if cid == ID_SET_TEST_BTN:
            prov_key = self._active_provider_key()
            base_url = self.GetString(ID_SET_BASE_URL).strip()
            self._mask_main_api_key_field()
            api_key = self._resolved_api_key()
            self.SetString(ID_SET_TEST_STATUS, "Testing connection...")
            ok, status_msg, models_dict = api_client.test_connection(
                provider=prov_key,
                base_url=base_url,
                api_key=api_key,
                timeout=15,
            )
            self.SetString(ID_SET_TEST_STATUS, status_msg[:110])
            chat_models = (models_dict or {}).get("chat") or []
            vision_models = (models_dict or {}).get("vision") or chat_models
            image_models = (models_dict or {}).get("image") or []
            if ok and (chat_models or image_models):
                cur_chat = self.GetString(ID_SET_MODEL).strip()
                cur_vis = self.GetString(ID_SET_VISION_MODEL).strip()
                cur_code = self.GetString(ID_SET_CODE_MODEL).strip()
                cur_img = self.GetString(ID_SET_IMAGE_MODEL).strip()
                self._populate_all_model_pickers(
                    chat_models,
                    vision_models,
                    cur_chat,
                    cur_vis,
                    cur_code,
                    image_models=(image_models if self._effective_image_provider_key() == prov_key else self._all_image_models),
                    cur_image=cur_img,
                )
                if not cur_chat and chat_models:
                    self.SetString(ID_SET_MODEL, chat_models[0])
                if self._effective_image_provider_key() == prov_key and not cur_img and image_models:
                    self.SetString(ID_SET_IMAGE_MODEL, image_models[0])
            if prov_key in ("OPENROUTER", "ANTIGRAVITY_CLI"):
                self._refresh_quota_or_credits()
            return True

        if cid == ID_SET_SAVE:
            prov_key = self._active_provider_key()
            self._stash_current_provider_fields(prov_key)
            self._stash_image_provider_fields(self._effective_image_provider_key())
            self.cfg["provider"] = prov_key
            self.cfg["image_provider"] = self._active_image_provider_key()
            style_idx = self.GetInt32(ID_SET_RESPONSE_STYLE)
            self.cfg["response_style"] = STYLE_KEYS[style_idx] if 0 <= style_idx < len(STYLE_KEYS) else "balanced"
            font_idx = self.GetInt32(ID_SET_FONT_SIZE)
            self.cfg["chat_font_size"] = FONT_SIZE_CHOICES[font_idx][0] if 0 <= font_idx < len(FONT_SIZE_CHOICES) else 14
            self.cfg["custom_instructions"] = self.GetString(ID_SET_CUSTOM_INSTRUCTIONS).strip()
            self.cfg["persona_tag"] = self.GetString(ID_SET_PERSONA_TAG).strip()
            config.save_config(self.cfg)
            self.saved = True
            self.Close()
            return True

        if cid == ID_SET_CANCEL:
            self.Close()
            return True

        return True


class ChatHistoryListArea(c4d.gui.GeUserArea):
    """Scrollable card list of locally saved CinePal conversations."""

    ROW_H = 54
    ROW_GAP = 4

    def __init__(self, active_chat_id="", on_select=None, on_open=None):
        super().__init__()
        self._active_chat_id = str(active_chat_id or "")
        self._on_select = on_select
        self._on_open = on_open
        self._items = []
        self._selected_idx = -1
        self._last_click_time = 0.0
        self._last_click_idx = -1

    def set_items(self, items, active_chat_id=None, select_id=None):
        if active_chat_id is not None:
            self._active_chat_id = str(active_chat_id or "")
        prev_id = select_id if select_id is not None else self.get_selected_id()
        self._items = list(items or [])
        self._selected_idx = 0 if self._items else -1
        if prev_id:
            for idx, entry in enumerate(self._items):
                if entry.get("id") == prev_id:
                    self._selected_idx = idx
                    break
        self.LayoutChanged()
        self.Redraw()

    def get_selected_entry(self):
        if 0 <= self._selected_idx < len(self._items):
            return self._items[self._selected_idx]
        return None

    def get_selected_id(self):
        entry = self.get_selected_entry()
        return str(entry.get("id") or "") if entry else ""

    def GetMinSize(self):
        count = max(1, len(self._items))
        total_h = max(220, count * (self.ROW_H + self.ROW_GAP) + 4)
        return 380, total_h

    def _fit_text(self, text, max_px):
        s = str(text or "")
        if max_px <= 12 or self.DrawGetTextWidth(s) <= max_px:
            return s
        while len(s) > 4 and self.DrawGetTextWidth(s + "…") > max_px:
            s = s[:-1]
        return s.rstrip() + "…"

    def DrawMsg(self, x1, y1, x2, y2, msg):
        self.OffScreenOn()
        w = max(self.GetWidth(), 100)
        h = max(self.GetHeight(), 100)
        self.DrawSetPen(c4d.Vector(0.13, 0.13, 0.14))
        self.DrawRectangle(0, 0, w, h)

        try:
            self.DrawSetFont(c4d.FONT_DEFAULT)
        except Exception:
            pass

        if not self._items:
            self.DrawSetTextCol(c4d.Vector(0.62, 0.65, 0.70), c4d.COLOR_TRANS)
            empty_txt = "No saved chats match."
            tw = self.DrawGetTextWidth(empty_txt)
            self.DrawText(empty_txt, max(12, (w - tw) // 2), 40)
            return

        y = 2
        for idx, entry in enumerate(self._items):
            is_sel = idx == self._selected_idx
            is_active = entry.get("id") == self._active_chat_id
            x0, y0, x1_r, y1_r = 2, y, w - 3, y + self.ROW_H

            if is_sel:
                bg = c4d.Vector(0.16, 0.25, 0.31)
                border = c4d.Vector(0.27, 0.86, 0.92)
            elif is_active:
                bg = c4d.Vector(0.17, 0.20, 0.23)
                border = c4d.Vector(0.32, 0.55, 0.62)
            else:
                bg = c4d.Vector(0.16, 0.16, 0.18)
                border = c4d.Vector(0.25, 0.25, 0.28)

            self.DrawSetPen(bg)
            self.DrawRectangle(x0, y0, x1_r, y1_r)
            self.DrawSetPen(border)
            self.DrawLine(x0, y0, x1_r, y0)
            self.DrawLine(x1_r, y0, x1_r, y1_r)
            self.DrawLine(x1_r, y1_r, x0, y1_r)
            self.DrawLine(x0, y1_r, x0, y0)

            ts_str = chat_history.format_timestamp_short(entry.get("updated_at", ""))
            ts_w = self.DrawGetTextWidth(ts_str) if ts_str else 0

            title = str(entry.get("title") or "Untitled")
            if is_active:
                title = f"[ACTIVE] {title}"
            max_title_w = max(60, (x1_r - x0) - ts_w - 24)
            title_fit = self._fit_text(title, max_title_w)

            self.DrawSetTextCol(c4d.Vector(0.95, 0.96, 0.98), c4d.COLOR_TRANS)
            self.DrawText(title_fit, x0 + 10, y0 + 8)

            if ts_str:
                self.DrawSetTextCol(c4d.Vector(0.55, 0.78, 0.86), c4d.COLOR_TRANS)
                self.DrawText(ts_str, x1_r - ts_w - 10, y0 + 8)

            cnt = int(entry.get("message_count") or 0)
            preview = str(entry.get("preview") or "").strip()
            sub = f"{cnt} msg{'s' if cnt != 1 else ''}"
            if preview:
                sub += f" · {preview}"
            sub_fit = self._fit_text(sub, max(60, (x1_r - x0) - 20))
            self.DrawSetTextCol(c4d.Vector(0.64, 0.67, 0.72), c4d.COLOR_TRANS)
            self.DrawText(sub_fit, x0 + 10, y0 + 29)

            y += self.ROW_H + self.ROW_GAP

    def InputEvent(self, msg):
        if msg.GetId() != c4d.BFM_INPUT:
            return False
        if msg.GetInt32(c4d.BFM_INPUT_DEVICE) != c4d.BFM_INPUT_MOUSE:
            return False
        if msg.GetInt32(c4d.BFM_INPUT_CHANNEL) != c4d.BFM_INPUT_MOUSELEFT:
            return False

        pos = self.Global2Local()
        my = int(msg.GetInt32(c4d.BFM_INPUT_Y)) + int(pos.get("y", 0))
        row_step = self.ROW_H + self.ROW_GAP
        idx = (my - 2) // row_step
        if not (0 <= idx < len(self._items)):
            return True

        now = time.monotonic()
        is_dbl = bool(msg.GetInt32(c4d.BFM_INPUT_DOUBLECLICK)) or (
            idx == self._last_click_idx and (now - self._last_click_time) < 0.35
        )
        self._last_click_time = now
        self._last_click_idx = idx

        self._selected_idx = idx
        self.Redraw()
        if self._on_select:
            self._on_select(self.get_selected_entry())
        if is_dbl and self._on_open:
            self._on_open(self.get_selected_id())
        return True


class ChatHistoryDialog(c4d.gui.GeDialog):
    """Modal local chat history browser with search, open, rename, delete, and + New Chat."""

    def __init__(self, active_chat_id=""):
        super().__init__()
        self.active_chat_id = str(active_chat_id or "")
        self.selected_chat_id = ""
        self.start_new_chat = False
        self.deleted_active_chat = False
        self._list_ua = ChatHistoryListArea(
            active_chat_id=self.active_chat_id,
            on_select=lambda _entry: self._update_buttons(),
            on_open=self._open_by_id,
        )

    def CreateLayout(self):
        self.SetTitle("CinePal — Chat History")
        if self.GroupBegin(ID_HIST_ROOT, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, cols=1, rows=0):
            self.GroupBorderSpace(10, 10, 10, 10)

            if self.GroupBegin(6020, c4d.BFH_SCALEFIT, cols=2, rows=0):
                self.AddEditText(ID_HIST_SEARCH, c4d.BFH_SCALEFIT)
                self.AddButton(ID_HIST_BTN_CLEAR_SEARCH, c4d.BFH_RIGHT, initw=64, name="Clear")
                self.GroupEnd()

            scroll_flags = getattr(c4d, "SCROLLGROUP_VERT", 1) | getattr(c4d, "SCROLLGROUP_AUTOVERT", 0)
            if self.ScrollGroupBegin(ID_HIST_SCROLL, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, scroll_flags, initw=0, inith=280):
                self.AddUserArea(ID_HIST_LIST_UA, c4d.BFH_SCALEFIT | c4d.BFV_TOP, initw=380, inith=260)
                self.AttachUserArea(self._list_ua, ID_HIST_LIST_UA)
                self.GroupEnd()

            self.AddStaticText(ID_HIST_STATUS, c4d.BFH_SCALEFIT, name="")

            if self.GroupBegin(6021, c4d.BFH_SCALEFIT, cols=5, rows=0):
                self.AddButton(ID_HIST_BTN_NEW, c4d.BFH_LEFT, initw=92, name="+ New Chat")
                self.AddButton(ID_HIST_BTN_OPEN, c4d.BFH_SCALEFIT, name="Open")
                self.AddButton(ID_HIST_BTN_RENAME, c4d.BFH_RIGHT, initw=76, name="Rename")
                self.AddButton(ID_HIST_BTN_DELETE, c4d.BFH_RIGHT, initw=72, name="Delete")
                self.AddButton(ID_HIST_BTN_CLOSE, c4d.BFH_RIGHT, initw=70, name="Close")
                self.GroupEnd()

            self.GroupEnd()
        return True

    def InitValues(self):
        self.SetString(ID_HIST_SEARCH, "")
        self._refresh_list(select_id=self.active_chat_id)
        return True

    def _refresh_list(self, select_id=None):
        query = self.GetString(ID_HIST_SEARCH).strip()
        items = chat_history.list_chats(query=query)
        self._list_ua.set_items(items, active_chat_id=self.active_chat_id, select_id=select_id)
        self.LayoutChanged(ID_HIST_SCROLL)
        folder = chat_history.get_chats_dir()
        self.SetString(ID_HIST_STATUS, f"{len(items)} chat(s) · {folder}")
        self._update_buttons()

    def _update_buttons(self):
        has_sel = self._list_ua.get_selected_entry() is not None
        self.Enable(ID_HIST_BTN_OPEN, has_sel)
        self.Enable(ID_HIST_BTN_RENAME, has_sel)
        self.Enable(ID_HIST_BTN_DELETE, has_sel)

    def _open_by_id(self, chat_id):
        if chat_id:
            self.selected_chat_id = chat_id
            self.Close()

    def Command(self, cid, msg):
        if cid == ID_HIST_SEARCH:
            self._refresh_list()
            return True
        if cid == ID_HIST_BTN_CLEAR_SEARCH:
            self.SetString(ID_HIST_SEARCH, "")
            self._refresh_list()
            return True
        if cid == ID_HIST_BTN_NEW:
            self.start_new_chat = True
            self.Close()
            return True
        if cid == ID_HIST_BTN_OPEN:
            self._open_by_id(self._list_ua.get_selected_id())
            return True
        if cid == ID_HIST_BTN_RENAME:
            entry = self._list_ua.get_selected_entry()
            if entry:
                new_title = c4d.gui.InputDialog("Rename chat:", entry.get("title") or "")
                if new_title and new_title.strip():
                    chat_history.rename_chat(entry["id"], new_title.strip())
                    self._refresh_list(select_id=entry["id"])
            return True
        if cid == ID_HIST_BTN_DELETE:
            entry = self._list_ua.get_selected_entry()
            if entry:
                title = entry.get("title") or "this chat"
                if c4d.gui.QuestionDialog(f'Delete saved chat "{title}"?'):
                    if chat_history.delete_chat(entry["id"]):
                        if entry["id"] == self.active_chat_id:
                            self.deleted_active_chat = True
                        self._refresh_list(select_id="")
            return True
        if cid == ID_HIST_BTN_CLOSE:
            self.Close()
            return True
        return True


class CinePalDialog(c4d.gui.GeDialog):
    """Main dockable CinePal AI Assistant & Material Generator panel."""

    def __init__(self):
        super().__init__()
        self.cfg = config.load_config()
        self._active_chat = chat_history.new_chat()
        self._chat_persisted = False
        self.history = []  # list of {"role": "user"|"assistant", "text": str}
        self._streaming = False
        self._cancel_event = threading.Event()
        self._ui_queue = queue.Queue()
        self._stream_buffer = ""
        self._active_turn_meta = ""
        self._active_turn_persona = ""
        self._last_python_code = ""
        self._last_assistant_raw = ""
        self._last_traceback = ""
        self._ctrl_enter_latched = False
        self._ctrl_c_latched = False
        self._cached_meter = {}
        self._last_meter_poll = 0.0
        self._meter_busy = False
        self._chat_gem_bar = QuotaBarArea(left_prefix="Gem 5h", right_prefix="Wk", min_w=220)
        self._chat_tp_bar = QuotaBarArea(left_prefix="3P 5h", right_prefix="Wk", min_w=220)
        self._chat_view = ChatViewArea(
            font_size_pt=int(self.cfg.get("chat_font_size", 14)),
            on_status=lambda s: self.SetString(ID_LBL_AI_STATUS, s),
            on_run_code=self._run_code_block,
        )
        last_id = str(self.cfg.get("last_chat_id") or "").strip()
        if last_id:
            loaded = chat_history.load_chat(last_id)
            if loaded is not None:
                self._load_chat_into_state(loaded)

    # ------------------------------------------------------------------
    # Layout & Initialisation
    # ------------------------------------------------------------------
    def CreateLayout(self):
        self.SetTitle(f"CinePal v{__version__}")

        if self.GroupBegin(ID_GRP_ROOT, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, cols=1, rows=0):
            self.GroupBorderSpace(8, 8, 8, 8)

            # Header row
            if self.GroupBegin(ID_GRP_HEADER, c4d.BFH_SCALEFIT, cols=4, rows=0):
                self.AddStaticText(ID_LBL_STATUS_HEADER, c4d.BFH_SCALEFIT, name="CinePal AI")
                self.AddButton(ID_BTN_NEW_CHAT, c4d.BFH_RIGHT, initw=54, name="+ New")
                self.AddButton(ID_BTN_HISTORY, c4d.BFH_RIGHT, initw=72, name="History...")
                self.AddButton(ID_BTN_SETTINGS, c4d.BFH_RIGHT, initw=78, name="Settings...")
                self.GroupEnd()

            # Live Quota / Balance bars
            if self.GroupBegin(ID_GRP_METER, c4d.BFH_SCALEFIT, cols=1, rows=0):
                self.AddUserArea(ID_UA_CHAT_GEM, c4d.BFH_SCALEFIT, initw=240, inith=20)
                self.AttachUserArea(self._chat_gem_bar, ID_UA_CHAT_GEM)
                self.AddUserArea(ID_UA_CHAT_3P, c4d.BFH_SCALEFIT, initw=240, inith=20)
                self.AttachUserArea(self._chat_tp_bar, ID_UA_CHAT_3P)
                self.GroupEnd()

            # Scrollable custom chat transcript
            scroll_flags = getattr(c4d, "SCROLLGROUP_VERT", 1) | getattr(c4d, "SCROLLGROUP_AUTOVERT", 0)
            if self.ScrollGroupBegin(ID_SCROLL_CHAT, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, scroll_flags, initw=0, inith=250):
                self.AddUserArea(ID_UA_CHAT_VIEW, c4d.BFH_SCALEFIT | c4d.BFV_TOP, initw=360, inith=240)
                self.AttachUserArea(self._chat_view, ID_UA_CHAT_VIEW)
                self.GroupEnd()

            # Script & Copy controls
            if self.GroupBegin(ID_GRP_SCRIPT_BAR, c4d.BFH_SCALEFIT, cols=4, rows=0):
                self.AddButton(ID_BTN_RUN_SCRIPT, c4d.BFH_SCALEFIT, name="Run Last Script")
                self.AddButton(ID_BTN_FIX_SCRIPT, c4d.BFH_SCALEFIT, name="Ask AI to Fix")
                self.AddButton(ID_BTN_COPY_LAST, c4d.BFH_RIGHT, initw=78, name="Copy Last")
                self.AddButton(ID_BTN_STOP, c4d.BFH_RIGHT, initw=58, name="Stop")
                self.GroupEnd()

            # Context toggles + AI Material & MoGraph Idea Roller buttons
            if self.GroupBegin(ID_GRP_CONTEXT, c4d.BFH_SCALEFIT, cols=4, rows=0):
                self.AddCheckbox(ID_CHK_SCENE_CTX, c4d.BFH_LEFT, initw=0, inith=0, name="Scene Context")
                self.AddCheckbox(ID_CHK_VIEWPORT, c4d.BFH_LEFT, initw=0, inith=0, name="Viewport Vision")
                self.AddButton(ID_BTN_AI_MATERIAL, c4d.BFH_RIGHT, initw=100, name="AI Material...")
                self.AddButton(ID_BTN_ROLL_IDEAS, c4d.BFH_RIGHT, initw=105, name="Roll Ideas...")
                self.GroupEnd()

            # Prompt input
            wrap_style = getattr(c4d, "DR_MULTILINE_WORDWRAP", 0)
            self.AddMultiLineEditText(
                ID_TXT_PROMPT,
                c4d.BFH_SCALEFIT,
                inith=64,
                style=wrap_style,
            )

            # Send / Mode / Clear bar
            if self.GroupBegin(ID_GRP_PROMPT_BTNS, c4d.BFH_SCALEFIT, cols=4, rows=0):
                self.AddButton(ID_BTN_SEND, c4d.BFH_SCALEFIT, name="Send (Ctrl+Enter)")
                self.AddComboBox(ID_CMB_ROUTE_MODE, c4d.BFH_RIGHT, initw=76)
                self.AddChild(ID_CMB_ROUTE_MODE, ROUTE_AUTO, "Auto")
                self.AddChild(ID_CMB_ROUTE_MODE, ROUTE_CHAT, "Chat")
                self.AddChild(ID_CMB_ROUTE_MODE, ROUTE_SCRIPT, "Script")
                self.AddButton(ID_BTN_CLEAR, c4d.BFH_RIGHT, initw=72, name="Clear")
                self.AddStaticText(ID_LBL_AI_STATUS, c4d.BFH_SCALEFIT, name="Ready")
                self.GroupEnd()

            self.GroupEnd()
        return True

    def InitValues(self):
        self.SetBool(ID_CHK_SCENE_CTX, bool(self.cfg.get("attach_scene_context", True)))
        self.SetBool(ID_CHK_VIEWPORT, bool(self.cfg.get("attach_viewport", False)))

        cur_route = str(self.cfg.get("route_mode") or "auto").lower()
        route_idx = _ROUTE_KEYS.index(cur_route) if cur_route in _ROUTE_KEYS else ROUTE_AUTO
        self.SetInt32(ID_CMB_ROUTE_MODE, route_idx)

        self._refresh_header()
        self._refresh_meter_async()
        self._refresh_button_states()
        self._render_transcript(scroll_to_bottom=False)
        try:
            self.SetTimer(55)
        except Exception:
            pass
        return True

    def DestroyWindow(self):
        try:
            self.SetTimer(0)
        except Exception:
            pass
        self._cancel_event.set()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _refresh_header(self):
        provider, _base_url, _api_key, chat_model = config.get_active_provider_settings(self.cfg)
        models = config.get_provider_models(self.cfg, provider)
        style_lbl = STYLE_LABELS.get(str(self.cfg.get("response_style") or "balanced").lower(), "Balanced")
        extras = []
        if models["code"] and models["code"] != chat_model:
            extras.append("+Script")
        if models["vision"] and models["vision"] != chat_model:
            extras.append("+Vision")
        extra_tag = f" ({', '.join(extras)})" if extras else ""
        self.SetString(ID_LBL_STATUS_HEADER, f"{provider} | {chat_model or '(no model)'}{extra_tag} [{style_lbl}]")

    def _update_chat_quota_bars(self, payload):
        self._meter_busy = False
        kind = payload.get("kind")
        if kind in ("antigravity", "openrouter"):
            self._cached_meter = payload
        if kind == "antigravity":
            details = payload.get("details") or {}
            self._chat_gem_bar.set_values(
                details.get("gemini_5h", -1.0),
                details.get("gemini_5h_reset", ""),
                details.get("gemini_weekly", -1.0),
                details.get("gemini_weekly_reset", ""),
                left_prefix="Gem 5h",
                right_prefix="Wk",
            )
            self._chat_tp_bar.set_values(
                details.get("thirdparty_5h", -1.0),
                details.get("thirdparty_5h_reset", ""),
                details.get("thirdparty_weekly", -1.0),
                details.get("thirdparty_weekly_reset", ""),
                left_prefix="3P 5h",
                right_prefix="Wk",
            )
        elif kind == "openrouter":
            summary = payload.get("summary") or "OpenRouter"
            frac = payload.get("frac", 1.0)
            self._chat_gem_bar.set_single_banner(f"OpenRouter: {summary}", frac=frac)
            self._chat_tp_bar.set_single_banner("Claude/GPT: via OpenRouter balance", frac=-1.0)
        elif kind == "none":
            self._chat_gem_bar.set_single_banner(payload.get("label") or "Provider Ready", frac=-1.0)
            self._chat_tp_bar.set_single_banner("—", frac=-1.0)

    def _refresh_meter_async(self, quiet=False):
        if self._meter_busy:
            return
        self._last_meter_poll = time.monotonic()
        provider, base_url, api_key, _model = config.get_active_provider_settings(self.cfg)
        if provider == "OPENROUTER":
            if not api_key:
                self._chat_gem_bar.set_single_banner("OpenRouter: Set API key in Settings", frac=-1.0)
                self._chat_tp_bar.set_single_banner("—", frac=-1.0)
                return
            if not quiet:
                self._chat_gem_bar.set_single_banner("Checking OpenRouter credits...", frac=-1.0)
            self._meter_busy = True

            def or_worker():
                try:
                    ok, summary, info = api_client.fetch_openrouter_credits(base_url, api_key, timeout=10)
                    if ok:
                        frac = 1.0
                        if isinstance(info, dict):
                            tot = info.get("total_credits")
                            rem = info.get("remaining")
                            if isinstance(tot, (int, float)) and tot > 0 and isinstance(rem, (int, float)):
                                frac = max(0.0, min(1.0, rem / tot))
                        self._ui_queue.put(("meter", {"kind": "openrouter", "provider": "OPENROUTER", "summary": summary, "frac": frac}))
                    else:
                        self._ui_queue.put(("meter", {"kind": "none", "label": f"OpenRouter: {summary[:40]}"}))
                    c4d.SpecialEventAdd(PLUGIN_ID)
                except Exception:
                    self._ui_queue.put(("meter", {"kind": "noop"}))

            threading.Thread(target=or_worker, daemon=True, name="CinePalCreditsWorker").start()
            return

        if provider == "ANTIGRAVITY_CLI":
            if not quiet:
                self._chat_gem_bar.clear_values("Checking Gemini...")
                self._chat_tp_bar.clear_values("Checking Claude/GPT...")
            self._meter_busy = True

            def agy_worker():
                try:
                    ok, summary, details = api_client.fetch_antigravity_usage(base_url, timeout=20)
                    if ok and isinstance(details, dict):
                        self._ui_queue.put(("meter", {"kind": "antigravity", "provider": "ANTIGRAVITY_CLI", "details": details}))
                    else:
                        self._ui_queue.put(("meter", {"kind": "none", "label": f"Antigravity: {summary[:40]}"}))
                    c4d.SpecialEventAdd(PLUGIN_ID)
                except Exception:
                    self._ui_queue.put(("meter", {"kind": "noop"}))

            threading.Thread(target=agy_worker, daemon=True, name="CinePalAgyQuotaWorker").start()
            return

        self._chat_gem_bar.set_single_banner(f"{provider} active", frac=-1.0)
        self._chat_tp_bar.set_single_banner("—", frac=-1.0)

    def _refresh_button_states(self):
        self.Enable(ID_BTN_NEW_CHAT, not self._streaming)
        self.Enable(ID_BTN_HISTORY, not self._streaming)
        self.Enable(ID_BTN_SEND, not self._streaming)
        self.Enable(ID_BTN_STOP, self._streaming)
        self.Enable(ID_BTN_RUN_SCRIPT, (not self._streaming) and bool(self._last_python_code))
        self.Enable(ID_BTN_FIX_SCRIPT, (not self._streaming) and bool(self._last_traceback))
        self.Enable(ID_BTN_COPY_LAST, bool(self._last_assistant_raw))
        self.Enable(ID_BTN_AI_MATERIAL, not self._streaming)
        self.Enable(ID_BTN_ROLL_IDEAS, not self._streaming)

    def _sync_last_script_from_history(self):
        self._last_assistant_raw = ""
        self._last_python_code = ""
        self._last_traceback = ""
        for turn in reversed(self.history):
            if str(turn.get("role") or "").lower() != "assistant":
                continue
            meta = str(turn.get("meta") or "")
            if meta in ("Script Runner", "Script Error", "AI Material"):
                continue
            txt = str(turn.get("text") or "")
            if not self._last_assistant_raw and txt:
                self._last_assistant_raw = txt
            if not self._last_python_code and txt:
                code = executor.extract_last_python_block(txt)
                if code:
                    self._last_python_code = code
            if self._last_assistant_raw and self._last_python_code:
                break

    def _load_chat_into_state(self, chat_dict):
        self._active_chat = chat_dict
        self._chat_persisted = True
        self.history = list(chat_dict.get("messages") or [])
        self._stream_buffer = ""
        self._sync_last_script_from_history()

    def _persist_active_chat(self):
        self._active_chat["messages"] = list(self.history)
        chat_history.save_chat(self._active_chat)
        self._chat_persisted = True
        if self.cfg.get("last_chat_id") != self._active_chat["id"]:
            self.cfg["last_chat_id"] = self._active_chat["id"]
            try:
                config.save_config(self.cfg)
            except Exception:
                pass

    def _start_new_chat(self, status_msg="New chat started"):
        if self._streaming:
            return
        if self.history:
            self._persist_active_chat()
        self._active_chat = chat_history.new_chat()
        self._chat_persisted = False
        self.history.clear()
        self._stream_buffer = ""
        self._last_python_code = ""
        self._last_assistant_raw = ""
        self._last_traceback = ""
        if self.cfg.get("last_chat_id"):
            self.cfg["last_chat_id"] = ""
            try:
                config.save_config(self.cfg)
            except Exception:
                pass
        self.SetString(ID_LBL_AI_STATUS, status_msg)
        self._refresh_button_states()
        self._render_transcript(scroll_to_bottom=False)

    def _open_history(self):
        if self._streaming:
            return
        if self.history:
            self._persist_active_chat()
        dlg = ChatHistoryDialog(active_chat_id=self._active_chat.get("id", ""))
        dlg.Open(c4d.DLG_TYPE_MODAL_RESIZEABLE, defaultw=500, defaulth=460)
        if dlg.start_new_chat:
            self._start_new_chat("New chat started")
            return
        if dlg.selected_chat_id:
            loaded = chat_history.load_chat(dlg.selected_chat_id)
            if loaded is not None:
                self._load_chat_into_state(loaded)
                self.cfg["last_chat_id"] = loaded["id"]
                try:
                    config.save_config(self.cfg)
                except Exception:
                    pass
                self.SetString(ID_LBL_AI_STATUS, f"Loaded: {loaded.get('title', 'Chat')[:36]}")
                self._refresh_button_states()
                self._render_transcript(scroll_to_bottom=True)
                return
        if dlg.deleted_active_chat:
            self._active_chat = chat_history.new_chat()
            self._chat_persisted = False
            self.history.clear()
            self._stream_buffer = ""
            self._last_python_code = ""
            self._last_assistant_raw = ""
            self._last_traceback = ""
            self.cfg["last_chat_id"] = ""
            try:
                config.save_config(self.cfg)
            except Exception:
                pass
            self.SetString(ID_LBL_AI_STATUS, "Active chat deleted — started new chat")
            self._refresh_button_states()
            self._render_transcript(scroll_to_bottom=False)

    def _render_transcript(self, scroll_to_bottom=True):
        if not self.history and not self._stream_buffer:
            turns = [{
                "role": "assistant",
                "text": (
                    "Welcome to CinePal (Cinema 4D 2024–2027 AI Assistant & Material Generator).\n"
                    "Ask anything about C4D UI, MoGraph, renderers (Redshift, Corona, Octane, Arnold, Physical), or Python scripting.\n"
                    "Not sure where to start? Click Roll Ideas... for 3 MoGraph starter prompts."
                ),
            }]
        else:
            turns = list(self.history)
            if self._streaming:
                placeholder = f"Thinking with {self._active_turn_meta}..." if self._active_turn_meta else "..."
                turns.append({
                    "role": "assistant",
                    "meta": self._active_turn_meta,
                    "persona": self._active_turn_persona,
                    "text": self._stream_buffer or placeholder,
                })

        total_h = self._chat_view.set_turns(turns)
        try:
            self._chat_view.LayoutChanged()
            self.LayoutChanged(ID_SCROLL_CHAT)
            if scroll_to_bottom:
                w = max(self._chat_view.GetWidth() or 360, 360)
                self.SetVisibleArea(ID_SCROLL_CHAT, 0, max(0, total_h - 4), w, total_h)
        except Exception:
            pass

    def _save_ui_prefs(self):
        self.cfg["attach_scene_context"] = bool(self.GetBool(ID_CHK_SCENE_CTX))
        self.cfg["attach_viewport"] = bool(self.GetBool(ID_CHK_VIEWPORT))
        r_idx = self.GetInt32(ID_CMB_ROUTE_MODE)
        self.cfg["route_mode"] = _ROUTE_KEYS[r_idx] if 0 <= r_idx < len(_ROUTE_KEYS) else "auto"
        try:
            config.save_config(self.cfg)
        except Exception:
            pass

    @staticmethod
    def _is_ctrl_enter_pressed():
        if _is_windows_ctrl_enter_down():
            return True
        try:
            keys = [c4d.KEY_ENTER]
            ret_key = getattr(c4d, "KEY_RETURN", None)
            if ret_key is not None and ret_key != c4d.KEY_ENTER:
                keys.append(ret_key)
            for k in keys:
                bc = c4d.BaseContainer()
                if c4d.gui.GetInputState(c4d.BFM_INPUT_KEYBOARD, k, bc):
                    if bc.GetInt32(c4d.BFM_INPUT_VALUE) and (bc.GetInt32(c4d.BFM_INPUT_QUALIFIER) & c4d.QCTRL):
                        return True
            return False
        except Exception:
            return False

    # ------------------------------------------------------------------
    # AI Chat Flow
    # ------------------------------------------------------------------
    def _send_prompt(self, user_text, force_task=None):
        if self._streaming:
            return
        user_text = (user_text or "").strip()
        if not user_text:
            return

        doc = c4d.documents.GetActiveDocument()

        scene_ctx = ""
        if self.GetBool(ID_CHK_SCENE_CTX):
            scene_ctx = context_c4d.collect_scene_context(doc)

        vp_data_url = None
        if force_task != "code" and self.GetBool(ID_CHK_VIEWPORT):
            vp_data_url, vp_msg = context_c4d.capture_viewport_base64(doc)
            if not vp_data_url:
                self.SetString(ID_LBL_AI_STATUS, vp_msg)
            # One-shot attachment (matching BlendPal): auto-untick so follow-up
            # chat/script turns route to Chat/Script models instead of staying stuck on Vision.
            self.SetBool(ID_CHK_VIEWPORT, False)
            self._save_ui_prefs()

        route_idx = self.GetInt32(ID_CMB_ROUTE_MODE)
        allow_handoff = False
        if vp_data_url:
            task_key = "vision"
        elif force_task:
            task_key = force_task
        elif route_idx == ROUTE_SCRIPT:
            task_key = "code"
        elif route_idx == ROUTE_CHAT:
            task_key = "chat"
        else:
            task_key = "chat"
            allow_handoff = True

        provider, base_url, api_key, model, role_label = config.get_model_for_task(self.cfg, task_key)
        code_prov, code_url, code_key, code_model, code_role = config.get_model_for_task(self.cfg, "code")
        if allow_handoff and (not code_model or (code_prov, code_model) == (provider, model)):
            allow_handoff = False

        if not api_client.is_cli_provider(provider) and provider != "OLLAMA" and not api_key:
            self.SetString(ID_LBL_AI_STATUS, f"Set an API key for {provider} in Settings.")
            return
        if not model:
            self.SetString(ID_LBL_AI_STATUS, "Set a Chat Model ID in Settings.")
            return

        resp_style = str(self.cfg.get("response_style") or "balanced").lower()
        custom_inst = str(self.cfg.get("custom_instructions") or "").strip()
        sys_msg = prompts.build_system_message(scene_ctx, response_style=resp_style, custom_instructions=custom_inst)
        clean_messages = [{"role": "system", "content": sys_msg}]
        chat_turns = [
            {"role": turn["role"], "content": turn["text"]}
            for turn in self.history
            if str(turn.get("role") or "").lower() in ("user", "assistant")
            and str(turn.get("meta") or "") not in ("Script Runner", "Script Error", "AI Material")
        ]
        for turn in chat_turns[-10:]:
            clean_messages.append(turn)

        if vp_data_url:
            user_msg = {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": vp_data_url}},
                ],
            }
        else:
            user_msg = {"role": "user", "content": user_text}
        clean_messages.append(user_msg)

        if allow_handoff:
            first_messages = [{"role": "system", "content": sys_msg + _HANDOFF_SYSTEM_ADDON}] + clean_messages[1:]
        else:
            first_messages = clean_messages

        self.history.append({
            "role": "user",
            "text": user_text,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        })
        self._persist_active_chat()
        self.SetString(ID_TXT_PROMPT, "")
        self._streaming = True
        self._stream_buffer = ""
        self._active_turn_meta = f"{role_label} · {model}"
        self._active_turn_persona = config.get_active_persona_tag(self.cfg)
        self._last_traceback = ""
        self._cancel_event.clear()
        self.SetString(ID_LBL_AI_STATUS, f"Thinking [{role_label}: {model}]...")
        self._refresh_button_states()
        self._render_transcript(scroll_to_bottom=True)

        def worker():
            try:
                def on_chunk(cumulative_text):
                    if allow_handoff:
                        probe = str(cumulative_text or "").strip().lstrip("`").upper()
                        if len(probe) <= len(_HANDOFF_TOKEN) and _HANDOFF_TOKEN.startswith(probe):
                            return
                    self._ui_queue.put(("chunk", cumulative_text))
                    c4d.SpecialEventAdd(PLUGIN_ID)

                result = api_client.chat_completion_stream(
                    provider=provider,
                    base_url=base_url,
                    api_key=api_key,
                    model=model,
                    messages=first_messages,
                    use_web_docs=False,
                    on_chunk=on_chunk,
                    cancel_event=self._cancel_event,
                    timeout=120,
                )
                if isinstance(result, tuple):
                    ok = bool(result[0])
                    full_text = str(result[1] if len(result) > 1 else "")
                else:
                    ok = True
                    full_text = str(result or "")

                if allow_handoff and ok and is_script_handoff(full_text) and not self._cancel_event.is_set():
                    self._ui_queue.put(("handoff", (code_role, code_model)))
                    c4d.SpecialEventAdd(PLUGIN_ID)

                    def on_code_chunk(cumulative_text):
                        self._ui_queue.put(("chunk", cumulative_text))
                        c4d.SpecialEventAdd(PLUGIN_ID)

                    res2 = api_client.chat_completion_stream(
                        provider=code_prov,
                        base_url=code_url,
                        api_key=code_key,
                        model=code_model,
                        messages=clean_messages,
                        use_web_docs=False,
                        on_chunk=on_code_chunk,
                        cancel_event=self._cancel_event,
                        timeout=120,
                    )
                    if isinstance(res2, tuple):
                        ok = bool(res2[0])
                        full_text = str(res2[1] if len(res2) > 1 else "")
                    else:
                        ok = True
                        full_text = str(res2 or "")

                self._ui_queue.put(("done", (ok, full_text)))
            except Exception as exc:
                self._ui_queue.put(("done", (False, str(exc))))
            finally:
                c4d.SpecialEventAdd(PLUGIN_ID)

        threading.Thread(target=worker, daemon=True, name="CinePalAIWorker").start()

    def _copy_last_response(self):
        if not self._last_assistant_raw:
            return
        plain = format_chat_plain_text(self._last_assistant_raw)
        try:
            c4d.CopyStringToClipboard(plain)
            self.SetString(ID_LBL_AI_STATUS, "Copied reply to clipboard")
        except Exception as exc:
            self.SetString(ID_LBL_AI_STATUS, f"Copy failed: {exc}")

    def _run_code_block(self, code_str):
        if self._streaming:
            self.SetString(ID_LBL_AI_STATUS, "Wait for AI reply to finish before running a script.")
            return
        code_str = (code_str or "").strip()
        if not code_str:
            return
        self._last_python_code = code_str
        doc = c4d.documents.GetActiveDocument()
        ok, out_text, tb_text = executor.execute_c4d_script(code_str, doc=doc)
        if ok:
            self._last_traceback = ""
            msg = "Script executed successfully (Ctrl+Z to undo)."
            if out_text:
                msg += f"\nOutput:\n{out_text}"
            self.history.append({
                "role": "assistant",
                "meta": "Script Runner",
                "text": msg,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            })
            self.SetString(ID_LBL_AI_STATUS, "Script ran (Undoable)")
        else:
            self._last_traceback = tb_text
            self.history.append({
                "role": "assistant",
                "meta": "Script Error",
                "text": tb_text,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            })
            self.SetString(ID_LBL_AI_STATUS, "Script error — click Ask AI to Fix")
        if self._chat_persisted or self.history:
            self._persist_active_chat()
        self._refresh_button_states()
        self._render_transcript(scroll_to_bottom=True)

    def _run_last_script(self):
        self._run_code_block(self._last_python_code)

    def _ask_ai_to_fix(self):
        if not self._last_traceback:
            return
        fix_prompt = (
            "The Python script you provided raised this traceback in Cinema 4D 2027:\n\n"
            f"```\n{self._last_traceback.strip()}\n```\n\n"
            "Please explain the cause briefly and provide a corrected ```python``` script."
        )
        self._send_prompt(fix_prompt, force_task="code")

    def _open_mograph_ideas(self):
        if self._streaming:
            return
        seed = self.GetString(ID_TXT_PROMPT).strip()
        doc = c4d.documents.GetActiveDocument()
        selected_labels = []
        if doc is not None:
            try:
                flags = getattr(c4d, "GETACTIVEOBJECTFLAGS_NONE", 0)
                sel_objs = doc.GetActiveObjects(flags) or []
                for obj in sel_objs[:8]:
                    name = obj.GetName()
                    tname = obj.GetTypeName()
                    selected_labels.append(f"{name} ({tname})" if tname and tname != name else name)
            except Exception:
                selected_labels = []
        scene_ctx = ""
        if self.GetBool(ID_CHK_SCENE_CTX) and doc is not None:
            scene_ctx = context_c4d.collect_scene_context(doc)
        dlg = MoGraphIdeasDialog(
            self.cfg,
            seed_text=seed,
            scene_context=scene_ctx,
            selected_objects=selected_labels,
        )
        dlg.Open(c4d.DLG_TYPE_MODAL_RESIZEABLE, defaultw=540, defaulth=490)
        if dlg.selected_prompt:
            self.SetString(ID_TXT_PROMPT, dlg.selected_prompt)
            self.SetString(ID_LBL_AI_STATUS, "Idea loaded — press Ctrl+Enter to send")

    def _open_ai_material(self):
        if self._streaming:
            return
        seed = self.GetString(ID_TXT_PROMPT).strip()
        doc = c4d.documents.GetActiveDocument()
        selected_labels = []
        if doc is not None:
            try:
                flags = getattr(c4d, "GETACTIVEOBJECTFLAGS_NONE", 0)
                sel_objs = doc.GetActiveObjects(flags) or []
                for obj in sel_objs[:8]:
                    name = obj.GetName()
                    tname = obj.GetTypeName()
                    selected_labels.append(f"{name} ({tname})" if tname and tname != name else name)
            except Exception:
                selected_labels = []

        dlg = ImageMaterialDialog(
            self.cfg,
            seed_text=seed,
            selected_objects=selected_labels,
        )
        dlg.Open(c4d.DLG_TYPE_MODAL_RESIZEABLE, defaultw=560, defaulth=580)
        if dlg.did_generate:
            self._refresh_meter_async(quiet=True)
        if dlg.created_summary:
            self.history.append({
                "role": "assistant",
                "meta": "AI Material",
                "text": dlg.created_summary,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            })
            self._persist_active_chat()
            self.SetString(ID_LBL_AI_STATUS, "AI Material created (Ctrl+Z to undo)")
            self._render_transcript(scroll_to_bottom=True)

    # ------------------------------------------------------------------
    # C4D Event Handlers (Main Thread)
    # ------------------------------------------------------------------
    def Command(self, cid, msg):
        if cid == ID_BTN_NEW_CHAT:
            self._start_new_chat("New chat started")
            return True

        if cid == ID_BTN_HISTORY:
            self._open_history()
            return True

        if cid == ID_BTN_SETTINGS:
            prev_prov, prev_url, prev_key, _prev_model = config.get_active_provider_settings(self.cfg)
            dlg = SettingsDialog(self.cfg, cached_meter=self._cached_meter)
            dlg.Open(c4d.DLG_TYPE_MODAL_RESIZEABLE, defaultw=610, defaulth=640)

            cur_prov, cur_url, cur_key, _cur_model = config.get_active_provider_settings(self.cfg)
            synced_from_settings = False
            if isinstance(dlg.updated_meter, dict) and dlg.updated_meter.get("provider") == cur_prov:
                self._update_chat_quota_bars(dlg.updated_meter)
                self._last_meter_poll = time.monotonic()
                synced_from_settings = True

            if dlg.saved:
                self._chat_view.set_font_size(int(self.cfg.get("chat_font_size", 14)))
                self._refresh_header()
                creds_changed = (cur_prov != prev_prov) or (cur_url != prev_url) or (cur_key != prev_key)
                has_cached = (self._cached_meter.get("provider") == cur_prov)
                if not synced_from_settings and (creds_changed or not has_cached):
                    self._refresh_meter_async()
                self._render_transcript(scroll_to_bottom=True)
            return True

        if cid == ID_BTN_AI_MATERIAL:
            self._open_ai_material()
            return True

        if cid == ID_BTN_ROLL_IDEAS:
            self._open_mograph_ideas()
            return True

        if cid == ID_BTN_REFRESH_METER:
            self._refresh_meter_async()
            return True

        if cid == ID_BTN_SEND:
            self._save_ui_prefs()
            self._send_prompt(self.GetString(ID_TXT_PROMPT))
            return True

        if cid == ID_BTN_CLEAR:
            self._start_new_chat("Cleared (previous chat saved in History)")
            return True

        if cid == ID_BTN_COPY_LAST:
            self._copy_last_response()
            return True

        if cid == ID_BTN_STOP:
            self._cancel_event.set()
            self.SetString(ID_LBL_AI_STATUS, "Stopping...")
            return True

        if cid == ID_BTN_RUN_SCRIPT:
            self._run_last_script()
            return True

        if cid == ID_BTN_FIX_SCRIPT:
            self._ask_ai_to_fix()
            return True

        if cid in (ID_CHK_SCENE_CTX, ID_CHK_VIEWPORT, ID_CMB_ROUTE_MODE):
            self._save_ui_prefs()
            return True

        return True

    def Timer(self, msg):
        pressed = self._is_ctrl_enter_pressed()
        if pressed and not self._ctrl_enter_latched:
            self._ctrl_enter_latched = True
            if not self._streaming:
                prompt_text = self.GetString(ID_TXT_PROMPT).rstrip("\r\n").strip()
                if prompt_text:
                    self._save_ui_prefs()
                    self._send_prompt(prompt_text)
        elif not pressed:
            self._ctrl_enter_latched = False

        c_pressed = _is_windows_ctrl_c_down()
        if c_pressed and not self._ctrl_c_latched:
            self._ctrl_c_latched = True
            if self._chat_view.has_selection():
                self._chat_view.copy_selection()
        elif not c_pressed:
            self._ctrl_c_latched = False

    def CoreMessage(self, cid, msg):
        if cid == PLUGIN_ID:
            updated = False
            while True:
                try:
                    kind, payload = self._ui_queue.get_nowait()
                except queue.Empty:
                    break

                if kind == "meter":
                    self._update_chat_quota_bars(payload)
                elif kind == "handoff":
                    role_lbl, mod_name = payload
                    self._stream_buffer = ""
                    self._active_turn_meta = f"{role_lbl} · {mod_name}"
                    self.SetString(ID_LBL_AI_STATUS, f"Handing off [{role_lbl}: {mod_name}]...")
                    updated = True
                elif kind == "chunk":
                    self._stream_buffer = str(payload or "")
                    updated = True
                elif kind == "done":
                    ok, full_text = payload
                    self._streaming = False
                    final_text = (full_text or self._stream_buffer or "").strip()
                    self._stream_buffer = ""
                    turn_meta = self._active_turn_meta
                    turn_persona = self._active_turn_persona
                    if ok:
                        self.history.append({
                            "role": "assistant",
                            "meta": turn_meta,
                            "persona": turn_persona,
                            "text": final_text,
                            "timestamp": datetime.now().isoformat(timespec="seconds"),
                        })
                        self._last_assistant_raw = final_text
                        self._last_python_code = executor.extract_last_python_block(final_text)
                        self._persist_active_chat()
                        self.SetString(ID_LBL_AI_STATUS, f"Ready ({turn_meta})" if turn_meta else "Ready")
                        self._refresh_meter_async(quiet=True)
                    else:
                        self.history.append({
                            "role": "assistant",
                            "meta": turn_meta,
                            "persona": turn_persona,
                            "text": f"[Error]\n{final_text}",
                            "timestamp": datetime.now().isoformat(timespec="seconds"),
                        })
                        self._persist_active_chat()
                        self.SetString(ID_LBL_AI_STATUS, "Request failed")
                    self._refresh_button_states()
                    updated = True

            if updated:
                self._render_transcript(scroll_to_bottom=True)
            return True

        return super().CoreMessage(cid, msg)
