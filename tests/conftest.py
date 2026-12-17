"""Test fixtures: temp DB + temp data dir, mocked LLM runner, TestClient.

No test needs a GGUF file, ChromaDB, or a network model. The mocked
runner streams a deterministic answer so chat/stream tests exercise the
real service, retrieval, and citation code paths.
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class FakeRunner:
    backend = "mock"
    current_model = "mock-model"

    @property
    def is_loaded(self):
        return True

    def stream(self, messages, params):
        question = messages[-1]["content"] if messages else ""
        yield f"Mock answer to: {question[:40]}"

    def cancel(self):
        pass


@pytest.fixture()
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data_store"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{data_dir}/app.db")
    monkeypatch.setenv("MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("CHROMA_DIR", str(data_dir / "chroma"))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("API_KEY", "")
    # get_settings is lru_cached: clear it so env changes take effect.
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.db import repo

    repo.init_db(f"sqlite:///{data_dir}/app.db")
    from app.llm import runner as runner_mod

    runner_mod.set_runner(FakeRunner())
    # Reset the in-memory vector store between tests.
    from app.rag import vectorstore as vs

    vs._MEMORY_SINGLETON = None
    from app.main import app

    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
