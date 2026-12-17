"""Structured JSON logging + an in-memory ring buffer for the Logs page."""

from __future__ import annotations

import collections
import json
import logging
import uuid


class RingBufferHandler(logging.Handler):
    """Keeps the last N log records in memory (no file needed for the UI)."""

    def __init__(self, capacity: int = 200) -> None:
        super().__init__()
        self.buffer: collections.deque[dict] = collections.deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.buffer.append(
                {
                    "time": record.created,
                    "level": record.levelname,
                    "logger": record.name,
                    "message": record.getMessage(),
                    "request_id": getattr(record, "request_id", ""),
                }
            )
        except Exception:
            self.handleError(record)


RING = RingBufferHandler()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", ""),
        }
        return json.dumps(payload)


def setup_logging(level: str = "INFO") -> logging.Logger:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("llama_rag")
    root.handlers = [handler, RING]
    root.setLevel(level)
    root.propagate = False
    return root


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]
