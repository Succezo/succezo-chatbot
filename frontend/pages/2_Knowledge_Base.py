"""Knowledge Base page: upload documents, manage collections, load models."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st  # noqa: E402
from api_client import delete, get, post, upload_documents  # noqa: E402
from theme import apply_theme, footer  # noqa: E402

st.set_page_config(page_title="Knowledge Base", layout="wide")
apply_theme()
st.title("📚 Knowledge Base")

st.header("Models (llama.cpp)")
try:
    models = get("/models")
    st.write(f"Backend: {models['backend']} · directory: {models['models_dir']}")
    # Load settings were previously always the backend defaults; expose
    # the three that matter most for a first load (full set via the API).
    load_ctx = st.slider("Context window (n_ctx)", 512, 131072, 4096, 512)
    load_gpu = st.slider("GPU layers (n_gpu_layers)", 0, 99, 0)
    load_threads = st.slider("Threads (n_threads, 0 = auto)", 0, 64, 0)
    for m in models["models"]:
        col1, col2 = st.columns([4, 1])
        col1.write(f"{m['name']} ({m['size_bytes'] / 1e6:.1f} MB)")
        if col2.button("Load", key=f"load-{m['name']}"):
            st.success(
                post(
                    "/models/load",
                    {
                        "model": m["name"],
                        "load": {
                            "n_ctx": load_ctx,
                            "n_gpu_layers": load_gpu,
                            "n_threads": load_threads,
                        },
                    },
                )
            )
    if st.button("Unload model"):
        st.success(post("/models/unload"))
    st.caption(
        "No GGUF files? See README → Model download. Without a model, "
        "answers are grounded extractive quotes, honestly labelled."
    )
except Exception as e:
    st.error(f"Backend not reachable: {e}")

st.header("Upload documents")
collection = st.text_input("Collection", "default")
chunk_size = st.slider("Chunk size", 200, 4000, 800, 50)
strategy = st.selectbox("Chunking strategy", ["recursive", "fixed", "sentence", "semantic"])
files = st.file_uploader("PDF, DOCX, TXT, MD, HTML (multiple)", accept_multiple_files=True)
if files and st.button("Ingest documents"):
    try:
        payload = [(f.name, f.read()) for f in files]
        result = upload_documents(collection, payload, chunk_size, strategy)
        st.success(f"Job {result['job_id']} started. Poll its status below.")
        st.session_state["last_job"] = result["job_id"]
    except Exception as e:
        st.error(f"Ingest failed: {e}")

st.header("Ingest from a URL")
st.caption(
    "Fetches an HTML, text, Markdown, PDF or DOCX page into the collection. "
    "Private and internal addresses are refused by default (set "
    "URL_INGEST_ALLOW_PRIVATE=1 in .env for intranet pages). "
    "Citations for URL content show the full URL."
)
url = st.text_input("Page URL", "https://")
if url and st.button("Ingest URL"):
    try:
        result = post(
            "/ingest/url",
            {"url": url, "collection": collection, "chunk_size": chunk_size, "strategy": strategy},
        )
        st.success(f"Job {result['job_id']} started for {result['url']}. Poll its status below.")
        st.session_state["last_job"] = result["job_id"]
    except Exception as e:
        st.error(f"URL ingest failed: {e}")

job_id = st.text_input("Job ID to check", st.session_state.get("last_job", ""))
if job_id and st.button("Check job"):
    st.json(get(f"/ingest/jobs/{job_id}"))

st.header("Collections")
try:
    _collections = get("/collections")["collections"]
except Exception as e:
    st.error(f"Could not load collections: {e}")
    _collections = []
for c in _collections:
    col1, col2, col3 = st.columns([3, 1, 1])
    col1.write(f"**{c['name']}** — {c['chunks']} chunks, {c['documents']} documents")
    if col2.button("Documents", key=f"docs-{c['name']}"):
        try:
            st.json(get(f"/collections/{c['name']}/documents"))
        except Exception as e:
            st.error(f"Could not load documents: {e}")
    if col3.button("Delete", key=f"del-{c['name']}"):
        try:
            delete(f"/collections/{c['name']}")
            st.rerun()
        except Exception as e:
            st.error(f"Delete failed: {e}")

st.header("Chunks, document delete & re-index")
chunk_collection = st.text_input("Collection for chunk viewer", "default")
if st.button("Show chunks"):
    st.json(get(f"/collections/{chunk_collection}/chunks?limit=20"))
doc_collection = st.text_input("Collection for document actions", "default")
doc_id = st.text_input("Document ID (from the Documents list above)")
col_a, col_b = st.columns(2)
if col_a.button("Delete document (chunks too)") and doc_id:
    st.success(delete(f"/collections/{doc_collection}/documents/{doc_id}"))
if col_b.button("Re-index document from saved upload") and doc_id:
    st.json(post(f"/collections/{doc_collection}/documents/{doc_id}/reindex"))

footer()
