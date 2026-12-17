"""Succezo premium theme for every Streamlit page — one shared module,
not a copy pasted into each page.

Brand values come from app/core/brand.py, loaded directly from disk
(the frontend runs as scripts, so a normal ``from app.core.brand``
import is not on its path). If that file cannot be loaded (e.g. a
frontend-only checkout), the same values are hardcoded as a fallback
so pages never crash for a theme.

What the operator can customise (Settings / Admin, stored as DB
overrides, no restart):
- mode: ``dark`` (default), ``light``, ``system`` (follows the OS via
  prefers-color-scheme). The old ``theme`` key (light/dark) is still
  honoured as a fallback for settings saved before v1.6.
- accent: ``succezo_blend`` (default — navy primary, peacock
  secondary, sunrise highlight), ``navy``, ``peacock``, ``sunrise``.
- density: ``comfortable`` (default) / ``compact``.
- motion: ``on`` (default) / ``reduced`` (also honoured from the OS
  prefers-reduced-motion media query, regardless of the setting).

Contrast isolation is deliberate, not decorative: in each mode the
page background, the card surface and the second surface are three
different steps, text is near-black on light and near-white on dark,
and cards are separated by a real border plus a soft shadow, so text
and controls never bleed into each other. Animations are small and
luxury-leaning — a slow sheen on the brand rule, a gentle rise on
cards and buttons, a fade-slide for chat messages — never bouncy or
distracting, and fully disabled when motion is reduced.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

_FALLBACK_ACCENTS = {
    "succezo_blend": {
        "primary": "#0A1F44",
        "secondary": "#0E7C7B",
        "accent": "#FF6B1A",
        "gradient": "linear-gradient(90deg, #0A1F44, #0E7C7B, #FF6B1A)",
    },
    "navy": {
        "primary": "#0A1F44",
        "secondary": "#274B8F",
        "accent": "#0E7C7B",
        "gradient": "linear-gradient(90deg, #071426, #0A1F44, #274B8F)",
    },
    "peacock": {
        "primary": "#0E7C7B",
        "secondary": "#0A1F44",
        "accent": "#FF6B1A",
        "gradient": "linear-gradient(90deg, #0E7C7B, #12A5A4, #0A1F44)",
    },
    "sunrise": {
        "primary": "#E85D04",
        "secondary": "#FF6B1A",
        "accent": "#0E7C7B",
        "gradient": "linear-gradient(90deg, #E85D04, #FF6B1A, #0E7C7B)",
    },
}


def _load_brand() -> tuple[str, dict]:
    """Return (brand_name, accents) from app/core/brand.py, or fallback."""
    try:
        import importlib.util

        path = Path(__file__).resolve().parent.parent / "app" / "core" / "brand.py"
        spec = importlib.util.spec_from_file_location("succezo_brand", path)
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return str(mod.BRAND), dict(mod.ACCENTS)
    except Exception:
        pass
    return "Succezo", dict(_FALLBACK_ACCENTS)


BRAND, ACCENTS = _load_brand()

_DARK = {
    "bg": "#071426",
    "surface": "#0E2247",
    "surface2": "#132E5E",
    "text": "#F2F5FA",
    "muted": "#B8C4D8",
    "border": "rgba(255, 255, 255, 0.14)",
    "shadow": "0 10px 30px rgba(0, 0, 0, 0.35)",
}
_LIGHT = {
    "bg": "#F6F8FC",
    "surface": "#FFFFFF",
    "surface2": "#EEF2F9",
    "text": "#0A1F44",
    "muted": "#4A5A75",
    "border": "rgba(10, 31, 68, 0.12)",
    "shadow": "0 10px 30px rgba(10, 31, 68, 0.10)",
}


def resolve_theme(overrides: dict) -> dict:
    """Normalise raw settings overrides into a theme dict."""
    mode = overrides.get("theme_mode") or overrides.get("theme") or "dark"
    if mode not in ("dark", "light", "system"):
        mode = "dark"
    accent = overrides.get("accent") or "succezo_blend"
    if accent not in ACCENTS:
        accent = "succezo_blend"
    density = overrides.get("density") or "comfortable"
    if density not in ("comfortable", "compact"):
        density = "comfortable"
    motion = overrides.get("motion") or "on"
    if motion not in ("on", "reduced"):
        motion = "on"
    return {"mode": mode, "accent": accent, "density": density, "motion": motion}


def _surface_css(palette: dict, accent: dict, pad: str) -> str:
    # Kept as short joined fragments so ruff's 100-char limit holds;
    # the joined result is the same CSS as a single long block.
    parts = [
        f'[data-testid="stAppViewContainer"] {{ background: {palette["bg"]};',
        f"color: {palette['text']}; }}",
        '[data-testid="stAppViewContainer"] h1,',
        '[data-testid="stAppViewContainer"] h2,',
        f'[data-testid="stAppViewContainer"] h3 {{ color: {palette["text"]};',
        "font-family: Georgia, 'Times New Roman', serif; }}",
        '[data-testid="stAppViewContainer"] p,',
        '[data-testid="stAppViewContainer"] label,',
        f'[data-testid="stAppViewContainer"] span {{ color: {palette["text"]}; }}',
        f'[data-testid="stSidebar"] {{ background: {palette["surface"]};',
        f"border-right: 1px solid {palette['border']}; }}",
        f'[data-testid="stSidebar"] * {{ color: {palette["text"]}; }}',
        'div[data-testid="stExpander"], div[data-testid="stForm"] {',
        f"background: {palette['surface']};",
        f"border: 1px solid {palette['border']}; border-radius: 14px;",
        f"box-shadow: {palette['shadow']}; padding: {pad}; }}",
        'div[data-testid="stChatMessage"] {',
        f"background: {palette['surface']};",
        f"border: 1px solid {palette['border']}; border-radius: 14px;",
        f"box-shadow: {palette['shadow']}; }}",
        ".stButton > button, .stDownloadButton > button {",
        f"background: {accent['primary']}; color: #ffffff;",
        f"border: 1px solid {palette['border']}; border-radius: 10px;",
        "transition: transform .18s ease, box-shadow .18s ease; }",
        ".stButton > button:hover, .stDownloadButton > button:hover {",
        f"transform: translateY(-1px); box-shadow: {palette['shadow']};",
        f"border-color: {accent['accent']}; }}",
        f"a {{ color: {accent['secondary']}; }}",
        ".succezo-wordmark {",
        "font-family: Georgia, 'Times New Roman', serif;",
        "font-size: 26px; font-weight: 700; letter-spacing: 0.06em;",
        f"background: {accent['gradient']};",
        "-webkit-background-clip: text; background-clip: text;",
        "color: transparent; }",
        ".succezo-rule { height: 3px; border-radius: 2px;",
        f"background: {accent['gradient']}; margin: 4px 0 16px 0; }}",
        f".succezo-footer {{ color: {palette['muted']}; font-size: 12px;",
        "text-align: center; padding: 18px 0 4px 0; }",
    ]
    return " ".join(parts)


def theme_css(theme: dict) -> str:
    """Full <style> CSS for a resolved theme. System mode uses a
    prefers-color-scheme media query so the OS choice wins."""
    accent = ACCENTS[theme["accent"]]
    pad = "16px" if theme["density"] == "comfortable" else "10px"
    motion_css = ""
    if theme["motion"] == "on":
        motion_css = (
            "@keyframes succezoFadeUp { from { opacity: 0;"
            " transform: translateY(8px); } to { opacity: 1;"
            " transform: translateY(0); } }"
            "@keyframes succezoSheen { 0% { background-position: 0% 50%; }"
            " 50% { background-position: 100% 50%; }"
            " 100% { background-position: 0% 50%; } }"
            'div[data-testid="stChatMessage"]'
            " { animation: succezoFadeUp .35s ease both; }"
            'div[data-testid="stExpander"]:hover'
            " { transform: translateY(-2px); transition: transform .18s ease; }"
            ".succezo-rule { background-size: 200% 100%;"
            " animation: succezoSheen 9s ease infinite; }"
            "@media (prefers-reduced-motion: reduce)"
            " { * { animation: none !important;"
            " transition: none !important; } }"
        )
    else:
        motion_css = " * { animation: none !important; transition: none !important; } "
    if theme["mode"] == "system":
        return (
            "<style>"
            + _surface_css(_LIGHT, accent, pad)
            + "@media (prefers-color-scheme: dark) {"
            + _surface_css(_DARK, accent, pad)
            + "}"
            + motion_css
            + "</style>"
        )
    palette = _DARK if theme["mode"] == "dark" else _LIGHT
    return "<style>" + _surface_css(palette, accent, pad) + motion_css + "</style>"


def get_theme_overrides() -> dict:
    """Fetch /settings overrides without stopping the page on failure
    (pages other than Chat must still render with defaults offline)."""
    try:
        from api_client import get

        return get("/settings").get("overrides", {})
    except Exception:
        return {}


def apply_theme(overrides: dict | None = None) -> dict:
    """Inject the theme CSS and the Succezo wordmark rule. Returns the
    resolved theme so pages can also use it for their own copy."""
    theme = resolve_theme(overrides if overrides is not None else get_theme_overrides())
    st.markdown(theme_css(theme), unsafe_allow_html=True)
    st.markdown(
        f'<div class="succezo-wordmark">{BRAND}</div><div class="succezo-rule"></div>',
        unsafe_allow_html=True,
    )
    return theme


def footer() -> None:
    st.markdown(
        '<div class="succezo-footer">'
        f"Powered by {BRAND} · Enterprise RAG, beautifully grounded."
        "</div>",
        unsafe_allow_html=True,
    )


def theme_bar(overrides: dict) -> None:
    """Quick theme switcher (mode / accent / density / motion) that
    saves to /settings and reruns. Used on Chat and Settings pages."""
    from api_client import put

    theme = resolve_theme(overrides)
    with st.expander("🎨 Theme — Succezo", expanded=False):
        col1, col2, col3, col4 = st.columns(4)
        mode = col1.selectbox(
            "Mode",
            ["dark", "light", "system"],
            index=["dark", "light", "system"].index(theme["mode"]),
            key="theme-mode-bar",
        )
        accent = col2.selectbox(
            "Accent",
            list(ACCENTS),
            index=list(ACCENTS).index(theme["accent"]),
            key="theme-accent-bar",
        )
        density = col3.selectbox(
            "Density",
            ["comfortable", "compact"],
            index=["comfortable", "compact"].index(theme["density"]),
            key="theme-density-bar",
        )
        motion = col4.selectbox(
            "Motion",
            ["on", "reduced"],
            index=["on", "reduced"].index(theme["motion"]),
            key="theme-motion-bar",
        )
        if st.button("Save theme", key="theme-save-bar"):
            put(
                "/settings",
                {
                    "theme_mode": mode,
                    "theme": mode if mode in ("dark", "light") else "dark",
                    "accent": accent,
                    "density": density,
                    "motion": motion,
                },
            )
            st.rerun()
