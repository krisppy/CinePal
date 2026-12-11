# CinePal

![CinePal Banner](assets/cinepal-banner.png)

**AI Co-Pilot & Material Generator for Cinema 4D (2024–2027)** (`v1.0.3`)

> **Support Development ($5+ on Gumroad):** CinePal is open-source (GPL-3.0). If it saves you time in Cinema 4D, please consider picking it up for **$5+ on [Gumroad](https://pkrisppy.gumroad.com/l/hwknwe)** — every purchase directly helps support ongoing maintenance and new free 3D tools.

CinePal is a free, open-source, zero-dependency plugin that brings a dockable **AI Assistant & Material Generator inside Cinema 4D (2024–2027)**.

No external `pip` installs, no local GPU VRAM overhead, and no monthly plugin subscription — bring your own API key or reuse your existing **Antigravity (`agy`)**, **Claude Code (`claude`)**, or **OpenAI Codex (`codex`)** CLI subscription.

<p align="center">
  <img src="assets/cinepal-chat.png" alt="CinePal Chat UI" width="380" />
  <img src="assets/cinepal-setting.png" alt="CinePal Settings UI" width="380" />
</p>

---

## Features

### CinePal AI Assistant (`cinepal_c4d`)
- **Local Multi-Chat History (`+ New` & `History...`):** Start fresh conversations anytime without losing previous threads. All chats are stored locally as JSON in `<C4D Prefs>/cinepal_chats/` (no cloud needed) with live search, custom rename, delete, preserved model badges, and runnable Python code blocks.
- **Custom Instructions & Chat Persona Tag:** Set persistent style, tone, or workflow rules in **Settings**, with automatic or custom persona badge labeling on chat cards (e.g., `CINEPAL (Persona)`).
- **Chat-First Smart Routing (`Auto / Chat / Script`):** Configure separate **Chat**, **Vision**, and **Script / Code** models per provider (or leave overrides blank to fall back to Chat), plus a **dedicated Image Generator provider** override (e.g., use Antigravity CLI for Chat/Script/Vision while routing AI Material textures through OpenRouter, OpenAI, or Gemini).
  - **Auto (Chat-First Handoff):** Answers general Q&A, learning questions (including *"no python code"*), and Idea Roller directly on your **Chat Model** — and automatically hands off to your **Script / Code Model** only when the Chat model detects you actually want runnable Python code (`<HANDOFF:SCRIPT>`).
  - **Manual Override (`Chat` / `Script`):** Switch the mode dropdown next to **Send** whenever you want to force a specific role.
  - **Attached Viewport Screenshots** → **Vision Model** (one-shot auto-untick)
  - **Ask AI to Fix** → **Script / Code Model**
  - **AI Material & Texture Generation** → **Dedicated Image Generator Provider + Image Gen Model**
- **AI Material & Texture Generator (`AI Material...`):** Generate seamless, flat-lit, orthographic PBR textures from natural text prompts with a live in-dialog preview, automatically saved to `<project>/tex/CinePal/` (or temp fallback for unsaved scenes). Builds and applies native Cinema 4D Standard/Physical materials (`c4d.Mmaterial` — Color or Emissive Luminance, optional Bump channel, Reflectance finish presets `Satin`/`Matte`/`Glossy`/`Metallic`/`Emissive`, and `TextureTag` projection/tiling) inside a single `Ctrl+Z` undo step.
- **Broad Provider Support:** OpenRouter, OpenAI, Anthropic, Google Gemini, DeepSeek, Ollama (Local), Custom OpenAI-Compatible endpoints, plus Subscription CLIs (**Antigravity `agy`**, **Claude Code**, **OpenAI Codex**).
- **Synced Live Quota & Balance Meters:** Real-time OpenRouter credit balance and Antigravity dual 5-hour / Weekly quota bars (`Gem` + `3P`) shared between Settings and the docked chat panel without redundant re-fetching.
- **MoGraph Idea Roller:** Generate 3 clickable starter prompts across 6 categories (`Any MoGraph`, `Cloner & Fields`, `Product Reveal`, `Abstract Loop`, `Text & Logo`, `Dynamics & Collisions`), with optional targeting of your currently selected C4D objects.
- **Scene Context & Viewport Vision:** Sends active Object Manager hierarchy, MoGraph Cloners/Effectors/Fields, active camera, and an optional `1024×576` hardware viewport snapshot.
- **Undoable Python Runner & Inline Code Cards:** Fenced `python` blocks render inside dark editor cards with per-block **Run** and **Copy** buttons. Scripts execute inside a single `Ctrl+Z` undo step; if an error occurs, click **Ask AI to Fix** to send the exact traceback back to your Script model.
- **Polished HiDPI Chat UI:** Crisp `GeClipMap` font sizing (`14 pt` / `15 pt` / `17 pt` + `Default (C4D UI)`), per-card `CINEPAL • Role · Model` badges, direct click-and-drag text selection + double-click word selection across all font modes (`Ctrl+C` / right-click copy), `Ctrl+Enter` send, silent CLI execution on Windows (`CREATE_NO_WINDOW` + `SW_HIDE`), and hot-reload support via **Extensions → Reload Python Plugins**.

---

## Companion Blender Bridge

> [!NOTE]
> **Looking for the Blender Bridge?** As of **CinePal `v0.3.0`**, we removed the built-in Blender Bridge from CinePal so it stays focused as a clean, standalone Cinema 4D AI assistant. If you want to send models or MoGraph animations between Cinema 4D and Blender, please download our dedicated two-way **[C4D to Blender](https://github.com/krisppy/c4d-to-blender)** add-on instead.

---

## Compatibility

| Application | Version | Support Status |
| :--- | :--- | :--- |
| **Cinema 4D** | **2023 – 2027** | **Supported** (live-verified on C4D 2027.1.0; Python 3 + defensive `getattr()` fallbacks) |
| **Cinema 4D** | **R23 – S26** | **Likely compatible** (Python 3; AI UI guidance targets the C4D 2024–2027 layout) |
| **Cinema 4D** | **S22 / R21 & older** | **Not supported** (requires Python 3; older C4D versions shipped with Python 2.7) |

> **OS Note:** Developed and live-verified on **Windows**. Core chat, scripting, and material features use standard cross-platform Python, while OS-level `Ctrl+Enter` / `Ctrl+C` hotkey helpers currently use Windows `user32` (macOS users can still use the **Send** / **Copy** buttons and right-click copy).

---

## Installation

1. Download `cinepal-c4d-v1.0.3.zip` from [Gumroad](https://pkrisppy.gumroad.com/l/hwknwe) or the [Releases](https://github.com/krisppy/CinePal/releases) page (or clone this repo) and extract the `cinepal_c4d` folder.
2. Open **Cinema 4D (2024–2027)** and go to **Edit → Preferences → Plugins → Search Paths**.
3. Click **Add Folder...** and select the `cinepal_c4d` folder, then restart Cinema 4D.
4. Open **Extensions → CinePal**, dock the panel in your layout, click **Settings...**, and configure your provider/models.

> **Note:** CinePal currently uses Maxon's local development Plugin ID (`1000001`). After editing plugin files, use **Extensions → Reload Python Plugins** to hot-reload without restarting Cinema 4D.

---

## Repository Structure

```text
CinePal/
├── assets/
│   └── cinepal-banner.png          # Project hero banner
└── cinepal_c4d/                    # Cinema 4D plugin (add folder to C4D Plugin Search Paths)
    ├── cinepal.pyp                 # CommandData entry point & hot-reload handler
    ├── res/
    │   └── icon.png                # Cinema 4D Extensions / palette icon (128x128)
    └── modules/
        ├── api_client.py           # Zero-dependency cloud API + CLI client
        ├── chat_history.py         # Local JSON multi-chat history persistence
        ├── config.py               # Persistent JSON settings + multi-model routing
        ├── context_c4d.py          # Scene/MoGraph context & viewport PNG capture
        ├── executor.py             # Undoable Python runner + traceback capture
        ├── materials_c4d.py        # AI texture saver & native C4D Mmaterial builder
        ├── prompts.py              # C4D 2027 system prompt + MoGraph Idea Roller
        └── ui_dialog.py            # Dockable GeDialog, ChatViewArea, AI Material & Settings UI
```

---

## Support, Feedback & Discussions

- **Bug Reports & Feature Requests:** Open a structured report in **[Issues](https://github.com/krisppy/CinePal/issues/new/choose)**.
- **Questions, Ideas & Show and Tell:** Join the community in **[Discussions](https://github.com/krisppy/CinePal/discussions)**.

---

## License

Released under the **GNU General Public License v3.0 (GPL-3.0-or-later)**. See [LICENSE](LICENSE) for details.
