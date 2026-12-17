"""Model routes: discover, load (hot-swap), unload, current status."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.schemas import ModelLoadRequest
from app.core.config import get_settings
from app.core.errors import ModelNotLoadedError
from app.core.security import require_api_key
from app.db import repo
from app.llm.runner import discover_models, get_runner

router = APIRouter(tags=["models"], dependencies=[Depends(require_api_key)])


@router.get("/models")
def list_models() -> dict:
    s = get_settings()
    return {
        "models_dir": s.models_dir,
        "models": discover_models(s.models_dir),
        "backend": get_runner().backend,
    }


@router.post("/models/load")
def load_model(payload: ModelLoadRequest) -> dict:
    runner = get_runner()
    try:
        result = runner.load(payload.model, payload.load)
    except FileNotFoundError as e:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail=str(e)) from e
    except ModelNotLoadedError as e:
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail=str(e)) from e
    db = repo.get_session()
    try:
        repo.log_audit(db, "model.load", payload.model)
    finally:
        db.close()
    return result


@router.post("/models/unload")
def unload_model() -> dict:
    get_runner().unload()
    db = repo.get_session()
    try:
        repo.log_audit(db, "model.unload", "")
    finally:
        db.close()
    return {"loaded": False}


@router.get("/models/current")
def current_model() -> dict:
    r = get_runner()
    return {"backend": r.backend, "loaded": r.is_loaded, "model": r.current_model}
