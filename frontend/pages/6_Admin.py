"""Admin panel: every customisation in one place, no code edits.

Tabs: Branding & Chat, Model & Retrieval, WhatsApp Routing, Escalations,
Prompt Templates, Feedback & Analytics, System (config export/import, backup).
All changes save to the backend database and take effect on the next
request. Secrets (WhatsApp tokens) are shown only as "set / not set" —
never in full, and a masked placeholder never overwrites a stored secret.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st  # noqa: E402
from api_client import get, get_bytes, post, put  # noqa: E402
from theme import ACCENTS, apply_theme, footer, resolve_theme  # noqa: E402

st.set_page_config(page_title="Admin Panel", layout="wide")
st.title("🛠️ Admin Panel")

try:
    settings = get("/settings")
    overrides = settings.get("overrides", {})
except Exception as e:
    st.error(f"Backend not reachable: {e}")
    st.stop()
apply_theme(overrides)

tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8, tab9 = st.tabs(
    [
        "Branding & Chat",
        "Model & Retrieval",
        "WhatsApp Routing",
        "Escalations",
        "Prompt Templates",
        "Feedback & Analytics",
        "System",
        "Embed Widget",
        "Identities",
    ]
)

with tab1:
    with st.form("branding"):
        _cur = resolve_theme(overrides)
        title = st.text_input("App title", overrides.get("title", "Succezo"))
        welcome = st.text_input(
            "Welcome message",
            overrides.get(
                "welcome_message",
                "Welcome to Succezo — ask anything about your documents and data.",
            ),
        )
        theme_mode = st.selectbox(
            "Theme mode (dark is the Succezo default; system follows the OS)",
            ["dark", "light", "system"],
            index=["dark", "light", "system"].index(_cur["mode"]),
        )
        accent = st.selectbox(
            "Accent (Succezo blend: navy + peacock + sunrise)",
            list(ACCENTS),
            index=list(ACCENTS).index(_cur["accent"]),
        )
        density = st.selectbox(
            "Density",
            ["comfortable", "compact"],
            index=["comfortable", "compact"].index(_cur["density"]),
        )
        motion = st.selectbox(
            "Motion",
            ["on", "reduced"],
            index=["on", "reduced"].index(_cur["motion"]),
        )
        system_prompt = st.text_area(
            "System prompt", overrides.get("system_prompt", "You are a helpful assistant.")
        )
        starters = st.text_area(
            "Starter questions (one per line)",
            "\n".join(overrides.get("starter_questions", []))
            if isinstance(overrides.get("starter_questions"), list)
            else "",
        )
        if st.form_submit_button("Save branding & chat"):
            put(
                "/settings",
                {
                    "title": title,
                    "welcome_message": welcome,
                    "theme_mode": theme_mode,
                    "theme": theme_mode if theme_mode in ("dark", "light") else "dark",
                    "accent": accent,
                    "density": density,
                    "motion": motion,
                    "system_prompt": system_prompt,
                    "starter_questions": [s for s in starters.splitlines() if s.strip()],
                },
            )
            st.success("Saved.")

with tab2:
    with st.form("model_retrieval"):
        mode = st.selectbox(
            "Default mode",
            ["rag", "rag_strict", "chat"],
            index=["rag", "rag_strict", "chat"].index(overrides.get("mode", "rag")),
        )
        temperature = st.slider(
            "Temperature", 0.0, 2.0, float(overrides.get("temperature", 0.7)), 0.05
        )
        retrieval_top_k = st.slider(
            "Retrieval top_k", 1, 20, int(overrides.get("retrieval_top_k", 5))
        )
        use_mmr = st.checkbox("MMR diversification", bool(overrides.get("retrieval_use_mmr", True)))
        rerank = st.checkbox(
            "Cross-encoder reranking", bool(overrides.get("retrieval_rerank", False))
        )
        chunk_size = st.slider(
            "Chunk size (new ingests)", 200, 4000, int(overrides.get("chunk_size", 800)), 50
        )
        if st.form_submit_button("Save model & retrieval"):
            put(
                "/settings",
                {
                    "mode": mode,
                    "temperature": temperature,
                    "retrieval_top_k": retrieval_top_k,
                    "retrieval_use_mmr": use_mmr,
                    "retrieval_rerank": rerank,
                    "chunk_size": chunk_size,
                },
            )
            st.success("Saved — takes effect immediately, no restart.")
    st.subheader("Model download (Hugging Face)")
    repo_id = st.text_input("Model repo, e.g. Qwen/Qwen2.5-0.5B-Instruct-GGUF")
    filename = st.text_input("GGUF filename, e.g. qwen2.5-0.5b-instruct-q4_k_m.gguf")
    if st.button("Download model in background") and repo_id and filename:
        job = post(f"/models/download?repo_id={repo_id}&filename={filename}")
        st.success(f"Download job {job['job_id']} started. Poll it on the Knowledge Base page.")

with tab3:
    st.caption(
        "GUI-level mapping: when the chatbot has no actual answer, "
        "the matching rule below decides where it goes on WhatsApp. "
        "Manual = wa.me link only, nothing is recorded as sent. "
        "Meta/Twilio = real API send, only if their credentials are set below."
    )
    with st.form("wa_settings"):
        enabled = st.checkbox(
            "Enable WhatsApp routing for no-answer cases",
            bool(overrides.get("whatsapp_routing_enabled", False)),
        )
        provider = st.selectbox(
            "Default provider",
            ["manual", "meta", "twilio"],
            index=["manual", "meta", "twilio"].index(overrides.get("whatsapp_provider", "manual")),
        )
        admin_number = st.text_input(
            "Default WhatsApp number (with country code, no +)",
            overrides.get("whatsapp_admin_number", ""),
        )
        template = st.text_area(
            "Default message template (use {question} and {session_id})",
            overrides.get("whatsapp_template", ""),
        )
        link_chars = st.number_input(
            "WhatsApp link: max query characters",
            help="Full question is still stored, and sent in full via Meta/Twilio.",
            min_value=20,
            max_value=500,
            value=int(overrides.get("whatsapp_link_query_chars", 120) or 120),
        )
        token = st.text_input(
            "Meta WhatsApp token (shown masked; leave blank to keep stored value)", type="password"
        )
        phone_id = st.text_input("Meta phone ID", overrides.get("whatsapp_phone_id", ""))
        twilio_sid = st.text_input(
            "Twilio SID (masked storage, leave blank to keep)", type="password"
        )
        if st.form_submit_button("Save WhatsApp settings"):
            patch = {
                "whatsapp_routing_enabled": enabled,
                "whatsapp_provider": provider,
                "whatsapp_admin_number": admin_number,
                "whatsapp_template": template,
                "whatsapp_link_query_chars": int(link_chars),
                "whatsapp_phone_id": phone_id,
            }
            if token:
                patch["whatsapp_token"] = token
            if twilio_sid:
                patch["whatsapp_twilio_sid"] = twilio_sid
            put("/settings", patch)
            st.success("Saved. Tokens are stored masked and never shown in full.")
    st.subheader("Mappings (trigger × collection → number)")
    try:
        _mappings = get("/whatsapp/mappings")["mappings"]
    except Exception as e:
        st.error(f"Could not load mappings: {e}")
        _mappings = []
    for m in _mappings:
        st.write(
            f"**{m['trigger']}** × `{m['collection']}` → {m['phone_number']} "
            f"via {m['provider']} {'(on)' if m['enabled'] else '(off)'}"
        )
    with st.form("wa_mapping"):
        trigger = st.selectbox(
            "Trigger",
            ["no_evidence", "llm_unavailable", "fallback_extract", "low_score", "all_no_answer"],
        )
        collection = st.text_input("Collection (or * for any)", "*")
        number = st.text_input("WhatsApp number")
        prov = st.selectbox("Provider", ["manual", "meta", "twilio"])
        if st.form_submit_button("Add mapping") and number:
            post(
                "/whatsapp/mappings",
                {
                    "trigger": trigger,
                    "collection": collection,
                    "phone_number": number,
                    "provider": prov,
                },
            )
            st.success("Mapping added.")
            st.rerun()

with tab4:
    st.subheader("Escalations queue (no-answer cases routed to WhatsApp)")
    try:
        _escs = get("/whatsapp/escalations")["escalations"]
    except Exception as e:
        st.error(f"Could not load escalations: {e}")
        _escs = []
    for e in _escs:
        with st.expander(f"{e['reason']} · {e['status']} · {e['question'][:80]}"):
            st.write(f"To: {e['phone_number']} via {e['provider']}")
            st.code(e["message"])
            st.link_button("Open WhatsApp link", e["wa_link"])
            if st.button("Send via provider now", key=f"send-{e['id']}"):
                st.json(post(f"/whatsapp/escalations/{e['id']}/send"))

with tab5:
    st.subheader("Prompt templates (use {{variable}} placeholders)")
    try:
        _templates = get("/prompt-templates")["templates"]
    except Exception as e:
        st.error(f"Could not load templates: {e}")
        _templates = []
    for t in _templates:
        st.write(f"**{t['name']}** — {t['template'][:200]}")
    with st.form("template"):
        name = st.text_input("Template name")
        body = st.text_area("Template, e.g. Summarise {{topic}} in {{language}}.")
        if st.form_submit_button("Save template") and name and body:
            post("/prompt-templates", {"name": name, "template": body})
            st.success("Template saved.")

with tab6:
    try:
        st.json(get("/admin/analytics"))
    except Exception as e:
        st.error(f"Could not load analytics: {e}")
    st.caption(
        "Feedback is collected from the 👍 / 👎 buttons in Chat. "
        "Ratings: 5 = helpful, 1 = not helpful."
    )

with tab9:
    st.subheader("Identities — who chatted, and all their concerns stacked")
    st.caption(
        "Customer mode captures name + phone + email; company (employee) "
        "mode captures employee id instead; a login name alone is enough "
        "when the person is already logged in. Returning people resolve "
        "to the same row, so new sessions stack under them."
    )
    with st.form("identity-settings"):
        _mode = st.selectbox(
            "Identity mode",
            ["customer", "employee", "off"],
            index=["customer", "employee", "off"].index(overrides.get("identity_mode", "customer")),
        )
        _req = st.checkbox(
            "Require identity before chatting (anonymous sessions rejected)",
            bool(overrides.get("identity_required", False)),
        )
        if st.form_submit_button("Save identity settings"):
            put("/settings", {"identity_mode": _mode, "identity_required": _req})
            st.success("Saved.")
    _iq = st.text_input("Search identities (name, email, phone, employee id, login)")
    try:
        _idents = (
            get(f"/identities?q={_iq}")["identities"] if _iq else get("/identities")["identities"]
        )
        for _i in _idents:
            with st.expander(f"{_i['display_name']} ({_i['kind']}) — {_i['session_count']} chats"):
                st.json(_i)
                try:
                    _detail = get(f"/identities/{_i['id']}")
                    for _s in _detail["sessions"]:
                        st.write(f"• {_s['title']} — {_s['messages']} messages")
                except Exception as e:
                    st.error(f"Could not load sessions: {e}")
    except Exception as e:
        st.error(f"Could not load identities: {e}")

with tab8:
    st.subheader("Embed widget (chat on your own website)")
    st.caption(
        "Public widget chat is OFF by default. To enable it, set "
        "WIDGET_PUBLIC_CHAT_ENABLED=1 in the backend .env and restart the "
        "backend, and add your website's origin to CORS_ORIGINS. The widget "
        "only answers in grounded rag mode and cannot change settings or "
        "use the API key. It is rate-limited to 60 questions/minute per "
        "visitor IP by default (WIDGET_RATE_LIMIT_PER_MIN)."
    )
    w_backend = st.text_input(
        "Public backend URL (no trailing slash)", "https://your-backend.example.com"
    )
    w_title = st.text_input("Widget title", overrides.get("title", "Succezo"))
    w_welcome = st.text_input(
        "Widget welcome message",
        overrides.get("welcome_message", "Ask anything about our documents."),
    )
    w_collections = st.text_input("Collections (comma-separated)", "default")
    w_color = st.text_input("Accent colour", "#1f4e79")
    w_identity = st.selectbox(
        "Widget identity capture (off = anonymous public chat)",
        ["off", "customer", "employee"],
        index=0,
    )
    _snippet = (
        f'<script src="{w_backend}/api/v1/widget.js" '
        f'data-backend="{w_backend}/api/v1" '
        f'data-title="{w_title}" data-collections="{w_collections}" '
        f'data-welcome="{w_welcome}" data-color="{w_color}" '
        f'data-identity="{w_identity}"></script>'
    )
    st.code(_snippet, language="html")
    st.caption(
        "Paste that one line into any page. Try it first at /api/v1/widget/demo on your backend."
    )

with tab7:
    st.subheader("Config import / export / backup")
    if st.button("Show config export (secrets masked)"):
        st.json(get("/admin/config/export"))
    st.caption(
        'Import: POST /api/v1/admin/config/import with {"overrides": {...}} — '
        "masked placeholders (***set***) are ignored, never stored as secrets."
    )
    st.caption("Backup downloads a zip of settings (masked) + the SQLite database.")
    # v1.2 bug: this was a browser-side link to BACKEND_URL, which in
    # Docker is http://backend:8000 — unreachable from the user's
    # browser. Fetch server-side (Streamlit process) and offer a download.
    if st.button("Prepare backup"):
        try:
            data = get_bytes("/admin/backup")
            st.download_button("Download backup zip", data, file_name="llama-rag-backup.zip")
        except Exception as e:
            st.error(f"Backup failed: {e}")

footer()
