"""Configuration: defaults < YAML < .env < UI overrides (DB, applied in services).

``Settings`` is a pydantic-settings model so ``.env`` and environment
variables override YAML values. YAML is loaded explicitly from
``config/default.yaml`` (and ``config/local.yaml`` if present) and merged
under the env layer: env wins over YAML, YAML wins over code defaults.
UI overrides are *not* part of this object — they live in the SQLite
``settings`` table and are merged at request time (see services), which
is what makes "change a setting without restarting" work.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open() as f:
        return yaml.safe_load(f) or {}


def load_yaml_config(config_dir: Path | None = None) -> dict[str, Any]:
    """Merge default.yaml and local.yaml (local wins). Returns a flat-ish dict."""
    base = config_dir or Path(__file__).resolve().parents[2] / "config"
    merged: dict[str, Any] = {}
    for name in ("default.yaml", "local.yaml"):
        for section, values in _load_yaml(base / name).items():
            if isinstance(values, dict):
                merged.setdefault(section, {}).update(values)
            else:
                merged[section] = values
    return merged


class Settings(BaseSettings):
    """Environment-level settings. Field names map to env vars of the same name."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: str = "http://localhost:8501,http://127.0.0.1:8501"
    api_key: str = ""
    readonly_api_key: str = ""
    models_dir: str = "./models"
    data_dir: str = "./data_store"
    chroma_dir: str = "./data_store/chroma"
    database_url: str = "sqlite:///./data_store/app.db"
    llm_backend: str = "llama_cpp"  # llama_cpp | server | none
    llama_server_url: str = "http://localhost:8080"
    embedding_kind: str = "hash"  # hash | sentence_transformers | llama_cpp
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    max_upload_mb: int = 50
    log_level: str = "INFO"
    rate_limit_per_min: int = 1000
    allow_external_models: bool = False
    url_ingest_allow_private: bool = False
    widget_public_chat_enabled: bool = False
    widget_rate_limit_per_min: int = 60
    yaml_config: dict[str, Any] = {}

    def validate_config(self) -> None:
        """Fail fast at startup on invalid critical configuration (P1:
        previously an invalid backend/embedding kind was only discovered
        at first request, and a negative upload limit was silently odd)."""
        if self.llm_backend not in {"llama_cpp", "server", "none"}:
            raise ValueError(f"Invalid LLM_BACKEND: {self.llm_backend!r}")
        if self.embedding_kind not in {"hash", "sentence_transformers", "llama_cpp"}:
            raise ValueError(f"Invalid EMBEDDING_KIND: {self.embedding_kind!r}")
        if not 1 <= self.max_upload_mb <= 500:
            raise ValueError(f"MAX_UPLOAD_MB out of range: {self.max_upload_mb}")
        if not 1 <= self.api_port <= 65535:
            raise ValueError(f"API_PORT out of range: {self.api_port}")
        if self.rate_limit_per_min < 0:
            raise ValueError(f"RATE_LIMIT_PER_MIN must be >= 0: {self.rate_limit_per_min}")
        if self.log_level.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"Invalid LOG_LEVEL: {self.log_level!r}")

    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    yaml_cfg = load_yaml_config()
    # YAML provides defaults only where env did not set a value. We detect
    # "env set" by checking os.environ; otherwise YAML wins over code defaults.
    s = Settings()
    model = yaml_cfg.get("model", {})
    if "LLM_BACKEND" not in os.environ and model.get("backend"):
        s.llm_backend = str(model["backend"])
    if "LLAMA_SERVER_URL" not in os.environ and model.get("server_url"):
        s.llama_server_url = str(model["server_url"])
    if "EMBEDDING_KIND" not in os.environ:
        emb = yaml_cfg.get("embedding", {})
        if emb.get("kind"):
            s.embedding_kind = str(emb["kind"])
        if emb.get("model"):
            s.embedding_model = str(emb["model"])
    s.yaml_config = yaml_cfg
    return s
