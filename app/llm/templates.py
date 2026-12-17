"""Chat templates: render a message list into one prompt string.

Auto-detection: llama-cpp-python reads ``chat_format`` from GGUF metadata
when ``chat_format`` is empty (see runner). These Python templates are the
fallback for the ``llama-server`` backend and for prompt debugging, and
they are deliberately simple and model-agnostic (ChatML-style).
"""

from __future__ import annotations


def render_chatml(messages: list[dict[str, str]]) -> str:
    """Render [{role, content}] as ChatML. Ends with an assistant header."""
    parts: list[str] = []
    for m in messages:
        role = m.get("role", "user")
        parts.append(f"<|im_start|>{role}\n{m.get('content', '')}<|im_end|>\n")
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def render_plain(messages: list[dict[str, str]]) -> str:
    parts = []
    for m in messages:
        parts.append(f"{m.get('role', 'user').capitalize()}: {m.get('content', '')}")
    parts.append("Assistant:")
    return "\n".join(parts)


def apply_template(messages: list[dict[str, str]], chat_format: str = "") -> str:
    if chat_format in ("chatml", ""):
        return render_chatml(messages)
    return render_plain(messages)
