"""Streamlit entry point — the Chat page (other pages live in pages/).

Run: streamlit run frontend/app.py   (backend must be on BACKEND_URL)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import json  # noqa: E402

import streamlit as st  # noqa: E402
from api_client import chat_stream, delete, get, get_bytes, post  # noqa: E402
from theme import apply_theme, footer, theme_bar  # noqa: E402

# Branding was saved in Settings/Admin but never rendered (v1.4.1 audit):
# the Chat page always showed the hardcoded title and no welcome or
# starter questions. Fetch overrides first (not a Streamlit call, so
# set_page_config may still follow it).
try:
    _overrides = get("/settings").get("overrides", {})
except Exception:
    _overrides = {}
_app_title = _overrides.get("title", "Succezo") or "Succezo"
st.set_page_config(page_title=_app_title, layout="wide")
apply_theme(_overrides)
st.title(f"💬 {_app_title}")
if _overrides.get("welcome_message"):
    st.caption(_overrides["welcome_message"])

try:
    health = get("/health")
    st.caption(
        f"Backend: {health['status']} · model: {health['model'] or 'not loaded'} "
        f"· vector store: {health['vectorstore']} · embedding: {health['embedding_kind']}"
    )
except Exception as e:
    st.error(
        f"Backend not reachable at the configured BACKEND_URL. Start it first: "
        f"uvicorn app.main:app --port 8000. ({e})"
    )
    st.stop()

# Sidebar: session + retrieval controls (all settings also in Settings page)
# Session selection uses IDs with a format function, not label parsing:
# v1.1 parsed the ID out of "title (id)" with rsplit, which broke for
# any title containing "(" and collided on duplicate titles.
try:
    sessions_data = get("/sessions")["sessions"]
    collections_data = get("/collections")["collections"]
except Exception as e:
    msg = str(e)
    if "401" in msg or "Unauthorized" in msg:
        st.error(
            "Backend requires an API key (API_KEY is set on the backend). "
            "Set the same API_KEY environment variable for the frontend and restart it."
        )
    else:
        st.error(f"Backend request failed: {e}")
    st.stop()

with st.sidebar:
    st.header("Session")
    theme_bar(_overrides)
    # Identity capture (v1.7): login name if already logged in, else
    # customer name/phone/email, or employee id in company mode.
    # A saved identity stays when "New chat" is pressed, so a new
    # concern stacks under the same person instead of starting an
    # anonymous thread.
    _identity_mode = _overrides.get("identity_mode", "customer")
    _identity_required = bool(_overrides.get("identity_required", False))
    _identity = st.session_state.get("identity")
    st.subheader("Who is chatting?")
    if _identity:
        st.caption(f"Chatting as: {_identity.get('display_name')} ({_identity.get('kind')})")
        try:
            _stack = get(f"/identities/{_identity['id']}")["sessions"]
            st.caption(f"Your previous chats: {len(_stack)}")
            for _s in _stack:
                if st.button(f"Open: {_s['title']}", key=f"ident-{_s['id']}"):
                    st.session_state["session_id"] = _s["id"]
                    st.rerun()
        except Exception:
            pass
        if st.button("Change identity"):
            st.session_state.pop("identity", None)
            st.rerun()
    elif _identity_mode == "off":
        st.caption("Identity capture is off in Settings.")
    else:
        _ret = st.text_input("Returning? Enter email, phone, employee id or login name")
        if _ret and st.button("Find my chats"):
            try:
                _found = get(f"/identities/lookup?identifier={_ret}")
                st.session_state["identity"] = _found
                st.success(f"Welcome back, {_found.get('display_name')}.")
                st.rerun()
            except Exception:
                st.info("No previous chats found for that identifier — please register below.")
        _login = st.text_input("Login name (if you are already logged in, enter only this)")
        if _identity_mode == "employee":
            _emp = st.text_input("Employee ID")
            _name = _phone = _email = ""
        else:
            _emp = ""
            _name = st.text_input("Full name")
            _phone = st.text_input("Phone number")
            _email = st.text_input("Email")
        if st.button("Save identity"):
            _payload = {}
            if _login.strip():
                _payload = {"login_name": _login.strip()}
            elif _identity_mode == "employee":
                _payload = {"employee_id": _emp.strip()}
            else:
                _payload = {
                    "customer_name": _name.strip(),
                    "phone": _phone.strip(),
                    "email": _email.strip(),
                }
            try:
                _saved_ident = post("/identities", _payload)
                st.session_state["identity"] = _saved_ident
                st.success(f"Saved as {_saved_ident.get('display_name')}.")
                st.rerun()
            except Exception as e:
                st.error(f"Could not save identity: {e}")
    if _identity_required and not _identity:
        st.warning("Identity capture is required: please save your identity above before chatting.")
    _titles = {s["id"]: s["title"] for s in sessions_data}
    _options = [None] + [s["id"] for s in sessions_data]
    _saved = st.session_state.get("session_id")
    _index = _options.index(_saved) if _saved in _options else 0
    session_id = st.selectbox(
        "Conversation",
        _options,
        index=_index,
        format_func=lambda sid: "— New chat —" if sid is None else _titles.get(sid, sid),
    )
    # Persist the selection: v1.1 lost it after the first message, so
    # every follow-up question started a brand-new session.
    st.session_state["session_id"] = session_id
    if st.button("New chat"):
        st.session_state.pop("session_id", None)
        st.rerun()
    # Conversation search existed only as an API route; surface it here.
    import urllib.parse as _urlparse

    _q = st.text_input("Search conversations")
    if _q and st.button("Search"):
        try:
            _results = get(f"/sessions/search?q={_urlparse.quote(_q)}")["sessions"]
            for _r in _results:
                if st.button(f"Open: {_r['title']}", key=f"search-{_r['id']}"):
                    st.session_state["session_id"] = _r["id"]
                    st.rerun()
            if not _results:
                st.caption("No conversations matched.")
        except Exception as e:
            st.error(f"Search failed: {e}")
    if session_id:
        # Rename / delete / export existed only as API routes (v1.4.1
        # audit); they are now in the sidebar for the selected chat.
        _new_title = st.text_input("Rename conversation", _titles.get(session_id, ""))
        if st.button("Rename") and _new_title.strip():
            post(f"/sessions/{session_id}/rename", {"title": _new_title.strip()})
            st.rerun()
        if st.button("Delete conversation"):
            delete(f"/sessions/{session_id}")
            st.session_state.pop("session_id", None)
            st.rerun()
        try:
            _export = get(f"/sessions/{session_id}/export")
            st.download_button("Export JSON", json.dumps(_export, indent=2), file_name="chat.json")
            st.download_button(
                "Export Markdown",
                get_bytes(f"/sessions/{session_id}/export?format=md"),
                file_name="chat.md",
            )
        except Exception as e:
            st.error(f"Export failed: {e}")
    st.header("Retrieval")
    collections = [c["name"] for c in collections_data]
    selected = st.multiselect("Collections", collections, default=collections[:1] or ["default"])
    mode = st.selectbox(
        "Mode",
        ["rag", "rag_strict", "chat"],
        help="rag_strict answers only from context, otherwise 'not found in knowledge base'.",
    )
    temperature = st.slider("Temperature", 0.0, 2.0, 0.7, 0.05)
    top_k = st.slider("Retrieval top_k", 1, 20, 5)
    if st.button("Stop generation"):
        post("/chat/cancel")

if session_id:
    try:
        history = get(f"/sessions/{session_id}")
    except Exception:
        # Session was deleted elsewhere; drop the stale selection
        # instead of crashing the whole page on a 404.
        st.session_state.pop("session_id", None)
        st.rerun()
    for m in history["messages"]:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("citations"):
                with st.expander("Sources"):
                    for c in m["citations"]:
                        st.markdown(
                            f"**{c['source']}** (score {c.get('score')}) — {c['text'][:400]}"
                        )

# Starter questions (also previously saved but never shown) and
# Regenerate: both just queue a question and rerun, so the normal
# streaming flow below handles them like typed input.
_starters = _overrides.get("starter_questions") or []
if isinstance(_starters, list):
    for _s in _starters:
        if st.button(f"💡 {_s}", key=f"starter-{_s}"):
            st.session_state["pending_question"] = _s
            st.rerun()
if session_id:
    try:
        _hist = get(f"/sessions/{session_id}")["messages"]
        _last_user = next((m["content"] for m in reversed(_hist) if m["role"] == "user"), None)
        if _last_user and st.button("🔄 Regenerate last answer"):
            st.session_state["pending_question"] = _last_user
            st.rerun()
    except Exception:
        pass

_pending = st.session_state.pop("pending_question", None)
if _identity_required and not st.session_state.get("identity"):
    st.info("Please save your identity in the sidebar first — chatting is disabled until then.")
    question = None
else:
    question = _pending or st.chat_input("Ask about your documents or data…")
if question:
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        placeholder = st.empty()
        full, result = "", None
        # v1.7 audit P2: a mid-stream backend failure previously
        # raised a raw Streamlit traceback and silently dropped the
        # question (chat turns are atomic — nothing is recorded until
        # the stream ends). Now it fails visibly, keeps any partial
        # answer on screen, and says plainly that nothing was saved.
        try:
            for token, done in chat_stream(
                session_id,
                question,
                selected or ["default"],
                mode,
                {"temperature": temperature, "retrieval_top_k": top_k},
                identity_id=(st.session_state.get("identity") or {}).get("id"),
            ):
                if token:
                    full += token
                    placeholder.markdown(full)
                if done:
                    result = done
        except Exception as e:
            st.error(
                "Chat failed before it could finish "
                f"({e}). Nothing was saved for this question — please try again."
            )
        if not result and full:
            st.caption("Partial answer shown; the turn was not saved.")
        if result:
            session_id = result["session_id"]
            st.session_state["session_id"] = session_id
            with st.expander("Sources & metrics"):
                st.json(
                    {
                        "backend": result["backend"],
                        "mode": result["mode"],
                        "metrics": result.get("metrics", {}),
                    }
                )
                for c in result["citations"]:
                    st.markdown(f"**{c['source']}** (score {c.get('score')}) — {c['text'][:400]}")
            esc = result.get("whatsapp_escalation")
            if esc:
                st.warning(
                    "No answer was found, so this question was routed to WhatsApp. "
                    "Nothing is marked as sent unless a provider actually sent it."
                )
                st.link_button("💬 Continue on WhatsApp", esc["wa_link"])
                st.code(esc["message"])
                st.caption(
                    f"Provider: {esc['provider']} · status: {esc['status']}"
                    f" · to: {esc['phone_number']}"
                )
            col1, col2 = st.columns(2)
            if col1.button("👍 Helpful", key=f"up-{session_id}-{len(full)}"):
                try:
                    post("/feedback", {"session_id": session_id, "rating": 5})
                    st.success("Thanks for the feedback.")
                except Exception as e:
                    st.error(f"Could not save feedback: {e}")
            if col2.button("👎 Not helpful", key=f"down-{session_id}-{len(full)}"):
                try:
                    post("/feedback", {"session_id": session_id, "rating": 1})
                    st.success("Thanks — this helps improve retrieval.")
                except Exception as e:
                    st.error(f"Could not save feedback: {e}")

footer()
