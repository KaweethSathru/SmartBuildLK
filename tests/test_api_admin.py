"""FastAPI TestClient tests for Step 18 Admin Data Refresh API (v3.6 Section 25.11 & 25.13)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from src import config, refresh_jobs, refresh_pipeline
from tests.test_refresh_pipeline import build_synthetic_xlsx_from_active, migrate_with_stub_gate


def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, token: str = "test-secret-token") -> Path:
    snaps = tmp_path / "snapshots"
    monkeypatch.setattr(config, "SNAPSHOTS_DIR", snaps)
    monkeypatch.setattr(config, "ACTIVE_SNAPSHOT_FILE", snaps / "active.json")
    monkeypatch.setattr(config, "SNAPSHOT_HISTORY_FILE", snaps / "history.csv")
    if token:
        monkeypatch.setenv("SMARTBUILDLK_ADMIN_TOKEN", token)
    else:
        monkeypatch.delenv("SMARTBUILDLK_ADMIN_TOKEN", raising=False)
    return snaps


def test_admin_auth_503_disabled_and_401_invalid_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _isolate_env(monkeypatch, tmp_path, token="")
    migrate_with_stub_gate(monkeypatch)

    with TestClient(create_app()) as client:
        # Unset SMARTBUILDLK_ADMIN_TOKEN -> 503 Admin disabled
        r503 = client.get("/api/admin/snapshots")
        assert r503.status_code == 503
        assert "Admin disabled" in r503.json()["detail"]

        # Token set -> missing or wrong header returns 401; correct token returns 200
        monkeypatch.setenv("SMARTBUILDLK_ADMIN_TOKEN", "my-admin-token")
        assert client.get("/api/admin/snapshots").status_code == 401
        assert client.get("/api/admin/snapshots", headers={"X-Admin-Token": "wrong"}).status_code == 401

        ok = client.get("/api/admin/snapshots", headers={"X-Admin-Token": "my-admin-token"})
        assert ok.status_code == 200
        body = ok.json()
        assert body["active_snapshot_id"] == config.DEFAULT_SNAPSHOT_ID
        assert any(s["snapshot_id"] == config.DEFAULT_SNAPSHOT_ID and s["is_active"] for s in body["snapshots"])


def test_admin_upload_size_limit_and_409_concurrent_lock(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _isolate_env(monkeypatch, tmp_path, token="tok123")
    migrate_with_stub_gate(monkeypatch)
    headers = {"X-Admin-Token": "tok123"}

    with TestClient(create_app()) as client:
        # Upload size limit enforced (400)
        monkeypatch.setattr(config, "ADMIN_MAX_UPLOAD_MB", 0)
        r_big = client.post(
            "/api/admin/snapshots",
            headers=headers,
            files={
                "shop_a_file": ("a.xlsx", b"x" * 100, "application/octet-stream"),
                "shop_b_file": ("b.xlsx", b"y" * 100, "application/octet-stream"),
            },
        )
        assert r_big.status_code == 400
        assert "limit" in r_big.json()["detail"].lower()

        monkeypatch.setattr(config, "ADMIN_MAX_UPLOAD_MB", 10)

        # Rebuilding the live snapshot in place is refused (409) and leaves its files and gate report alone
        live_dir = refresh_jobs.snapshot_dir(config.DEFAULT_SNAPSHOT_ID)
        before = {p: p.read_bytes() for p in live_dir.rglob("*") if p.is_file()}
        r_live = client.post(f"/api/admin/snapshots/{config.DEFAULT_SNAPSHOT_ID}/rebuild", headers=headers)
        assert r_live.status_code == 409 and "live" in r_live.json()["detail"]
        assert {p: p.read_bytes() for p in live_dir.rglob("*") if p.is_file()} == before
        assert refresh_jobs.active_job_lock() is None

        # Hold a job lock -> 409 on upload, rebuild, publish, rollback
        refresh_jobs.snapshot_dir("2026-12-20_1").mkdir(parents=True)
        refresh_jobs.acquire_job_lock(config.DEFAULT_SNAPSHOT_ID, ("validate",), "job_lock_test", pid=os.getpid())
        try:
            r_lock_up = client.post(
                "/api/admin/snapshots",
                headers=headers,
                files={
                    "shop_a_file": ("a.xlsx", b"x" * 10, "application/octet-stream"),
                    "shop_b_file": ("b.xlsx", b"y" * 10, "application/octet-stream"),
                },
            )
            assert r_lock_up.status_code == 409
            r_lock_reb = client.post("/api/admin/snapshots/2026-12-20_1/rebuild", headers=headers)
            assert r_lock_reb.status_code == 409 and "live" not in r_lock_reb.json()["detail"]
            assert client.post(f"/api/admin/snapshots/{config.DEFAULT_SNAPSHOT_ID}/publish", headers=headers).status_code == 409
            assert client.post("/api/admin/rollback", headers=headers).status_code == 409
        finally:
            refresh_jobs.release_job_lock("job_lock_test")


def test_admin_full_api_flow_publish_reload_and_rollback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Exercise admin endpoints end-to-end and confirm live /api/health reload after publish and rollback."""
    _isolate_env(monkeypatch, tmp_path, token="tok-e2e")
    me_dir = tmp_path / "manual_entry"
    shutil.copytree(config.MANUAL_ENTRY_DIR, me_dir)
    monkeypatch.setattr(config, "MANUAL_ENTRY_DIR", me_dir)
    migrate_with_stub_gate(monkeypatch)

    syn_a, syn_b = build_synthetic_xlsx_from_active(
        tmp_path / "inputs",
        price_date="2026-12-20",
        price_bump_lkr=2000,
        include_new_unverified_cpu=True,
        include_warnings=False,
    )
    headers = {"X-Admin-Token": "tok-e2e"}

    # Patch start_job to run stages in-process under our monkeypatched tmp_path snapshot dir
    # (subprocess would read default repo config.SNAPSHOTS_DIR instead of tmp_path)
    def _inprocess_start_job(
        snapshot_id: str,
        stages: tuple[str, ...],
        *,
        extra_args: tuple[str, ...] = (),
        wait: bool = False,
    ) -> str:
        jid = "job_inproc_test"
        retrain = "--retrain-match-model" in extra_args
        refresh_pipeline.run_stages(snapshot_id, stages, manual_dir=me_dir, retrain_match_model=retrain, job_id=jid)
        return jid

    monkeypatch.setattr(refresh_jobs, "start_job", _inprocess_start_job)

    with TestClient(create_app()) as client:
        # Initial health shows migrated snapshot 2026-11-14_1
        h0 = client.get("/api/health").json()
        assert h0["snapshot_id"] == config.DEFAULT_SNAPSHOT_ID
        assert h0["price_dates"]["shop_a"] == "2026-11-14"

        # 1. Upload synthetic pair -> auto-runs stages 1–4
        r_up = client.post(
            "/api/admin/snapshots?wait=true",
            headers=headers,
            data={"note": "API e2e synthetic refresh"},
            files={
                "shop_a_file": ("shop_a.xlsx", syn_a.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                "shop_b_file": ("shop_b.xlsx", syn_b.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            },
        )
        assert r_up.status_code == 200
        sid = r_up.json()["snapshot_id"]
        assert sid == "2026-12-20_1"

        # 2. Status, validation, review, and manual-entry endpoints
        st = client.get(f"/api/admin/snapshots/{sid}/status", headers=headers)
        assert st.status_code == 200
        assert st.json()["stages"]["link"]["state"] == "done"

        val = client.get(f"/api/admin/snapshots/{sid}/validation", headers=headers)
        assert val.status_code == 200
        assert val.json()["valid"] is True

        rev = client.get(f"/api/admin/snapshots/{sid}/review?slot=cpu&page_size=200", headers=headers)
        assert rev.status_code == 200
        assert rev.json()["summary"]["total_rows"] > 0

        # Save a review decision (mark the new synthetic CPU as new_product)
        new_cpu_row = next(r for r in rev.json()["rows"] if "9999X" in r["new_product_name"])
        r_rev_post = client.post(
            f"/api/admin/snapshots/{sid}/review",
            headers=headers,
            json={"decisions": [{"row_id": new_cpu_row["row_id"], "decision": "new_product"}]},
        )
        assert r_rev_post.status_code == 200
        assert r_rev_post.json()["total_decided"] == 1

        # Manual-entry queue lists the new CPU; invalid entry returns 400 with field_errors
        q = client.get(f"/api/admin/snapshots/{sid}/manual-entry", headers=headers)
        assert q.status_code == 200
        assert q.json()["total"] >= 1

        r_me_bad = client.post(
            f"/api/admin/snapshots/{sid}/manual-entry",
            headers=headers,
            json={"entries": [{"slot": "cpu", "product_name": "X", "source_url": "", "date_verified": "", "fields": {}}]},
        )
        assert r_me_bad.status_code == 400
        assert "field_errors" in r_me_bad.json()["detail"]

        # Publish BEFORE rebuild / gate -> 409
        r_pub_early = client.post(f"/api/admin/snapshots/{sid}/publish", headers=headers)
        assert r_pub_early.status_code == 409

        # 3. Rebuild (stages 6–13)
        r_reb = client.post(f"/api/admin/snapshots/{sid}/rebuild?wait=true", headers=headers, json={"retrain_match_model": False})
        assert r_reb.status_code == 200

        # Diff & models endpoints
        diff = client.get(f"/api/admin/snapshots/{sid}/diff", headers=headers)
        assert diff.status_code == 200
        assert len(diff.json()["benchmark_build_diffs"]) == 12

        mods = client.get(f"/api/admin/models/{sid}", headers=headers)
        assert mods.status_code == 200
        assert mods.json()["price_model"] is not None
        assert mods.json()["match_model"] is not None

        # 4. Publish -> live /api/health immediately reloads to 2026-12-20_1
        r_pub = client.post(f"/api/admin/snapshots/{sid}/publish", headers=headers, json={"note": "Go live"})
        assert r_pub.status_code == 200
        assert r_pub.json()["reloaded"] is True

        h1 = client.get("/api/health").json()
        assert h1["snapshot_id"] == sid
        assert h1["price_dates"]["shop_a"] == "2026-12-20"

        # 5. Rollback -> live /api/health immediately reverts to 2026-11-14_1
        r_rb = client.post("/api/admin/rollback", headers=headers, json={"note": "Revert test"})
        assert r_rb.status_code == 200
        assert r_rb.json()["active_snapshot_id"] == config.DEFAULT_SNAPSHOT_ID
        assert r_rb.json()["reloaded"] is True

        h2 = client.get("/api/health").json()
        assert h2["snapshot_id"] == config.DEFAULT_SNAPSHOT_ID
        assert h2["price_dates"]["shop_a"] == "2026-11-14"
