"""Settings page: every important behaviour, persisted, no restart needed."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st  # noqa: E402
from api_client import get, post, put  # noqa: E402
from theme import apply_theme, footer, theme_bar  # noqa: E402

st.set_page_config(page_title="Settings", layout="wide")
st.title("⚙️ Settings")
st.caption(
    "Changes are saved as UI overrides in the database and take effect "
    "on the next request — no server restart."
)

try:
    overrides = get("/settings").get("overrides", {})
except Exception as e:
    st.error(f"Backend not reachable: {e}")
    st.stop()
apply_theme(overrides)
theme_bar(overrides)
with st.form("settings"):
    st.subheader("Generation")
    temperature = st.slider("Temperature", 0.0, 2.0, float(overrides.get("temperature", 0.7)), 0.05)
    top_p = st.slider("Top-p", 0.0, 1.0, float(overrides.get("top_p", 0.9)), 0.05)
    max_tokens = st.slider("Max tokens", 16, 4096, int(overrides.get("max_tokens", 512)), 16)
    system_prompt = st.text_area(
        "System prompt", overrides.get("system_prompt", "You are a helpful assistant.")
    )
    st.subheader("Retrieval")
    mode = st.selectbox(
        "Default mode",
        ["rag", "rag_strict", "chat"],
        index=["rag", "rag_strict", "chat"].index(overrides.get("mode", "rag")),
    )
    retrieval_top_k = st.slider("Retrieval top_k", 1, 20, int(overrides.get("retrieval_top_k", 5)))
    use_mmr = st.checkbox("MMR diversification", bool(overrides.get("retrieval_use_mmr", True)))
    rerank = st.checkbox(
        "Cross-encoder reranking (needs sentence-transformers)",
        bool(overrides.get("retrieval_rerank", False)),
    )
    st.subheader("Appearance / branding")
    title = st.text_input("App title", overrides.get("title", "Succezo"))
    welcome = st.text_input(
        "Welcome message",
        overrides.get(
            "welcome_message", "Welcome to Succezo — ask anything about your documents and data."
        ),
    )
    # Full theme controls live in the theme bar above; the form keeps
    # the legacy single theme field for compatibility with older
    # saved settings (it is overridden by theme_mode when set).
    theme = st.selectbox(
        "Theme (legacy, use the theme bar above for system mode)",
        ["light", "dark"],
        index=["light", "dark"].index(overrides.get("theme", "dark")),
    )
    if st.form_submit_button("Save settings"):
        put(
            "/settings",
            {
                "temperature": temperature,
                "top_p": top_p,
                "max_tokens": max_tokens,
                "system_prompt": system_prompt,
                "mode": mode,
                "retrieval_top_k": retrieval_top_k,
                "retrieval_use_mmr": use_mmr,
                "retrieval_rerank": rerank,
                "title": title,
                "welcome_message": welcome,
                "theme": theme,
            },
        )
        st.success("Saved — takes effect immediately.")

st.subheader("Presets")
try:
    presets = get("/presets")["presets"]
except Exception as e:
    st.error(f"Could not load presets: {e}")
    presets = []
for p in presets:
    col1, col2 = st.columns([4, 1])
    col1.write(f"**{p.get('name')}** — {p.get('description', '')}")
    if col2.button("Apply", key=f"preset-{p.get('name')}"):
        st.success(post(f"/presets/{p.get('name')}/apply"))
st.caption(
    "Export: download the current overrides as JSON from the API "
    "(GET /api/v1/settings) and re-apply them with PUT /api/v1/settings."
)

footer()
