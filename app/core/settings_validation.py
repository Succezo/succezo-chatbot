"""Settings-patch validation (v1.2).

v1.1 stored any PUT /settings key as-is, so a typo (``temprature``)
silently did nothing while the user believed it took effect — a
correctness bug, not just a style issue. This module:
- validates known keys (type + range + allowed values) and rejects
  invalid ones with 400, naming the key;
- never drops unknown keys (custom keys were an intentional extension
  point), but returns them so the caller can surface a warning.
"""

from __future__ import annotations

# name -> (kind, min, max, allowed-values-or-None)
KNOWN: dict[str, tuple[str, float | None, float | None, tuple[str, ...] | None]] = {
    "temperature": ("float", 0.0, 2.0, None),
    "top_p": ("float", 0.0, 1.0, None),
    "top_k": ("int", 1, 100, None),
    "min_p": ("float", 0.0, 1.0, None),
    "repeat_penalty": ("float", 0.0, 2.0, None),
    "presence_penalty": ("float", -2.0, 2.0, None),
    "frequency_penalty": ("float", -2.0, 2.0, None),
    "max_tokens": ("int", 16, 8192, None),
    "seed": ("int", -1, 2**31 - 1, None),
    "mirostat_mode": ("int", 0, 2, None),
    "mirostat_tau": ("float", 0.0, 10.0, None),
    "mirostat_eta": ("float", 0.0, 1.0, None),
    "system_prompt": ("str", None, 10000, None),
    "mode": ("str", None, None, ("chat", "rag", "rag_strict")),
    "retrieval_mode": ("str", None, None, ("chat", "rag", "rag_strict")),
    "retrieval_top_k": ("int", 1, 20, None),
    "retrieval_similarity_threshold": ("float", 0.0, 1.0, None),
    "retrieval_hybrid_weight": ("float", 0.0, 1.0, None),
    "retrieval_mmr_lambda": ("float", 0.0, 1.0, None),
    "retrieval_use_mmr": ("bool", None, None, None),
    "retrieval_rerank": ("bool", None, None, None),
    "retrieval_token_budget": ("int", 100, 100000, None),
    "chunk_size": ("int", 200, 4000, None),
    "chunk_overlap": ("int", 0, 500, None),
    # Must match ChunkStrategy in rag/chunking.py exactly (v1.2 listed
    # eleven, but only these four exist; the rest silently fell back).
    "chunk_strategy": ("str", None, None, ("recursive", "fixed", "sentence", "semantic")),
    "n_ctx": ("int", 512, 131072, None),
    "n_gpu_layers": ("int", 0, 999, None),
    "n_threads": ("int", 0, 256, None),
    "n_batch": ("int", 1, 8192, None),
    "use_mmap": ("bool", None, None, None),
    "use_mlock": ("bool", None, None, None),
    "flash_attn": ("bool", None, None, None),
    "chat_format": ("str", None, 100, None),
    "embedding_kind": ("str", None, None, ("hash", "sentence_transformers", "llama_cpp")),
    "embedding_model": ("str", None, 500, None),
    "theme": ("str", None, None, ("light", "dark")),
    "theme_mode": ("str", None, None, ("system", "dark", "light")),
    "accent": ("str", None, None, ("succezo_blend", "navy", "peacock", "sunrise")),
    "density": ("str", None, None, ("comfortable", "compact")),
    "motion": ("str", None, None, ("on", "reduced")),
    "identity_mode": ("str", None, None, ("customer", "employee", "off")),
    "identity_required": ("bool", None, None, None),
    "title": ("str", None, 200, None),
    "welcome_message": ("str", None, 1000, None),
    "starter_questions": ("str_list", None, None, None),
    "language": ("str", None, 50, None),
    "tone": ("str", None, 100, None),
    "output_format": ("str", None, 100, None),
    "whatsapp_routing_enabled": ("bool", None, None, None),
    "whatsapp_provider": ("str", None, None, ("manual", "meta", "twilio")),
    "whatsapp_admin_number": ("str", None, 30, None),
    "whatsapp_template": ("str", None, 2000, None),
    "whatsapp_link_query_chars": ("int", 20, 500, None),
    "whatsapp_token": ("str", None, 500, None),
    "whatsapp_phone_id": ("str", None, 100, None),
    "whatsapp_twilio_sid": ("str", None, 100, None),
    "whatsapp_twilio_token": ("str", None, 500, None),
    "whatsapp_twilio_from": ("str", None, 100, None),
}


def validate_patch(patch: dict) -> tuple[dict, list[str], str | None]:
    """Returns (clean, unknown_keys, error). error is None on success."""
    unknown: list[str] = []
    for key, value in patch.items():
        spec = KNOWN.get(key)
        if spec is None:
            unknown.append(key)
            continue
        kind, lo, hi, allowed = spec
        if kind == "bool":
            if not isinstance(value, bool):
                return {}, [], f"Setting {key!r} must be a boolean"
        elif kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                return {}, [], f"Setting {key!r} must be an integer"
            if lo is not None and value < lo:
                return {}, [], f"Setting {key!r} must be >= {int(lo)}"
            if hi is not None and value > hi:
                return {}, [], f"Setting {key!r} must be <= {int(hi)}"
        elif kind == "float":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return {}, [], f"Setting {key!r} must be a number"
            if lo is not None and value < lo:
                return {}, [], f"Setting {key!r} must be >= {lo}"
            if hi is not None and value > hi:
                return {}, [], f"Setting {key!r} must be <= {hi}"
        elif kind == "str":
            if not isinstance(value, str):
                return {}, [], f"Setting {key!r} must be a string"
            if hi is not None and len(value) > int(hi):
                return {}, [], f"Setting {key!r} exceeds {int(hi)} characters"
        elif kind == "str_list":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                return {}, [], f"Setting {key!r} must be a list of strings"
            if len(value) > 20 or any(len(v) > 200 for v in value):
                return {}, [], f"Setting {key!r} allows at most 20 questions of 200 chars"
        if allowed is not None and value not in allowed:
            return {}, [], f"Setting {key!r} must be one of {list(allowed)}"
    return patch, unknown, None
