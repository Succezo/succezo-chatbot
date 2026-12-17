"""Data page: CSV/JSON/JSONL upload, preview, column mapping, Q&A mode."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st  # noqa: E402
from api_client import ingest_data  # noqa: E402
from theme import apply_theme, footer  # noqa: E402

st.set_page_config(page_title="Data", layout="wide")
apply_theme()
st.title("📊 Data (CSV / JSON)")

collection = st.text_input("Collection", "default")
uploaded = st.file_uploader("CSV, JSON, or JSONL file", type=["csv", "json", "jsonl"])
template = st.text_input(
    "Row template (optional, e.g. {name} | {category} | {price})",
    placeholder="{name} | {category} | {price}",
)
id_column = st.text_input("ID column for upsert (optional)")
qa_mode = st.checkbox("Q&A-pair mode (FAQ-style data)")
qa_q = st.text_input("Question column", "question") if qa_mode else None
qa_a = st.text_input("Answer column", "answer") if qa_mode else None
if uploaded and st.button("Ingest data"):
    try:
        result = ingest_data(
            collection,
            uploaded.name,
            uploaded.read(),
            template=template or None,
            id_column=id_column or None,
            qa_question=qa_q,
            qa_answer=qa_a,
        )
        st.success(f"Job {result['job_id']} started — {result['rows']} rows.")
        st.write("Preview (first rows):")
        st.json(result["preview"])
        st.write("Detected schema:")
        st.json(result["schema"])
    except Exception as e:
        st.error(f"Data ingest failed: {e}")
st.caption(
    "Analytical questions (sum / average / count / top-N) are answered "
    "by the safe pandas query engine on the backend — no eval/exec of user text."
)

footer()
