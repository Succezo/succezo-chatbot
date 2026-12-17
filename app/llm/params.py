"""Typed load-time and generation parameters (Pydantic v2)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LoadParams(BaseModel):
    n_ctx: int = Field(default=4096, ge=512, le=131072)
    n_gpu_layers: int = Field(default=0, ge=0, le=999)
    n_threads: int = Field(default=0, ge=0, le=256)
    n_batch: int = Field(default=512, ge=1, le=8192)
    use_mmap: bool = True
    use_mlock: bool = False
    flash_attn: bool = False
    chat_format: str = ""  # empty = auto-detect from GGUF metadata


class GenerationParams(BaseModel):
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.0, le=1.0)
    top_k: int = Field(default=40, ge=1, le=100)
    min_p: float = Field(default=0.0, ge=0.0, le=1.0)
    repeat_penalty: float = Field(default=1.1, ge=1.0, le=2.0)
    presence_penalty: float = Field(default=0.0, ge=-2.0, le=2.0)
    frequency_penalty: float = Field(default=0.0, ge=-2.0, le=2.0)
    max_tokens: int = Field(default=512, ge=16, le=8192)
    seed: int = Field(default=-1, ge=-1)
    stop: list[str] = Field(default_factory=list)
    mirostat_mode: int = Field(default=0, ge=0, le=2)
    mirostat_tau: float = Field(default=5.0, ge=0.0, le=10.0)
    mirostat_eta: float = Field(default=0.1, ge=0.0, le=1.0)
    grammar: str = ""  # optional GBNF grammar for constrained output
    json_schema: str = ""  # optional JSON schema for constrained output
