"""Logs page: backend health, metrics, and the recent structured log ring."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st  # noqa: E402
from api_client import get  # noqa: E402
from theme import apply_theme, footer  # noqa: E402

st.set_page_config(page_title="Logs", layout="wide")
apply_theme()
st.title("📋 Logs & Health")
try:
    st.json(get("/health"))
except Exception as e:
    st.error(f"Backend not reachable: {e}")
    st.stop()
try:
    st.json(get("/metrics"))
    logs = get("/logs")["logs"]
except Exception as e:
    # /metrics and /logs require the API key when one is configured.
    st.error(
        "Metrics/logs require the API key (API_KEY is set on the backend). "
        f"Set the same API_KEY for the frontend. ({e})"
    )
    logs = []
for entry in reversed(logs[-100:]):
    st.text(f"{entry['level']} {entry['message']} (req {entry['request_id']})")

footer()
