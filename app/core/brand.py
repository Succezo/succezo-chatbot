"""Succezo brand identity — the single source of truth.

Every surface that names, colours or signs the product reads from
here (or, for the static widget JS and the Streamlit theme module,
from values that mirror these exactly), so the brand is blended into
the code rather than bolted on as a separate skin:

- ``BRAND`` / ``PRODUCT`` / ``TAGLINE``: API title, /health, Server
  header, Streamlit page titles, widget defaults, README and docs.
- ``COLORS``: the Succezo palette — deep navy blue, peacock green and
  sunrise deep orange — used as the default theme accent blend.
- ``ACCENTS``: the selectable accent themes. ``succezo_blend`` is the
  default (navy primary, peacock secondary, orange highlight);
  ``navy``, ``peacock`` and ``sunrise`` are the same palette with one
  colour pushed to the front, for operators who want a stronger single
  colour.

Changing the brand means changing this file (and the two mirrors that
cannot import Python: frontend/theme.py loads this file directly, and
app/widget/widget.js hardcodes the same defaults with a comment
pointing here). The operator's *app title* setting can still rename
the product in the UI, but the Succezo wordmark and footer stay.
"""

from __future__ import annotations

BRAND = "Succezo"
PRODUCT = "Succezo RAG Chatbot"
TAGLINE = "Enterprise RAG, beautifully grounded."
SERVER_HEADER = "SuccezoRAG"

# Deep navy blue, peacock green, sunrise deep orange.
COLORS = {
    "navy": "#0A1F44",
    "navy_deep": "#071426",
    "navy_surface": "#0E2247",
    "peacock": "#0E7C7B",
    "peacock_bright": "#12A5A4",
    "sunrise": "#FF6B1A",
    "sunrise_deep": "#E85D04",
    "gold": "#E8B84B",
}

ACCENTS = {
    "succezo_blend": {
        "primary": COLORS["navy"],
        "secondary": COLORS["peacock"],
        "accent": COLORS["sunrise"],
        "gradient": "linear-gradient(90deg, #0A1F44, #0E7C7B, #FF6B1A)",
    },
    "navy": {
        "primary": COLORS["navy"],
        "secondary": "#274B8F",
        "accent": COLORS["peacock"],
        "gradient": "linear-gradient(90deg, #071426, #0A1F44, #274B8F)",
    },
    "peacock": {
        "primary": COLORS["peacock"],
        "secondary": COLORS["navy"],
        "accent": COLORS["sunrise"],
        "gradient": "linear-gradient(90deg, #0E7C7B, #12A5A4, #0A1F44)",
    },
    "sunrise": {
        "primary": COLORS["sunrise_deep"],
        "secondary": COLORS["sunrise"],
        "accent": COLORS["peacock"],
        "gradient": "linear-gradient(90deg, #E85D04, #FF6B1A, #0E7C7B)",
    },
}

DEFAULT_THEME_MODE = "dark"  # dark | light | system
DEFAULT_ACCENT = "succezo_blend"
DEFAULT_DENSITY = "comfortable"  # comfortable | compact
DEFAULT_MOTION = "on"  # on | reduced


def brand_info(version: str) -> dict:
    return {
        "brand": BRAND,
        "product": PRODUCT,
        "tagline": TAGLINE,
        "version": version,
        "colors": COLORS,
        "accents": list(ACCENTS),
        "default_theme": {
            "mode": DEFAULT_THEME_MODE,
            "accent": DEFAULT_ACCENT,
            "density": DEFAULT_DENSITY,
            "motion": DEFAULT_MOTION,
        },
    }
