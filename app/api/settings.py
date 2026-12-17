"""Settings + presets: GET/PUT settings, CRUD presets, import/export config."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException

from app.api.schemas import PresetCreate
from app.core.config import get_settings
from app.core.security import require_api_key
from app.core.settings_validation import validate_patch
from app.db import repo, repo_extra
from app.db.models import Preset

router = APIRouter(tags=["settings"], dependencies=[Depends(require_api_key)])


@router.get("/settings")
def get_settings_api() -> dict:
    s = get_settings()
    db = repo.get_session()
    try:
        merged = dict(s.yaml_config)
        # Masked: secret-looking values never leave the backend in full.
        merged["overrides"] = repo_extra.mask_settings(repo.get_all_settings(db))
        merged["env"] = {
            "llm_backend": s.llm_backend,
            "embedding_kind": s.embedding_kind,
            "embedding_model": s.embedding_model,
            "models_dir": s.models_dir,
        }
        return merged
    finally:
        db.close()


@router.put("/settings")
def put_settings(patch: dict) -> dict:
    """Save UI overrides. Takes effect immediately (next request merges
    them) — no restart required. Known keys are type/range validated
    (400 on bad values); unknown keys are still stored, but listed in
    ``unknown_keys`` so a typo is visible instead of silently ignored."""
    db = repo.get_session()
    try:
        # A masked placeholder must never overwrite a real stored secret.
        clean = {k: v for k, v in patch.items() if v != "***set***"}
        _, unknown, error = validate_patch(clean)
        if error:
            raise HTTPException(status_code=400, detail=error)
        overrides = repo_extra.mask_settings(repo.set_settings(db, clean))
        repo.log_audit(db, "settings.update", "settings", ",".join(sorted(clean)))
        return {"overrides": overrides, "unknown_keys": unknown}
    finally:
        db.close()


@router.get("/presets")
def list_presets() -> dict:
    presets = []
    preset_dir = Path(__file__).resolve().parents[2] / "config" / "presets"
    for p in sorted(preset_dir.glob("*.yaml")):
        with p.open() as f:
            presets.append(yaml.safe_load(f) or {})
    db = repo.get_session()
    try:
        for row in db.query(Preset).all():
            presets.append({"name": row.name, **json.loads(row.config_json or "{}")})
    finally:
        db.close()
    return {"presets": presets}


@router.post("/presets")
def create_preset(payload: PresetCreate) -> dict:
    db = repo.get_session()
    try:
        row = db.query(Preset).filter_by(name=payload.name).first()
        if row:
            row.config_json = json.dumps(payload.config)
        else:
            db.add(Preset(name=payload.name, config_json=json.dumps(payload.config)))
        db.commit()
        return {"name": payload.name, "config": payload.config}
    finally:
        db.close()


@router.post("/presets/{name}/apply")
def apply_preset(name: str) -> dict:
    db = repo.get_session()
    try:
        preset_dir = Path(__file__).resolve().parents[2] / "config" / "presets"
        cfg = None
        for p in preset_dir.glob("*.yaml"):
            data = yaml.safe_load(p.open()) or {}
            if data.get("name") == name:
                cfg = data
        if cfg is None:
            row = db.query(Preset).filter_by(name=name).first()
            if row:
                cfg = json.loads(row.config_json or "{}")
        if cfg is None:
            raise HTTPException(status_code=404, detail="Preset not found")
        # v1.7 audit P2: apply_preset previously bypassed the
        # validation PUT /settings enforces, so a preset could store
        # out-of-range values. Validate the flattened patch the same
        # way (400 on bad values; unknown keys are stored but listed,
        # matching PUT behaviour).
        # Flatten nested preset sections into override keys, namespacing
        # retrieval keys (retrieval_top_k) so they never overwrite
        # generation.top_k in the merged config.
        flat: dict = {}
        for section, values in cfg.items():
            if isinstance(values, dict):
                if section == "retrieval":
                    for k, v in values.items():
                        flat["mode" if k == "mode" else f"retrieval_{k}"] = v
                else:
                    flat.update(values)
            elif section not in ("name", "description"):
                flat[section] = values
        _, unknown, error = validate_patch(flat)
        if error:
            raise HTTPException(status_code=400, detail=error)
        # v1.7 audit P1: previously returned raw settings, leaking
        # pre-existing tokens to anyone who applied a preset by name.
        return {
            "applied": name,
            "overrides": repo_extra.mask_settings(repo.set_settings(db, flat)),
            "unknown_keys": unknown,
        }
    finally:
        db.close()
