"""CinePal — AI Assistant & MoGraph-to-Blender Bridge for Cinema 4D 2027.

Installation:
  Add the `CinePal/src/cinepal_c4d` folder to Cinema 4D's Plugin Search Paths:
  Edit -> Preferences -> Plugins -> Search Paths -> Add Folder...
  Restart Cinema 4D and open via Extensions -> CinePal.
"""

import importlib
import os
import sys

# Ensure sibling `modules/` package is importable when C4D loads this .pyp file
_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

import c4d  # type: ignore

_SUBMODULES = (
    "modules",
    "modules.config",
    "modules.api_client",
    "modules.prompts",
    "modules.context_c4d",
    "modules.executor",
    "modules.materials_c4d",
    "modules.bridge_sender",
    "modules.ui_dialog",
)


def _reload_modules():
    """Reload already-imported CinePal submodules when C4D runs Reload Python Plugins."""
    reloaded = []
    for mod_name in _SUBMODULES:
        mod = sys.modules.get(mod_name)
        if mod is not None:
            importlib.reload(mod)
            reloaded.append(mod_name)
    if reloaded:
        print(f"[CinePal] Reloaded {len(reloaded)} module(s)")


_reload_modules()

from modules import PLUGIN_ID, __version__
from modules.ui_dialog import CinePalDialog

_CMD_INSTANCE = None


class CinePalCommand(c4d.plugins.CommandData):
    """CommandData entry point exposing CinePal under Extensions -> CinePal."""

    def __init__(self):
        super().__init__()
        self._dialog = None

    def _get_dialog(self):
        if self._dialog is None:
            self._dialog = CinePalDialog()
        return self._dialog

    def close_dialog(self):
        """Close the open GeDialog (if any) so plugin reloads instantiate fresh UI classes."""
        if self._dialog is not None:
            try:
                if self._dialog.IsOpen():
                    self._dialog.Close()
            except Exception:
                pass
            self._dialog = None

    def Execute(self, doc):
        dlg = self._get_dialog()
        return dlg.Open(
            dlgtype=c4d.DLG_TYPE_ASYNC,
            pluginid=PLUGIN_ID,
            defaultw=440,
            defaulth=640,
        )

    def RestoreLayout(self, sec_ref):
        dlg = self._get_dialog()
        return dlg.Restore(pluginid=PLUGIN_ID, secret=sec_ref)


def PluginMessage(msg_id, data):
    """Auto-close any open CinePal window when C4D runs Reload Python Plugins."""
    reload_id = getattr(c4d, "C4DPL_RELOADPYTHONPLUGINS", None)
    if reload_id is not None and msg_id == reload_id:
        if _CMD_INSTANCE is not None:
            _CMD_INSTANCE.close_dialog()
        return True
    return False


def register_cinepal():
    """Register the CinePal CommandData plugin with Cinema 4D."""
    global _CMD_INSTANCE
    _CMD_INSTANCE = CinePalCommand()
    ok = c4d.plugins.RegisterCommandPlugin(
        id=PLUGIN_ID,
        str="CinePal",
        info=0,
        icon=None,
        help=f"CinePal v{__version__} — AI Assistant & MoGraph-to-Blender Bridge",
        dat=_CMD_INSTANCE,
    )
    if ok:
        print(f"[CinePal] Registered v{__version__} (Plugin ID {PLUGIN_ID})")
    else:
        print(f"[CinePal] Plugin already registered or failed (ID {PLUGIN_ID})")
    return ok


if __name__ == "__main__":
    register_cinepal()
