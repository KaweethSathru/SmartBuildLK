"""Thin Admin Data Refresh FastAPI router (v3.6 Addendum Section 25.11).

Strictly transport, token authentication, and delegation to ``src.refresh_jobs``.
ZERO ML, optimiser, or pipeline imports (enforced by AST purity tests).
"""
from __future__ import annotations

import hmac
import os
from typing import Any, Literal, Optional, Union

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request as FastAPIRequest, UploadFile
from pydantic import BaseModel, Field

from src import config, refresh_jobs

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ---------------------------------------------------------------------------
# Token authentication (Section 25.2: 503 if unset, 401 if invalid/missing)
# ---------------------------------------------------------------------------
def require_admin_token(x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token")) -> None:
    expected = (os.environ.get("SMARTBUILDLK_ADMIN_TOKEN") or "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Admin disabled")
    provided = (x_admin_token or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-Admin-Token")


def _translate_error(exc: Exception) -> HTTPException:
    if isinstance(exc, refresh_jobs.JobConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, refresh_jobs.SnapshotNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, refresh_jobs.ValidationInputError):
        if exc.field_errors:
            return HTTPException(status_code=400, detail={"message": str(exc), "field_errors": exc.field_errors})
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Request payloads
# ---------------------------------------------------------------------------
class ReviewDecisionItem(BaseModel):
    row_id: str = Field(..., min_length=1)
    decision: Literal["accept", "new_product", "skip"]
    candidate_id: Optional[str] = None


class ReviewDecisionsBody(BaseModel):
    decisions: list[ReviewDecisionItem] = Field(default_factory=list)


class ManualEntryItem(BaseModel):
    slot: str
    product_name: str
    part_id: Optional[str] = ""
    shops: Optional[str] = ""
    shop: Optional[str] = ""
    source_url: str = ""
    date_verified: str = ""
    fields: dict[str, Any] = Field(default_factory=dict)


class ManualEntriesBody(BaseModel):
    entries: list[ManualEntryItem] = Field(default_factory=list)


class RebuildBody(BaseModel):
    retrain_match_model: bool = False


class PublishOrRollbackBody(BaseModel):
    note: str = ""


def _trigger_app_reload(request: FastAPIRequest) -> None:
    reload_fn = getattr(request.app.state, "reload_state", None)
    if callable(reload_fn):
        reload_fn()


# ---------------------------------------------------------------------------
# Section 25.11 Endpoints (13 routes)
# ---------------------------------------------------------------------------
@router.get("/snapshots", dependencies=[Depends(require_admin_token)])
def list_snapshots() -> dict[str, Any]:
    return refresh_jobs.list_snapshots()


@router.post("/snapshots", dependencies=[Depends(require_admin_token)])
async def create_snapshot(
    shop_a_file: UploadFile = File(...),
    shop_b_file: UploadFile = File(...),
    note: str = Form(default=""),
    wait: bool = Query(default=False),
) -> dict[str, Any]:
    # Pre-check lock before accepting upload work
    if refresh_jobs.active_job_lock() is not None:
        raise HTTPException(status_code=409, detail="Another refresh job is already running.")

    max_bytes = int(config.ADMIN_MAX_UPLOAD_MB) * 1024 * 1024
    bytes_a = await shop_a_file.read(max_bytes + 1)
    if len(bytes_a) > max_bytes:
        raise HTTPException(
            status_code=400,
            detail=f"shop_a_file exceeds the {config.ADMIN_MAX_UPLOAD_MB} MB upload limit.",
        )
    bytes_b = await shop_b_file.read(max_bytes + 1)
    if len(bytes_b) > max_bytes:
        raise HTTPException(
            status_code=400,
            detail=f"shop_b_file exceeds the {config.ADMIN_MAX_UPLOAD_MB} MB upload limit.",
        )

    try:
        status = refresh_jobs.create_staging_snapshot(
            bytes_a,
            bytes_b,
            shop_a_filename=shop_a_file.filename or "shop_a.xlsx",
            shop_b_filename=shop_b_file.filename or "shop_b.xlsx",
            note=note,
        )
        sid = status["snapshot_id"]
        job_id = refresh_jobs.start_job(sid, refresh_jobs.UPLOAD_AUTO_STAGES, wait=wait)
    except Exception as exc:
        raise _translate_error(exc) from exc

    return {
        "snapshot_id": sid,
        "job_id": job_id,
        "stages": list(refresh_jobs.UPLOAD_AUTO_STAGES),
        "status": refresh_jobs.job_status(sid),
    }


@router.get("/snapshots/{snapshot_id}/status", dependencies=[Depends(require_admin_token)])
def get_snapshot_status(snapshot_id: str) -> dict[str, Any]:
    try:
        return refresh_jobs.job_status(snapshot_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/snapshots/{snapshot_id}/validation", dependencies=[Depends(require_admin_token)])
def get_snapshot_validation(snapshot_id: str) -> dict[str, Any]:
    try:
        return refresh_jobs.read_report(snapshot_id, "validation_report.json")
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/snapshots/{snapshot_id}/review", dependencies=[Depends(require_admin_token)])
def get_snapshot_review(
    snapshot_id: str,
    slot: Optional[str] = Query(default=None),
    decision: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    try:
        return refresh_jobs.get_review_rows(
            snapshot_id, slot=slot, decision=decision, page=page, page_size=page_size,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/snapshots/{snapshot_id}/review", dependencies=[Depends(require_admin_token)])
def post_snapshot_review(
    snapshot_id: str,
    payload: Union[list[ReviewDecisionItem], ReviewDecisionsBody],
) -> dict[str, Any]:
    items = payload.decisions if isinstance(payload, ReviewDecisionsBody) else payload
    try:
        return refresh_jobs.save_review_decisions(
            snapshot_id, [item.model_dump() for item in items],
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/snapshots/{snapshot_id}/manual-entry", dependencies=[Depends(require_admin_token)])
def get_snapshot_manual_entry(snapshot_id: str) -> dict[str, Any]:
    try:
        return refresh_jobs.get_manual_entry_queue(snapshot_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/snapshots/{snapshot_id}/manual-entry", dependencies=[Depends(require_admin_token)])
def post_snapshot_manual_entry(
    snapshot_id: str,
    payload: Union[list[ManualEntryItem], ManualEntriesBody],
) -> dict[str, Any]:
    items = payload.entries if isinstance(payload, ManualEntriesBody) else payload
    try:
        return refresh_jobs.save_manual_entries(
            snapshot_id, [item.model_dump() for item in items],
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/snapshots/{snapshot_id}/rebuild", dependencies=[Depends(require_admin_token)])
def post_snapshot_rebuild(
    snapshot_id: str,
    payload: Optional[RebuildBody] = None,
    wait: bool = Query(default=False),
) -> dict[str, Any]:
    retrain = bool(payload.retrain_match_model) if payload is not None else False
    extra = ("--retrain-match-model",) if retrain else ()
    try:
        job_id = refresh_jobs.start_job(
            snapshot_id, refresh_jobs.REBUILD_STAGES, extra_args=extra, wait=wait,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc

    return {
        "snapshot_id": snapshot_id,
        "job_id": job_id,
        "stages": list(refresh_jobs.REBUILD_STAGES),
        "status": refresh_jobs.job_status(snapshot_id),
    }


@router.get("/snapshots/{snapshot_id}/diff", dependencies=[Depends(require_admin_token)])
def get_snapshot_diff(snapshot_id: str) -> dict[str, Any]:
    try:
        return refresh_jobs.read_report(snapshot_id, "diff_report.json")
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/snapshots/{snapshot_id}/publish", dependencies=[Depends(require_admin_token)])
def post_snapshot_publish(
    snapshot_id: str,
    request: FastAPIRequest,
    payload: Optional[PublishOrRollbackBody] = None,
) -> dict[str, Any]:
    note = payload.note if payload is not None else ""
    try:
        res = refresh_jobs.publish(snapshot_id, note=note)
    except Exception as exc:
        raise _translate_error(exc) from exc
    _trigger_app_reload(request)
    return {**res, "reloaded": True}


@router.post("/rollback", dependencies=[Depends(require_admin_token)])
def post_rollback(
    request: FastAPIRequest,
    payload: Optional[PublishOrRollbackBody] = None,
) -> dict[str, Any]:
    note = payload.note if payload is not None else ""
    try:
        new_active = refresh_jobs.rollback(note=note)
    except Exception as exc:
        raise _translate_error(exc) from exc
    _trigger_app_reload(request)
    return {"active_snapshot_id": new_active, "reloaded": True}


@router.get("/models/{snapshot_id}", dependencies=[Depends(require_admin_token)])
def get_snapshot_models(snapshot_id: str) -> dict[str, Any]:
    try:
        return refresh_jobs.read_model_metrics(snapshot_id)
    except Exception as exc:
        raise _translate_error(exc) from exc
