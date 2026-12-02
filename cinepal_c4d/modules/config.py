"""JSON settings persistence for CinePal (Cinema 4D 2027).

Zero external dependencies. Persists provider settings, API keys, CLI paths,
chat context toggles, and Blender bridge options inside Cinema 4D's user
preferences directory.
"""

import copy
import json
import os
import re
import tempfile

PROVIDERS = [
    ("OPENROUTER", "OpenRouter"),
    ("OPENAI", "OpenAI"),
    ("ANTHROPIC", "Anthropic (Claude)"),
    ("GEMINI", "Google Gemini"),
    ("DEEPSEEK", "DeepSeek"),
    ("OLLAMA", "Ollama (Local)"),
    ("CLAUDE_CLI", "Claude Code CLI"),
    ("CODEX_CLI", "OpenAI Codex CLI"),
    ("ANTIGRAVITY_CLI", "Antigravity CLI (agy)"),
    ("CUSTOM", "Custom OpenAI-Compatible"),
]

IMAGE_PROVIDERS = [
    ("SAME", "Same as Main Provider"),
    ("ANTIGRAVITY_CLI", "Antigravity CLI (Subscription)"),
    ("CODEX_CLI", "OpenAI Codex CLI (Subscription)"),
    ("OPENROUTER", "OpenRouter"),
    ("OPENAI", "OpenAI"),
    ("GEMINI", "Google Gemini"),
    ("CUSTOM", "Custom OpenAI-Compatible"),
]

PROVIDER_DEFAULTS = {
    "OPENROUTER": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "anthropic/claude-sonnet-4",
        "image_model": "google/gemini-2.5-flash-image-preview",
    },
    "OPENAI": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4.1",
        "image_model": "gpt-image-1",
    },
    "ANTHROPIC": {
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-20250514",
        "image_model": "",
    },
    "GEMINI": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
        "image_model": "gemini-2.5-flash-image",
    },
    "DEEPSEEK": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "image_model": "",
    },
    "OLLAMA": {
        "base_url": "http://localhost:11434/v1",
        "model": "qwen2.5-coder:7b",
        "image_model": "",
    },
    "CLAUDE_CLI": {
        "base_url": "",
        "model": "sonnet",
        "image_model": "",
    },
    "CODEX_CLI": {
        "base_url": "",
        "model": "gpt-5-codex",
        "image_model": "codex-image-generator",
    },
    "ANTIGRAVITY_CLI": {
        "base_url": "",
        "model": "gemini-4-neon-medium",
        "image_model": "antigravity-image-generator",
    },
    "CUSTOM": {
        "base_url": "http://localhost:8000/v1",
        "model": "",
        "image_model": "",
    },
}


def default_bridge_dir():
    """Return the default temporary directory for C4D -> Blender bridge exports."""
    return os.path.join(tempfile.gettempdir(), "CinePalBridge")


def default_config():
    """Build a fresh default CinePal configuration dictionary."""
    return {
        "provider": "OPENROUTER",
        "image_provider": "SAME",      # "SAME" or dedicated provider key (e.g. "OPENROUTER", "OPENAI", "GEMINI")
        "providers": {
            key: {
                "api_key": "",
                "base_url": val["base_url"],
                "model": val["model"],          # legacy alias kept in sync with chat_model
                "chat_model": val["model"],     # general chat & MoGraph Idea Roller
                "vision_model": "",             # blank = fall back to chat_model
                "code_model": "",               # blank = fall back to chat_model
                "image_model": val.get("image_model", ""),  # AI texture / material image gen
            }
            for key, val in PROVIDER_DEFAULTS.items()
        },
        "attach_scene_context": True,
        "attach_viewport": False,
        "route_mode": "auto",          # "auto" | "chat" | "script"
        "response_style": "balanced",  # "concise" | "balanced" | "detailed"
        "chat_font_size": 14,          # 0=Default (C4D UI), 14, 15, 17 pt
        "custom_instructions": "",
        "persona_tag": "",
        "last_chat_id": "",
        "bridge_host": "127.0.0.1",
        "bridge_port": 19895,
        "bridge_export_dir": default_bridge_dir(),
        "bridge_scope": "selected",   # "selected" | "scene"
        "bridge_format": "abc",       # "abc" | "usdc"
        "bridge_range": "preview",    # "current" | "preview" | "timeline"
        "bridge_scale_factor": 0.01,  # C4D cm -> Blender m
    }


def get_config_path():
    """Resolve the persistent JSON config path in C4D's prefs directory."""
    try:
        import c4d  # type: ignore

        prefs_dir = c4d.storage.GeGetC4DPath(c4d.C4D_PATH_PREFS)
        if prefs_dir:
            os.makedirs(prefs_dir, exist_ok=True)
            return os.path.join(prefs_dir, "cinepal_config.json")
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), ".cinepal_config.json")


def load_config(path=None):
    """Load CinePal settings from JSON, filling in any missing defaults."""
    cfg = default_config()
    cfg_path = path or get_config_path()
    if not os.path.isfile(cfg_path):
        return cfg

    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            return cfg

        for key, default_val in cfg.items():
            if key == "providers":
                continue
            if key in raw and raw[key] is not None:
                cfg[key] = raw[key]

        raw_providers = raw.get("providers")
        if isinstance(raw_providers, dict):
            for prov_key, prov_defaults in cfg["providers"].items():
                saved_prov = raw_providers.get(prov_key)
                if isinstance(saved_prov, dict):
                    merged = copy.deepcopy(prov_defaults)
                    for field in ("api_key", "base_url", "model", "chat_model", "vision_model", "code_model", "image_model"):
                        if field in saved_prov and saved_prov[field] is not None:
                            merged[field] = str(saved_prov[field])
                    # Migrate legacy single-model configs cleanly
                    if not saved_prov.get("chat_model") and saved_prov.get("model"):
                        merged["chat_model"] = str(saved_prov["model"])
                    merged["model"] = merged["chat_model"]
                    cfg["providers"][prov_key] = merged
    except Exception:
        return cfg

    return cfg


def save_config(cfg, path=None):
    """Persist CinePal settings atomically to JSON."""
    cfg_path = path or get_config_path()
    parent = os.path.dirname(os.path.abspath(cfg_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = cfg_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
    os.replace(tmp_path, cfg_path)
    return cfg_path


def get_provider_models(cfg, provider=None):
    """Return dict {'chat': str, 'vision': str, 'code': str, 'image': str} for a provider."""
    prov = str(provider or cfg.get("provider") or "OPENROUTER").upper()
    providers = cfg.get("providers") or {}
    entry = providers.get(prov) or PROVIDER_DEFAULTS.get(prov) or {}
    defaults = PROVIDER_DEFAULTS.get(prov, {"base_url": "", "model": "", "image_model": ""})
    chat_m = str(entry.get("chat_model") or entry.get("model") or defaults.get("model") or "").strip()
    vision_m = str(entry.get("vision_model") or "").strip()
    code_m = str(entry.get("code_model") or "").strip()
    if "image_model" in entry and entry.get("image_model") is not None:
        image_m = str(entry.get("image_model") or "").strip()
    else:
        image_m = str(defaults.get("image_model") or "").strip()
    return {
        "chat": chat_m,
        "vision": vision_m,
        "code": code_m,
        "image": image_m,
    }


def get_active_provider_settings(cfg):
    """Return (provider, base_url, api_key, chat_model) for the active provider."""
    provider = str(cfg.get("provider") or "OPENROUTER").upper()
    providers = cfg.get("providers") or {}
    entry = providers.get(provider) or PROVIDER_DEFAULTS.get(provider) or {}
    defaults = PROVIDER_DEFAULTS.get(provider, {"base_url": "", "model": ""})
    base_url = str(entry.get("base_url") if entry.get("base_url") is not None else defaults["base_url"])
    api_key = str(entry.get("api_key") or "")
    models = get_provider_models(cfg, provider)
    return provider, base_url, api_key, models["chat"]


def get_image_provider_settings(cfg):
    """Return (provider, base_url, api_key, image_model) honoring dedicated `image_provider` override."""
    main_prov = str(cfg.get("provider") or "OPENROUTER").upper()
    img_prov = str(cfg.get("image_provider") or "SAME").upper()
    eff_prov = main_prov if (img_prov == "SAME" or img_prov not in PROVIDER_DEFAULTS) else img_prov
    providers = cfg.get("providers") or {}
    entry = providers.get(eff_prov) or PROVIDER_DEFAULTS.get(eff_prov) or {}
    defaults = PROVIDER_DEFAULTS.get(eff_prov, {"base_url": "", "model": "", "image_model": ""})
    base_url = str(entry.get("base_url") if entry.get("base_url") is not None else defaults["base_url"])
    api_key = str(entry.get("api_key") or "")
    models = get_provider_models(cfg, eff_prov)
    return eff_prov, base_url, api_key, models["image"]


def get_model_for_task(cfg, task="chat"):
    """Resolve (provider, base_url, api_key, model, role_label) for 'chat', 'vision', 'code', or 'image'."""
    t = str(task or "chat").lower()
    if t == "image":
        img_prov, img_url, img_key, img_model = get_image_provider_settings(cfg)
        return img_prov, img_url, img_key, img_model, "Image"
    provider, base_url, api_key, chat_m = get_active_provider_settings(cfg)
    models = get_provider_models(cfg, provider)
    if t == "vision":
        return provider, base_url, api_key, (models["vision"] or chat_m), "Vision"
    if t in ("code", "script"):
        return provider, base_url, api_key, (models["code"] or chat_m), "Script"
    return provider, base_url, api_key, chat_m, "Chat"


_RE_PERSONA_STYLE = re.compile(
    r"\bin\s+(?:a\s+|an\s+|the\s+)?(.+?)\s+(?:style|mode|voice|tone|persona)\b",
    re.IGNORECASE,
)
_RE_PERSONA_LIKE = re.compile(
    r"\b(?:reply|respond|talk|speak|act|answer|write)\s+(?:like|as)\s+(?:a\s+|an\s+|the\s+)?([^,\.\-\n;]+)",
    re.IGNORECASE,
)
_RE_PERSONA_CUT = re.compile(
    r"\b(?:inspecting|narrating|treating|sailing|reviewing|teaching|analyzing|motivating|talking|speaking|explaining|guiding|helping|who|that|from|with|about|while|when)\b.*$",
    re.IGNORECASE,
)


def get_active_persona_tag(cfg):
    """Return the active persona label for chat headers, e.g. 'Snoop Dogg' -> 'CINEPAL (Snoop Dogg)'."""
    if not isinstance(cfg, dict):
        return ""
    explicit = str(cfg.get("persona_tag") or "").strip()
    if explicit:
        return explicit[:28]

    ci = str(cfg.get("custom_instructions") or "").strip()
    if not ci:
        return ""

    candidate = ""
    m = _RE_PERSONA_STYLE.search(ci)
    if m:
        candidate = m.group(1)
    else:
        m = _RE_PERSONA_LIKE.search(ci)
        if m:
            candidate = m.group(1)

    if not candidate:
        return ""

    candidate = _RE_PERSONA_CUT.sub("", candidate).strip(" \t\r\n'\"-:,.;()")
    candidate = re.sub(r"\s+(?:style|mode|voice|tone|persona)$", "", candidate, flags=re.IGNORECASE).strip()
    words = candidate.split()
    if not words or len(words) > 4:
        return ""
    if candidate.islower():
        candidate = " ".join(w.capitalize() for w in words)
    return candidate[:28]
