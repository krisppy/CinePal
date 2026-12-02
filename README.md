# CinePal

![CinePal Banner](assets/cinepal-banner.png)

**AI Co-Pilot & 1-Click MoGraph Bridge for Cinema 4D → Blender**

CinePal is a free, open-source, zero-dependency plugin suite that pairs a dockable **AI Assistant inside Cinema 4D (2024–2027)** with a live **1-Click C4D → Blender Bridge** over localhost TCP (`127.0.0.1:19895`).

No external `pip` installs, no local GPU VRAM overhead, and no monthly plugin subscription — bring your own API key or reuse your existing **Antigravity (`agy`)**, **Claude Code (`claude`)**, or **OpenAI Codex (`codex`)** CLI subscription.

---

## Features

### Part 1 — CinePal AI Assistant (`cinepal_c4d`)
- **[BlendPal](https://github.com/krisppy/BlendPal)-Style Multi-Model Routing:** Configure separate **Chat**, **Vision**, and **Script / Code** models per provider (or leave overrides blank to fall back to Chat), plus a **dedicated Image Generator provider** override (e.g., use Antigravity CLI for Chat/Script/Vision while routing AI Material textures through OpenRouter, OpenAI, or Gemini).
  - General Q&A & Idea Roller → **Chat Model**
  - Attached Viewport Screenshots → **Vision Model** (one-shot auto-untick)
  - Python / MoGraph Script Generation & **Ask AI to Fix** → **Script / Code Model**
  - AI Material & Texture Generation → **Dedicated Image Generator Provider + Image Gen Model**
- **AI Material & Texture Generator (`AI Material...`):** Generate seamless, flat-lit, orthographic PBR textures from natural text prompts with a live in-dialog preview, automatically saved to `<project>/tex/CinePal/` (or temp fallback for unsaved scenes). Builds and applies native Cinema 4D Standard/Physical materials (`c4d.Mmaterial` — Color or Emissive Luminance, optional Bump channel, Reflectance finish presets `Satin`/`Matte`/`Glossy`/`Metallic`/`Emissive`, and `TextureTag` projection/tiling) inside a single `Ctrl+Z` undo step.
- **Broad Provider Support:** OpenRouter, OpenAI, Anthropic, Google Gemini, DeepSeek, Ollama (Local), Custom OpenAI-Compatible endpoints, plus Subscription CLIs (**Antigravity `agy`**, **Claude Code**, **OpenAI Codex**).
- **Synced Live Quota & Balance Meters:** Real-time OpenRouter credit balance and Antigravity dual 5-hour / Weekly quota bars (`Gem` + `3P`) shared between Settings and the docked chat panel without redundant re-fetching.
- **MoGraph Idea Roller:** Generate 3 clickable starter prompts across 6 categories (`Any MoGraph`, `Cloner & Fields`, `Product Reveal`, `Abstract Loop`, `Text & Logo`, `Dynamics & Collisions`), with optional targeting of your currently selected C4D objects.
- **Scene Context & Viewport Vision:** Sends active Object Manager hierarchy, MoGraph Cloners/Effectors/Fields, active camera, and an optional `1024×576` hardware viewport snapshot.
- **Undoable Python Runner & Inline Code Cards:** Fenced `python` blocks render inside dark editor cards with per-block **Run** and **Copy** buttons. Scripts execute inside a single `Ctrl+Z` undo step; if an error occurs, click **Ask AI to Fix** to send the exact traceback back to your Script model.
- **Polished HiDPI Chat UI:** Crisp `GeClipMap` font sizing (`14 pt` / `15 pt` / `17 pt` + `Default (C4D UI)`), per-card `CINEPAL • Role · Model` badges, direct click-and-drag text selection + double-click word selection across all font modes (`Ctrl+C` / right-click copy), `Ctrl+Enter` send, silent CLI execution on Windows (`CREATE_NO_WINDOW` + `SW_HIDE`), and hot-reload support via **Extensions → Reload Python Plugins**.

### Part 2 — C4D → Blender MoGraph Bridge (`cinepal_bridge`)
- **1-Click Localhost Transfer (`127.0.0.1:19895`):** Export **Alembic (`.abc`)** (default for animated MoGraph) or **USD (`.usdc`)** directly from Cinema 4D into Blender (`CinePal_Import` collection).
- **Automatic Unit & Timeline Sync:** Converts Cinema 4D `cm` → Blender `m` (`0.01` scale) and syncs FPS and frame range automatically.
- **In-Place Reload & Material Preservation:** Re-sending the same topology reloads the Alembic `CacheFile` in place without disturbing your Blender shaders, lighting, or modifiers. When Cloner counts or topology change, use **Re-import (Keep Mats)** to swap geometry while preserving assigned Blender materials.

---

## Compatibility

| Application | Version | Support Status |
| :--- | :--- | :--- |
| **Cinema 4D** | **2023 – 2027** | **Supported** (live-verified on C4D 2027.1.0; Python 3 + defensive `getattr()` fallbacks) |
| **Cinema 4D** | **R23 – S26** | **Likely compatible** (Python 3; AI UI guidance targets the C4D 2024–2027 layout) |
| **Cinema 4D** | **S22 / R21 & older** | **Not supported** (requires Python 3; older C4D versions shipped with Python 2.7) |
| **Blender** | **4.2 LTS – 5.3+** | **Supported** (native Blender Extension; live-verified on Blender 5.3.0) |
| **Blender** | **4.1 & older** | **Not supported as-is** (packaged in Blender 4.2+ Extension format without legacy `bl_info`) |

> **OS Note:** Developed and live-verified on **Windows**. Core chat, scripting, and bridge features use standard cross-platform Python, while OS-level `Ctrl+Enter` / `Ctrl+C` hotkey helpers currently use Windows `user32` (macOS users can still use the **Send** / **Copy** buttons and right-click copy).

---

## Installation

### 1. Cinema 4D Plugin (`cinepal_c4d`)
1. Download `cinepal-c4d-v0.2.0.zip` from the [Releases](https://github.com/krisppy/CinePal/releases) page (or clone this repo) and extract the `cinepal_c4d` folder.
2. Open **Cinema 4D (2024–2027)** and go to **Edit → Preferences → Plugins → Search Paths**.
3. Click **Add Folder...** and select the `cinepal_c4d` folder, then restart Cinema 4D.
4. Open **Extensions → CinePal**, dock the panel in your layout, click **Settings...**, and configure your provider/models.

> **Note:** CinePal currently uses Maxon's local development Plugin ID (`1000001`). After editing plugin files, use **Extensions → Reload Python Plugins** to hot-reload without restarting Cinema 4D.

### 2. Blender Receiver Extension (`cinepal_bridge`)
1. Download `cinepal-bridge-v0.2.0.zip` from the [Releases](https://github.com/krisppy/CinePal/releases) page.
2. Open **Blender 4.2 LTS – 5.3+**.
3. Go to **Edit → Preferences → Get Extensions → ▾ (top-right menu) → Install from Disk...** and select `cinepal-bridge-v0.2.0.zip`.
4. Press **N** in the 3D Viewport, open the **CinePal** tab, and click **Start** to activate the localhost TCP listener (`127.0.0.1:19895`).

---

## Repository Structure

```text
CinePal/
├── assets/
│   └── cinepal-banner.png          # Project hero banner
├── cinepal_c4d/                    # Cinema 4D plugin (add folder to C4D Plugin Search Paths)
│   ├── cinepal.pyp                 # CommandData entry point & hot-reload handler
│   └── modules/
│       ├── api_client.py           # Zero-dependency cloud API + CLI client
│       ├── bridge_sender.py        # Native Alembic / USD exporter + TCP sender
│       ├── config.py               # Persistent JSON settings + multi-model routing
│       ├── context_c4d.py          # Scene/MoGraph context & viewport PNG capture
│       ├── executor.py             # Undoable Python runner + traceback capture
│       ├── materials_c4d.py        # AI texture saver & native C4D Mmaterial builder
│       ├── prompts.py              # C4D 2027 system prompt + MoGraph Idea Roller
│       └── ui_dialog.py            # Dockable GeDialog, ChatViewArea, AI Material & Settings UI
└── cinepal_bridge_blender/         # Blender 4.2–5.3+ receiver extension
    └── cinepal_bridge/
        ├── blender_manifest.toml
        ├── __init__.py
        ├── importer.py
        ├── server.py
        └── ui.py
```

---

## Support, Feedback & Discussions

- **Bug Reports & Feature Requests:** Open a structured report in **[Issues](https://github.com/krisppy/CinePal/issues/new/choose)**.
- **Questions, Ideas & Show and Tell:** Join the community in **[Discussions](https://github.com/krisppy/CinePal/discussions)**.

---

## License

Released under the **GNU General Public License v3.0 (GPL-3.0-or-later)**. See [LICENSE](LICENSE) for details.
