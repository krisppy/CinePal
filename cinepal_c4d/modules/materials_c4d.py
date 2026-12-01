"""Native Cinema 4D 2027 Standard/Physical Material & AI Texture Builder for CinePal.

Zero external dependencies. Handles:
- Texture-optimized prompt construction (seamless/tileable orthographic lighting)
- Saving generated image bytes into the active C4D project's `tex/CinePal/` folder
  (or a temp fallback folder for unsaved scenes)
- Creating native `c4d.Mmaterial` shaders (Color/Luminance, Bump, Reflectance)
  and assigning `c4d.TextureTag` to selected objects inside a single Undo step.
"""

import os
import re
import tempfile
import time

IMAGE_ASPECT_RATIOS = [
    ("1:1", "1:1 (Square Texture)"),
    ("16:9", "16:9 (Widescreen / Backdrop)"),
    ("4:3", "4:3"),
    ("9:16", "9:16 (Vertical)"),
]

MATERIAL_FINISHES = [
    ("satin", "Satin (Balanced)"),
    ("matte", "Matte / Rough"),
    ("glossy", "Glossy / Polished"),
    ("metallic", "Metallic / Brushed"),
    ("emissive", "Emissive / Glow (Luminance)"),
]

TEXTURE_PROJECTIONS = [
    ("cubic", "Cubic (Auto-Tile)"),
    ("uvw", "UVW Mapping"),
    ("spherical", "Spherical"),
    ("flat", "Flat"),
]

_FINISH_PRESETS = {
    "satin": {"roughness": 0.38, "specular": 0.35, "bump": 0.18, "metallic": False, "emissive": False},
    "matte": {"roughness": 0.78, "specular": 0.12, "bump": 0.25, "metallic": False, "emissive": False},
    "glossy": {"roughness": 0.10, "specular": 0.65, "bump": 0.10, "metallic": False, "emissive": False},
    "metallic": {"roughness": 0.24, "specular": 0.85, "bump": 0.15, "metallic": True, "emissive": False},
    "emissive": {"roughness": 0.50, "specular": 0.0, "bump": 0.08, "metallic": False, "emissive": True},
}


def build_texture_prompt(user_prompt, finish_key="satin", seamless=True):
    """Wrap a user material description in a clean 3D texture-generation prompt."""
    desc = (user_prompt or "").strip()
    if not desc:
        return ""

    parts = [
        f"High-resolution 3D PBR surface texture of {desc}.",
        "Flat top-down orthographic view, edge-to-edge full-frame texture with no borders, frames, or text.",
    ]
    if seamless:
        parts.append("Seamlessly tileable pattern on all four edges (no visible seams when repeated).")
    if finish_key == "emissive":
        parts.append("Rich self-illuminated graphic/emissive surface detail suitable for a luminance map.")
    else:
        parts.append("Even, flat, diffused studio lighting with no directional shadows, highlights, or perspective distortion.")
    return " ".join(parts)


def derive_material_name(user_prompt, explicit_name=""):
    """Build a readable Cinema 4D material name from explicit input or the prompt."""
    clean = (explicit_name or "").strip()
    if clean:
        return clean[:48]
    words = re.findall(r"[A-Za-z0-9]+", (user_prompt or "").strip())
    if not words:
        return "AI Material"
    title = " ".join(w.capitalize() for w in words[:4])
    return f"AI {title}"[:48]


def _slugify(name):
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "ai_texture").strip()).strip("_").lower()
    return (slug[:40] or "ai_texture")


def resolve_textures_dir(doc=None):
    """Resolve `<doc_path>/tex/CinePal` for saved C4D documents, else `<temp>/CinePalTextures`."""
    doc_dir = ""
    if doc is not None:
        try:
            doc_dir = str(doc.GetDocumentPath() or "").strip()
        except Exception:
            doc_dir = ""
    if doc_dir and os.path.isdir(doc_dir):
        tex_dir = os.path.join(doc_dir, "tex", "CinePal")
    else:
        tex_dir = os.path.join(tempfile.gettempdir(), "CinePalTextures")
    os.makedirs(tex_dir, exist_ok=True)
    return tex_dir


def save_texture_bytes(img_bytes, ext="png", mat_name="AI Material", doc=None):
    """Save generated image bytes to disk and return the absolute file path."""
    if not img_bytes:
        raise ValueError("No image bytes to save.")
    clean_ext = (ext or "png").lstrip(".").lower()
    if clean_ext not in ("png", "jpg", "jpeg", "webp"):
        clean_ext = "png"
    tex_dir = resolve_textures_dir(doc=doc)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    fname = f"{_slugify(mat_name)}_{stamp}.{clean_ext}"
    out_path = os.path.join(tex_dir, fname)
    with open(out_path, "wb") as fh:
        fh.write(img_bytes)
    return out_path


def _configure_reflectance(mat, preset):
    """Safely configure the primary Reflectance layer on a Standard/Physical C4D material."""
    try:
        import c4d  # type: ignore

        if preset.get("emissive"):
            mat[c4d.MATERIAL_USE_REFLECTION] = False
            return

        mat[c4d.MATERIAL_USE_REFLECTION] = True
        layer = mat.GetReflectionLayerIndex(0)
        if layer is None:
            layer = mat.AddReflectionLayer()
        if layer is None:
            return
        data_id = layer.GetDataID()

        rough_id = getattr(c4d, "REFLECTION_LAYER_MAIN_VALUE_ROUGHNESS", None)
        if rough_id is not None:
            mat[data_id + rough_id] = float(preset.get("roughness", 0.38))

        spec_id = getattr(c4d, "REFLECTION_LAYER_MAIN_VALUE_SPECULAR", None)
        if spec_id is not None:
            mat[data_id + spec_id] = float(preset.get("specular", 0.35))

        refl_id = getattr(c4d, "REFLECTION_LAYER_MAIN_VALUE_REFLECTION", None)
        if refl_id is not None and preset.get("metallic"):
            mat[data_id + refl_id] = 0.85

        fresnel_id = getattr(c4d, "REFLECTION_LAYER_FRESNEL_MODE", None)
        if fresnel_id is not None:
            if preset.get("metallic"):
                cond_mode = getattr(c4d, "REFLECTION_FRESNEL_CONDUCTOR", None)
                if cond_mode is not None:
                    mat[data_id + fresnel_id] = cond_mode
            else:
                diel_mode = getattr(c4d, "REFLECTION_FRESNEL_DIELECTRIC", None)
                if diel_mode is not None:
                    mat[data_id + fresnel_id] = diel_mode
    except Exception:
        pass


def create_c4d_material_from_texture(
    doc,
    image_path,
    mat_name="AI Material",
    finish_key="satin",
    add_bump=True,
    bump_strength=None,
    assign_to_selected=True,
    projection="cubic",
    tiles=1.0,
):
    """Create a native Cinema 4D Standard/Physical Material from an image file (single Undo step).

    Must be called on Cinema 4D's main thread.
    Returns (ok, status_message, final_material_name, assigned_count).
    """
    import c4d  # type: ignore

    if doc is None:
        doc = c4d.documents.GetActiveDocument()
    if doc is None:
        return False, "No active Cinema 4D document.", "", 0
    if not image_path or not os.path.isfile(image_path):
        return False, f"Texture file not found: {image_path}", "", 0

    preset = _FINISH_PRESETS.get(str(finish_key or "satin").lower(), _FINISH_PRESETS["satin"])
    final_name = (mat_name or "AI Material").strip() or "AI Material"
    undo_new = getattr(c4d, "UNDOTYPE_NEWOBJ", getattr(c4d, "UNDOTYPE_NEW", 0))

    doc.StartUndo()
    try:
        mat = c4d.BaseMaterial(c4d.Mmaterial)
        if mat is None:
            return False, "Failed to allocate c4d.Mmaterial.", "", 0
        mat.SetName(final_name)

        if preset.get("emissive"):
            mat[c4d.MATERIAL_USE_COLOR] = False
            mat[c4d.MATERIAL_USE_LUMINANCE] = True
            lum_shader = c4d.BaseShader(c4d.Xbitmap)
            lum_shader[c4d.BITMAPSHADER_FILENAME] = image_path
            mat.InsertShader(lum_shader)
            mat[c4d.MATERIAL_LUMINANCE_SHADER] = lum_shader
        else:
            mat[c4d.MATERIAL_USE_COLOR] = True
            color_shader = c4d.BaseShader(c4d.Xbitmap)
            color_shader[c4d.BITMAPSHADER_FILENAME] = image_path
            mat.InsertShader(color_shader)
            mat[c4d.MATERIAL_COLOR_SHADER] = color_shader

        if add_bump:
            mat[c4d.MATERIAL_USE_BUMP] = True
            bump_shader = c4d.BaseShader(c4d.Xbitmap)
            bump_shader[c4d.BITMAPSHADER_FILENAME] = image_path
            mat.InsertShader(bump_shader)
            mat[c4d.MATERIAL_BUMP_SHADER] = bump_shader
            b_str = float(preset.get("bump", 0.18)) if bump_strength is None else float(bump_strength)
            mat[c4d.MATERIAL_BUMP_STRENGTH] = max(0.0, min(1.0, b_str))
        else:
            mat[c4d.MATERIAL_USE_BUMP] = False

        _configure_reflectance(mat, preset)

        doc.InsertMaterial(mat)
        doc.AddUndo(undo_new, mat)

        assigned = 0
        if assign_to_selected:
            flags = getattr(c4d, "GETACTIVEOBJECTFLAGS_NONE", 0)
            sel_objs = doc.GetActiveObjects(flags) or []
            proj_map = {
                "cubic": getattr(c4d, "TEXTURETAG_PROJECTION_CUBIC", 3),
                "uvw": getattr(c4d, "TEXTURETAG_PROJECTION_UVW", 6),
                "spherical": getattr(c4d, "TEXTURETAG_PROJECTION_SPHERICAL", 0),
                "flat": getattr(c4d, "TEXTURETAG_PROJECTION_FLAT", 2),
            }
            proj_id = proj_map.get(str(projection or "cubic").lower(), getattr(c4d, "TEXTURETAG_PROJECTION_CUBIC", 3))
            tile_val = max(0.05, float(tiles or 1.0))
            for obj in sel_objs:
                ttag = c4d.TextureTag()
                ttag.SetMaterial(mat)
                ttag[c4d.TEXTURETAG_PROJECTION] = proj_id
                if hasattr(c4d, "TEXTURETAG_TILESX"):
                    ttag[c4d.TEXTURETAG_TILESX] = tile_val
                if hasattr(c4d, "TEXTURETAG_TILESY"):
                    ttag[c4d.TEXTURETAG_TILESY] = tile_val
                obj.InsertTag(ttag)
                doc.AddUndo(undo_new, ttag)
                assigned += 1

        try:
            mat.Update(True, True)
        except Exception:
            pass
    finally:
        doc.EndUndo()

    c4d.EventAdd()

    if assigned > 0:
        msg = f"Created '{final_name}' and applied to {assigned} object(s) (Ctrl+Z to undo)."
    else:
        msg = f"Created material '{final_name}' in Material Manager (Ctrl+Z to undo)."
    return True, msg, final_name, assigned
