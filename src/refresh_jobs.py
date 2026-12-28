"""Pure subprocess job runner, snapshot store, review/manual-entry store, and atomic publish/rollback
for the Admin Data Refresh pipeline (v3.6 Addendum Section 25).

Strictly stdlib + ``src.config`` ONLY — ZERO imports of ``sklearn``, ``scipy``, ``ortools``,
``pandas``, ``rapidfuzz``, ``refresh_pipeline``, or any ML/optimiser module (enforced by AST tests).
"""
from __future__ import annotations

import csv
import ctypes
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from src import config

SNAPSHOT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{3,64}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URL_RE = re.compile(r"^https?://\S+$", re.I)

PIPELINE_STAGES: tuple[str, ...] = (
    "upload",
    "validate",
    "clean",
    "link",
    "review",
    "build_catalogues",
    "ml3_apply",
    "reference_set",
    "tiers",
    "price_model",
    "match_model_retrain",
    "harness",
    "diff",
)
UPLOAD_AUTO_STAGES: tuple[str, ...] = ("upload", "validate", "clean", "link")
REBUILD_STAGES: tuple[str, ...] = (
    "build_catalogues",
    "ml3_apply",
    "reference_set",
    "tiers",
    "price_model",
    "match_model_retrain",
    "harness",
    "diff",
)

MANUAL_ENTRY_SLOT_FILE: dict[str, tuple[str, tuple[str, ...]]] = {
    "cpu": (
        "01_cpus_manual_entry.csv",
        (
            "part_id", "shops", "product_name", "socket", "cores", "threads",
            "processor_power_w", "power_definition", "boxed_cooler_included",
            "integrated_graphics", "source_url", "date_verified",
        ),
    ),
    "motherboard": (
        "02_motherboards_manual_entry.csv",
        (
            "part_id", "shops", "product_name", "socket", "chipset",
            "form_factor", "memory_type", "source_url", "date_verified",
        ),
    ),
    "gpu": (
        "03_gpus_manual_entry.csv",
        (
            "part_id", "shops", "product_name", "gpu_model", "vram_gb",
            "length_mm", "board_power_w", "recommended_psu_w",
            "source_url", "date_verified",
        ),
    ),
    "case": (
        "04_cases_manual_entry.csv",
        (
            "part_id", "shops", "product_name", "supported_form_factors",
            "max_gpu_length_mm", "max_cooler_height_mm",
            "drive_bays_3_5", "drive_bays_2_5", "source_url", "date_verified",
        ),
    ),
    "ml3_cpu": (
        "05_ml3_features_manual_entry.csv",
        (
            "product_id", "shop", "shop_product_name", "metric",
            "release_year", "cores", "threads", "boost_clock_ghz",
            "l3_cache_mb", "has_3d_vcache", "tdp_w", "brand",
            "source_url", "date_verified",
        ),
    ),
}

# Strict Section 25.7 numeric range checks: field -> (type, min_val, max_val)
_NUMERIC_FIELD_BOUNDS: dict[str, tuple[str, float, float]] = {
    "processor_power_w": ("int", 15, 400),
    "cores": ("int", 1, 192),
    "threads": ("int", 1, 384),
    "release_year": ("int", 2015, 2035),
    "boost_clock_ghz": ("float", 1.0, 7.5),
    "l3_cache_mb": ("float", 1.0, 512.0),
    "has_3d_vcache": ("int", 0, 1),
    "tdp_w": ("int", 15, 400),
    "vram_gb": ("int", 1, 128),
    "length_mm": ("float", 100.0, 450.0),
    "board_power_w": ("int", 15, 800),
    "recommended_psu_w": ("int", 200, 1600),
    "max_gpu_length_mm": ("float", 150.0, 600.0),
    "max_cooler_height_mm": ("float", 50.0, 250.0),
    "drive_bays_3_5": ("int", 0, 12),
    "drive_bays_2_5": ("int", 0, 16),
}
_BOOL_FIELDS: frozenset[str] = frozenset({"boxed_cooler_included", "integrated_graphics"})


class JobConflictError(RuntimeError):
    """Raised when a concurrent refresh job is running or publish/rollback preconditions fail (HTTP 409)."""


class SnapshotNotFoundError(FileNotFoundError):
    """Raised when a requested snapshot ID does not exist (HTTP 404)."""


class ValidationInputError(ValueError):
    """Raised on invalid admin input payloads (HTTP 400); carries optional structured field errors."""

    def __init__(self, message: str, field_errors: Optional[list[dict[str, Any]]] = None) -> None:
        super().__init__(message)
        self.field_errors: list[dict[str, Any]] = field_errors or []


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_name(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip()).casefold()


def validate_snapshot_id(snapshot_id: str) -> str:
    sid = str(snapshot_id or "").strip()
    if not SNAPSHOT_ID_RE.fullmatch(sid) or ".." in sid:
        raise ValidationInputError(f"Invalid snapshot_id {snapshot_id!r}.")
    return sid


def snapshot_dir(snapshot_id: str) -> Path:
    sid = validate_snapshot_id(snapshot_id)
    return config.SNAPSHOTS_DIR / sid


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, path)


def _atomic_write_json(path: Path, payload: Any) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def peek_excel_price_date(xlsx_path: Path) -> Optional[str]:
    """Pure-stdlib best-effort inspection of the first ``Price date`` value in an ``.xlsx`` file."""
    try:
        with zipfile.ZipFile(xlsx_path, "r") as zf:
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                root_ss = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in root_ss.iter():
                    if si.tag.endswith("}si") or si.tag == "si":
                        chunks = [t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"]
                        shared_strings.append("".join(chunks))

            sheet_paths = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            for sp in sheet_paths:
                root = ET.fromstring(zf.read(sp))
                date_col_letters: Optional[str] = None
                for row_el in root.iter():
                    if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                        continue
                    row_vals: dict[str, str] = {}
                    for c_el in row_el:
                        if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                            continue
                        ref = c_el.attrib.get("r", "")
                        col_letters = "".join(ch for ch in ref if ch.isalpha())
                        ctype = c_el.attrib.get("t", "")
                        v_el = next((ch for ch in c_el if ch.tag.endswith("}v") or ch.tag == "v"), None)
                        raw_v = ""
                        if v_el is not None and v_el.text is not None:
                            if ctype == "s":
                                idx = int(v_el.text)
                                raw_v = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                            else:
                                raw_v = v_el.text.strip()
                        elif ctype == "inlineStr":
                            raw_v = "".join(t.text or "" for t in c_el.iter() if t.tag.endswith("}t") or t.tag == "t")
                        row_vals[col_letters] = raw_v

                    if date_col_letters is None:
                        for cl, val in row_vals.items():
                            if val.strip().lower() == "price date":
                                date_col_letters = cl
                                break
                        continue

                    cand = row_vals.get(date_col_letters, "").strip()
                    if not cand:
                        continue
                    m = re.match(r"^(\d{4}-\d{2}-\d{2})", cand)
                    if m:
                        return m.group(1)
                    try:
                        serial = float(cand)
                        if 40000 <= serial <= 60000:
                            dt = date(1899, 12, 30) + timedelta(days=int(serial))
                            return dt.isoformat()
                    except ValueError:
                        pass
    except Exception:
        return None
    return None


def next_snapshot_id(price_date: Optional[str] = None) -> str:
    """Return ``<YYYY-MM-DD>_<n>`` auto-incrementing ``n`` for same-day refreshes (Section 25.3)."""
    base_date = price_date if (price_date and ISO_DATE_RE.fullmatch(price_date)) else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    config.SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    max_n = 0
    prefix = f"{base_date}_"
    for child in config.SNAPSHOTS_DIR.iterdir():
        if child.is_dir() and child.name.startswith(prefix):
            suffix = child.name[len(prefix):]
            if suffix.isdigit():
                max_n = max(max_n, int(suffix))
    return f"{base_date}_{max_n + 1}"


# ---------------------------------------------------------------------------
# Concurrency lock (data/snapshots/.refresh.lock)
# ---------------------------------------------------------------------------
def _lock_path() -> Path:
    return config.SNAPSHOTS_DIR / ".refresh.lock"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                return bool(ok and exit_code.value == STILL_ACTIVE)
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def active_job_lock() -> Optional[dict[str, Any]]:
    """Return live lock payload if a refresh job is currently running, cleaning stale locks."""
    lp = _lock_path()
    if not lp.is_file():
        return None
    payload = _read_json(lp)
    if not isinstance(payload, dict):
        try:
            lp.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    pid = int(payload.get("pid", -1))
    if not _pid_alive(pid):
        try:
            lp.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    return payload


def acquire_job_lock(snapshot_id: str, stages: Sequence[str], job_id: str, pid: int) -> None:
    """Atomically acquire ``.refresh.lock`` or raise ``JobConflictError`` if another live job holds it."""
    config.SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    live = active_job_lock()
    if live is not None:
        raise JobConflictError(
            f"Another refresh job ({live.get('job_id')}) is already running for snapshot {live.get('snapshot_id')}."
        )
    lp = _lock_path()
    payload = {
        "job_id": job_id,
        "snapshot_id": snapshot_id,
        "stages": list(stages),
        "pid": int(pid),
        "started_at": _utc_now(),
    }
    try:
        fd = os.open(str(lp), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
    except FileExistsError as exc:
        raise JobConflictError("Another refresh job is already running.") from exc


def update_job_lock_pid(job_id: str, pid: int) -> None:
    lp = _lock_path()
    payload = _read_json(lp)
    if isinstance(payload, dict) and payload.get("job_id") == job_id:
        payload["pid"] = int(pid)
        _atomic_write_json(lp, payload)


def release_job_lock(job_id: Optional[str] = None) -> None:
    lp = _lock_path()
    if not lp.is_file():
        return
    if job_id is not None:
        payload = _read_json(lp)
        if isinstance(payload, dict) and payload.get("job_id") not in (None, job_id):
            return
    try:
        lp.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Staging creation & subprocess job execution (Section 25.10)
# ---------------------------------------------------------------------------
def create_staging_snapshot(
    shop_a_bytes: bytes,
    shop_b_bytes: bytes,
    *,
    shop_a_filename: str = "shop_a.xlsx",
    shop_b_filename: str = "shop_b.xlsx",
    note: str = "",
    snapshot_id: Optional[str] = None,
) -> dict[str, Any]:
    """Validate upload sizes, create staged snapshot directory + raw copies + initial ``status.json``."""
    max_bytes = int(config.ADMIN_MAX_UPLOAD_MB) * 1024 * 1024
    if not shop_a_bytes or not shop_b_bytes:
        raise ValidationInputError("Both shop_a_file and shop_b_file must be non-empty.")
    if len(shop_a_bytes) > max_bytes:
        raise ValidationInputError(f"shop_a_file exceeds the {config.ADMIN_MAX_UPLOAD_MB} MB limit.")
    if len(shop_b_bytes) > max_bytes:
        raise ValidationInputError(f"shop_b_file exceeds the {config.ADMIN_MAX_UPLOAD_MB} MB limit.")

    # Write temporarily into snapshots dir to peek price date cleanly
    config.SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    tmp_probe = config.SNAPSHOTS_DIR / f".probe_{uuid.uuid4().hex[:8]}.xlsx"
    detected_date: Optional[str] = None
    try:
        tmp_probe.write_bytes(shop_a_bytes)
        detected_date = peek_excel_price_date(tmp_probe)
        if detected_date is None:
            tmp_probe.write_bytes(shop_b_bytes)
            detected_date = peek_excel_price_date(tmp_probe)
    finally:
        tmp_probe.unlink(missing_ok=True)

    sid = validate_snapshot_id(snapshot_id) if snapshot_id else next_snapshot_id(detected_date)
    sdir = snapshot_dir(sid)
    for sub in ("raw", "interim", "processed", "models", "reports"):
        (sdir / sub).mkdir(parents=True, exist_ok=True)

    raw_a = sdir / "raw" / "shop_a.xlsx"
    raw_b = sdir / "raw" / "shop_b.xlsx"
    raw_a.write_bytes(shop_a_bytes)
    raw_b.write_bytes(shop_b_bytes)

    now = _utc_now()
    status = {
        "snapshot_id": sid,
        "created_at": now,
        "updated_at": now,
        "note": str(note or "").strip(),
        "state": "staged",
        "current_stage": "upload",
        "job_id": None,
        "published": False,
        "published_at": None,
        "files": {
            "shop_a": {
                "original_filename": shop_a_filename,
                "stored_path": "raw/shop_a.xlsx",
                "bytes": len(shop_a_bytes),
                "sha256": sha256_bytes(shop_a_bytes),
            },
            "shop_b": {
                "original_filename": shop_b_filename,
                "stored_path": "raw/shop_b.xlsx",
                "bytes": len(shop_b_bytes),
                "sha256": sha256_bytes(shop_b_bytes),
            },
        },
        "stages": {
            "upload": {
                "state": "done",
                "started_at": now,
                "finished_at": now,
                "message": "Uploaded raw shop price lists.",
            }
        },
        "errors": [],
    }
    _atomic_write_json(sdir / "status.json", status)
    return status


# Files the publish gate solves against. Their checksums tie a gate result to one exact build.
GATE_CHECKED_FILES: tuple[str, ...] = ("catalogue_shop_a.csv", "catalogue_shop_b.csv", "market_reference_set.csv")


def gate_checksums(sdir: Path) -> dict[str, str]:
    """Return SHA-256 checksums of the staged files that the publish gate checks."""
    proc_dir = sdir / "processed"
    return {
        name: sha256_bytes((proc_dir / name).read_bytes())
        for name in GATE_CHECKED_FILES
        if (proc_dir / name).is_file()
    }


def gate_is_current(sdir: Path) -> bool:
    """Return True only if the publish gate passed on exactly the files now staged in ``sdir``."""
    harness = _read_json(sdir / "reports" / "harness_report.json")
    if not isinstance(harness, dict) or not harness.get("passed", False):
        return False
    return bool(harness.get("checked_files")) and harness["checked_files"] == gate_checksums(sdir)


def start_job(
    snapshot_id: str,
    stages: tuple[str, ...],
    *,
    extra_args: tuple[str, ...] = (),
    wait: bool = False,
) -> str:
    """Start a background ``python -m src.refresh_pipeline`` job under ``.refresh.lock`` (Section 25.10)."""
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")
    if not stages:
        raise ValidationInputError("At least one pipeline stage must be specified.")
    invalid = [st for st in stages if st not in PIPELINE_STAGES]
    if invalid:
        raise ValidationInputError(f"Unknown pipeline stage(s): {invalid}")
    if sid == config.active_snapshot_id():
        raise JobConflictError(
            f"Snapshot {sid!r} is live, so it cannot be rebuilt in place. Upload the price lists as a new snapshot instead."
        )

    job_id = f"job_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    acquire_job_lock(sid, stages, job_id, pid=os.getpid())

    reports_dir = sdir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    log_path = reports_dir / "pipeline.log"
    # An earlier gate result no longer applies once a job starts, even if the job later fails.
    (reports_dir / "harness_report.json").unlink(missing_ok=True)

    # Update status.json before launching worker
    status = _read_json(sdir / "status.json", default={}) or {}
    now = _utc_now()
    status["snapshot_id"] = sid
    status["state"] = "running"
    status["job_id"] = job_id
    status["current_stage"] = stages[0]
    status["updated_at"] = now
    status["errors"] = []
    status.setdefault("stages", {})
    for st in stages:
        status["stages"][st] = {"state": "pending", "updated_at": now}
    _atomic_write_json(sdir / "status.json", status)

    cmd = [
        sys.executable,
        "-m",
        "src.refresh_pipeline",
        "--snapshot",
        sid,
        "--stages",
        ",".join(stages),
        "--job-id",
        job_id,
        *extra_args,
    ]

    try:
        log_fh = log_path.open("a", encoding="utf-8")
        log_fh.write(f"\n=== [{now}] Starting {job_id}: {' '.join(cmd)} ===\n")
        log_fh.flush()
        proc = subprocess.Popen(
            cmd,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            cwd=str(config.PROJECT_ROOT),
        )
        update_job_lock_pid(job_id, proc.pid)
        log_fh.close()
    except Exception:
        release_job_lock(job_id)
        raise

    if wait:
        proc.wait()
        release_job_lock(job_id)

    return job_id


def job_status(snapshot_id: str) -> dict[str, Any]:
    """Return ``status.json`` augmented with live lock/log info for ``snapshot_id``."""
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")
    status = _read_json(sdir / "status.json", default={"snapshot_id": sid, "state": "unknown", "stages": {}})
    lock = active_job_lock()
    is_running = bool(lock is not None and lock.get("snapshot_id") == sid)
    status["job_running"] = is_running
    status["active_lock"] = lock if is_running else None
    log_path = sdir / "reports" / "pipeline.log"
    status["log_available"] = log_path.is_file()
    return status


# ---------------------------------------------------------------------------
# Snapshot listing, reports, and model metrics
# ---------------------------------------------------------------------------
def read_active_pointer() -> dict[str, Any]:
    data = _read_json(config.ACTIVE_SNAPSHOT_FILE)
    if isinstance(data, dict) and data.get("snapshot_id"):
        return data
    return {"snapshot_id": config.DEFAULT_SNAPSHOT_ID, "published_at": None, "previous": None}


def read_history() -> list[dict[str, str]]:
    hpath = config.SNAPSHOT_HISTORY_FILE
    if not hpath.is_file():
        return []
    with hpath.open("r", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _append_history(action: str, snapshot_id: str, previous: Optional[str], note: str = "") -> None:
    hpath = config.SNAPSHOT_HISTORY_FILE
    hpath.parent.mkdir(parents=True, exist_ok=True)
    exists = hpath.is_file()
    fieldnames = ["timestamp", "action", "snapshot_id", "previous", "note"]
    with hpath.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        if not exists:
            writer.writeheader()
        writer.writerow({
            "timestamp": _utc_now(),
            "action": action,
            "snapshot_id": snapshot_id,
            "previous": previous or "",
            "note": note,
        })


def list_snapshots() -> dict[str, Any]:
    """List all snapshot folders, active/previous IDs, and publish/rollback history."""
    active_ptr = read_active_pointer()
    active_id = str(active_ptr.get("snapshot_id") or "")
    prev_id = active_ptr.get("previous")
    lock = active_job_lock()

    snapshots: list[dict[str, Any]] = []
    if config.SNAPSHOTS_DIR.is_dir():
        for child in sorted(config.SNAPSHOTS_DIR.iterdir(), key=lambda p: p.name, reverse=True):
            if not child.is_dir() or child.name.startswith("."):
                continue
            st = _read_json(child / "status.json", default={}) or {}
            harness = _read_json(child / "reports" / "harness_report.json")
            gate_passed = isinstance(harness, dict) and bool(harness.get("passed", False))
            if gate_passed and harness.get("checked_files"):  # reports published before v3.6.1 have no checksums
                gate_passed = gate_is_current(child)
            snapshots.append({
                "snapshot_id": child.name,
                "state": st.get("state", "unknown"),
                "current_stage": st.get("current_stage"),
                "created_at": st.get("created_at"),
                "updated_at": st.get("updated_at"),
                "published_at": st.get("published_at"),
                "note": st.get("note", ""),
                "is_active": child.name == active_id,
                "is_previous": child.name == prev_id,
                "gate_passed": gate_passed,
            })

    return {
        "active_snapshot_id": active_id,
        "previous_snapshot_id": prev_id,
        "published_at": active_ptr.get("published_at"),
        "active_job": lock,
        "snapshots": snapshots,
        "history": read_history(),
    }


def read_report(snapshot_id: str, report_filename: str) -> dict[str, Any]:
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")
    rpath = sdir / "reports" / report_filename
    data = _read_json(rpath)
    if data is None:
        raise SnapshotNotFoundError(f"Report {report_filename!r} not yet generated for snapshot {sid!r}.")
    return data


def read_model_metrics(snapshot_id: str) -> dict[str, Any]:
    """Read saved ML-3, Model A, Model B (and optional Model C) metrics JSON for ``snapshot_id``."""
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")
    mdir = sdir / "models"
    fallback_dir = config.MODELS_DIR

    def _load(fname: str) -> Optional[dict[str, Any]]:
        for base in (mdir, fallback_dir):
            p = base / fname
            if p.is_file():
                return _read_json(p)
        return None

    return {
        "snapshot_id": sid,
        "ml3": {
            "cpu_mt": _load(f"ml3_cpu_mt_{sid}_metrics.json"),
            "gpu_compute": _load(f"ml3_gpu_compute_{sid}_metrics.json"),
        },
        "price_model": _load(f"price_model_{sid}_metrics.json"),
        "match_model": _load(f"match_model_{sid}_metrics.json"),
        "weight_learning": _load("learned_use_weights.json"),
    }


# ---------------------------------------------------------------------------
# Stage 5 part 1: Match review (Section 25.6)
# ---------------------------------------------------------------------------
def _load_review_decisions_map(sdir: Path) -> dict[str, dict[str, str]]:
    rpath = sdir / "interim" / "review_decisions.csv"
    if not rpath.is_file():
        return {}
    out: dict[str, dict[str, str]] = {}
    with rpath.open("r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rid = (row.get("row_id") or "").strip()
            if rid:
                out[rid] = dict(row)
    return out


def get_review_rows(
    snapshot_id: str,
    *,
    slot: Optional[str] = None,
    decision: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """Return paged match-review rows merged with saved admin decisions + 10 auto-accept spot checks."""
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")
    lpath = sdir / "interim" / "link_decisions.csv"
    if not lpath.is_file():
        return {
            "snapshot_id": sid,
            "total": 0,
            "page": page,
            "page_size": page_size,
            "summary": {},
            "rows": [],
            "auto_accept_spot_check": [],
        }

    saved_map = _load_review_decisions_map(sdir)
    all_rows: list[dict[str, Any]] = []
    counts_by_decision: dict[str, int] = {}
    auto_accept_rows: list[dict[str, Any]] = []

    with lpath.open("r", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            row_id = str(r.get("row_id", "")).strip()
            sugg = str(r.get("suggested_decision", "")).strip()
            counts_by_decision[sugg] = counts_by_decision.get(sugg, 0) + 1

            candidates: list[dict[str, Any]] = []
            for rank in (1, 2, 3):
                cid = (r.get(f"cand{rank}_id") or "").strip()
                cname = (r.get(f"cand{rank}_name") or "").strip()
                if not cid and not cname:
                    continue
                p_txt = (r.get(f"cand{rank}_p") or "").strip()
                sim_txt = (r.get(f"cand{rank}_sim") or "").strip()
                candidates.append({
                    "rank": rank,
                    "candidate_id": cid,
                    "candidate_name": cname,
                    "p": float(p_txt) if p_txt else None,
                    "similarity": float(sim_txt) if sim_txt else None,
                    "veto_reason": (r.get(f"cand{rank}_veto") or "").strip() or None,
                })

            saved = saved_map.get(row_id)
            item = {
                "row_id": row_id,
                "task": str(r.get("task", "B1")),
                "shop": str(r.get("shop", "")),
                "slot": str(r.get("slot", "")),
                "new_product_name": str(r.get("new_product_name", "")),
                "brand": str(r.get("brand", "")),
                "suggested_decision": sugg,
                "veto_reason": (r.get("veto_reason") or "").strip() or None,
                "candidates": candidates,
                "admin_decision": saved.get("decision") if saved else None,
                "admin_candidate_id": saved.get("candidate_id") if saved else None,
                "decided_at": saved.get("decided_at") if saved else None,
            }
            if sugg == "auto_accept":
                auto_accept_rows.append(item)
            all_rows.append(item)

    filtered = all_rows
    if slot:
        filtered = [r for r in filtered if r["slot"] == slot]
    if decision:
        filtered = [r for r in filtered if r["suggested_decision"] == decision]

    total = len(filtered)
    p_num = max(1, int(page))
    p_sz = max(1, min(200, int(page_size)))
    start = (p_num - 1) * p_sz
    paged = filtered[start : start + p_sz]

    rng = random.Random(config.RANDOM_SEED)
    spot_check = rng.sample(auto_accept_rows, min(10, len(auto_accept_rows))) if auto_accept_rows else []

    return {
        "snapshot_id": sid,
        "total": total,
        "page": p_num,
        "page_size": p_sz,
        "summary": {
            "total_rows": len(all_rows),
            "by_suggested_decision": counts_by_decision,
            "decided_by_admin": len(saved_map),
        },
        "rows": paged,
        "auto_accept_spot_check": spot_check,
    }


def save_review_decisions(snapshot_id: str, decisions: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Save admin match review decisions to ``interim/review_decisions.csv`` (Section 25.6)."""
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")

    valid_decisions = {"accept", "new_product", "skip"}
    saved_map = _load_review_decisions_map(sdir)
    now = _utc_now()
    errors: list[dict[str, Any]] = []

    for idx, item in enumerate(decisions):
        row_id = str(item.get("row_id") or "").strip()
        dec = str(item.get("decision") or "").strip().lower()
        cand_id = str(item.get("candidate_id") or "").strip()
        if not row_id:
            errors.append({"index": idx, "field": "row_id", "message": "row_id is required."})
            continue
        if dec not in valid_decisions:
            errors.append({
                "index": idx,
                "field": "decision",
                "message": f"Invalid decision {dec!r}; expected one of {sorted(valid_decisions)}.",
            })
            continue
        if dec == "accept" and not cand_id:
            errors.append({
                "index": idx,
                "field": "candidate_id",
                "message": "candidate_id is required when decision is 'accept'.",
            })
            continue
        saved_map[row_id] = {
            "row_id": row_id,
            "decision": dec,
            "candidate_id": cand_id if dec == "accept" else "",
            "decided_by": "admin",
            "decided_at": now,
        }

    if errors:
        raise ValidationInputError("Invalid review decisions.", field_errors=errors)

    rpath = sdir / "interim" / "review_decisions.csv"
    rpath.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["row_id", "decision", "candidate_id", "decided_by", "decided_at"]
    tmp = rpath.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for rid in sorted(saved_map):
            writer.writerow({k: saved_map[rid].get(k, "") for k in fieldnames})
    os.replace(tmp, rpath)

    status = _read_json(sdir / "status.json", default={}) or {}
    status.setdefault("stages", {})["review"] = {
        "state": "done",
        "updated_at": now,
        "decided_rows": len(saved_map),
    }
    status["updated_at"] = now
    _atomic_write_json(sdir / "status.json", status)

    return {"snapshot_id": sid, "saved_count": len(decisions), "total_decided": len(saved_map)}


# ---------------------------------------------------------------------------
# Stage 5 part 2: Manual-entry queue & validated append (Section 25.7)
# ---------------------------------------------------------------------------
def _verified_names_in_manual_csv(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    names: set[str] = set()
    with path.open("r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            nm = (row.get("product_name") or row.get("shop_product_name") or "").strip()
            src = (row.get("source_url") or "").strip()
            dt = (row.get("date_verified") or "").strip()
            if nm and (src or dt):
                names.add(_normalize_name(nm))
    return names


def get_manual_entry_queue(snapshot_id: str, manual_dir: Optional[Path] = None) -> dict[str, Any]:
    """Return the manual-entry queue for ``snapshot_id`` with live completion progress."""
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")
    qpath = sdir / "interim" / "manual_entry_queue.json"
    items: list[dict[str, Any]] = _read_json(qpath, default=[]) or []

    mdir = manual_dir if manual_dir is not None else config.MANUAL_ENTRY_DIR
    verified_by_slot = {
        sl: _verified_names_in_manual_csv(mdir / fname)
        for sl, (fname, _cols) in MANUAL_ENTRY_SLOT_FILE.items()
    }

    enriched: list[dict[str, Any]] = []
    completed = 0
    for item in items:
        slot = str(item.get("slot", ""))
        pname = str(item.get("product_name", ""))
        is_done = _normalize_name(pname) in verified_by_slot.get(slot, set())
        if is_done:
            completed += 1
        enriched.append({**item, "completed": is_done})

    return {
        "snapshot_id": sid,
        "total": len(enriched),
        "completed": completed,
        "remaining": len(enriched) - completed,
        "progress_text": f"{completed} of {len(enriched)} products complete",
        "items": enriched,
    }


def _validate_manual_field(field: str, raw_val: Any) -> tuple[Optional[Any], Optional[str]]:
    if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
        return None, None
    if field in _BOOL_FIELDS:
        if isinstance(raw_val, bool):
            return raw_val, None
        low = str(raw_val).strip().lower()
        if low in ("true", "1", "yes"):
            return True, None
        if low in ("false", "0", "no"):
            return False, None
        return None, f"{field} must be boolean (true/false)."
    if field in _NUMERIC_FIELD_BOUNDS:
        kind, lo, hi = _NUMERIC_FIELD_BOUNDS[field]
        try:
            fval = float(raw_val)
        except (TypeError, ValueError):
            return None, f"{field} must be a number."
        if kind == "int":
            if not fval.is_integer():
                return None, f"{field} must be a whole integer."
            val: Any = int(fval)
        else:
            val = round(fval, 2)
        if not (lo <= float(val) <= hi):
            return None, f"{field} must be between {lo:g} and {hi:g} (got {val})."
        return val, None
    text = str(raw_val).strip()
    if field == "socket" and text not in config.SOCKETS:
        return None, f"socket must be one of {list(config.SOCKETS)} (got {text!r})."
    if field == "form_factor" and text not in config.FORM_FACTORS:
        return None, f"form_factor must be one of {list(config.FORM_FACTORS)} (got {text!r})."
    if field == "memory_type" and text not in config.MEMORY_TYPES:
        return None, f"memory_type must be one of {list(config.MEMORY_TYPES)} (got {text!r})."
    if field == "power_definition" and text not in config.POWER_DEFINITIONS:
        return None, f"power_definition must be one of {list(config.POWER_DEFINITIONS)} (got {text!r})."
    if field == "supported_form_factors":
        toks = [t.strip() for t in text.split(config.LIST_SEPARATOR) if t.strip()]
        bad = [t for t in toks if t not in config.FORM_FACTORS]
        if not toks or bad:
            return None, f"supported_form_factors contains invalid value(s) {bad}; allowed: {list(config.FORM_FACTORS)}."
        return config.LIST_SEPARATOR.join(toks), None
    return text, None


def save_manual_entries(
    snapshot_id: str,
    entries: Sequence[Mapping[str, Any]],
    *,
    manual_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Validate and safely append manual entries to ``data/manual_entry/*.csv`` with ``snapshot_id`` (25.7).

    Earlier verified rows are NEVER overwritten.
    """
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")

    mdir = manual_dir if manual_dir is not None else config.MANUAL_ENTRY_DIR
    mdir.mkdir(parents=True, exist_ok=True)

    errors: list[dict[str, Any]] = []
    validated_by_slot: dict[str, list[dict[str, str]]] = {}

    for idx, entry in enumerate(entries):
        slot = str(entry.get("slot") or "").strip()
        if slot not in MANUAL_ENTRY_SLOT_FILE:
            errors.append({"index": idx, "field": "slot", "message": f"Unsupported manual-entry slot {slot!r}."})
            continue
        pname = str(entry.get("product_name") or entry.get("shop_product_name") or "").strip()
        if not pname:
            errors.append({"index": idx, "field": "product_name", "message": "product_name is required."})
            continue
        source_url = str(entry.get("source_url") or "").strip()
        date_verified = str(entry.get("date_verified") or "").strip()
        if not source_url or not URL_RE.fullmatch(source_url):
            errors.append({"index": idx, "field": "source_url", "message": "Valid http(s) source_url is required."})
        if not date_verified or not ISO_DATE_RE.fullmatch(date_verified):
            errors.append({"index": idx, "field": "date_verified", "message": "ISO date_verified (YYYY-MM-DD) is required."})

        fields_in = entry.get("fields") if isinstance(entry.get("fields"), Mapping) else entry
        _fname, base_cols = MANUAL_ENTRY_SLOT_FILE[slot]
        parsed_row: dict[str, str] = {c: "" for c in base_cols}
        parsed_row["snapshot_id"] = sid
        if "product_name" in parsed_row:
            parsed_row["product_name"] = pname
        if "shop_product_name" in parsed_row:
            parsed_row["shop_product_name"] = pname
        if "part_id" in parsed_row:
            parsed_row["part_id"] = str(entry.get("part_id") or "")
        if "product_id" in parsed_row:
            parsed_row["product_id"] = str(entry.get("part_id") or entry.get("product_id") or "")
        if "shops" in parsed_row:
            parsed_row["shops"] = str(entry.get("shops") or "")
        if "shop" in parsed_row:
            parsed_row["shop"] = str(entry.get("shop") or "")
        parsed_row["source_url"] = source_url
        parsed_row["date_verified"] = date_verified

        spec_count = 0
        skip_meta = {"part_id", "product_id", "shops", "shop", "product_name", "shop_product_name", "source_url", "date_verified"}
        for col in base_cols:
            if col in skip_meta:
                continue
            raw_val = fields_in.get(col)
            clean_val, err_msg = _validate_manual_field(col, raw_val)
            if err_msg:
                errors.append({"index": idx, "field": col, "message": err_msg})
            elif clean_val is not None:
                parsed_row[col] = str(clean_val)
                spec_count += 1

        if spec_count == 0:
            errors.append({"index": idx, "field": "fields", "message": "Provide at least one verified specification field."})
            continue

        validated_by_slot.setdefault(slot, []).append(parsed_row)

    if errors:
        raise ValidationInputError("Manual entry validation failed.", field_errors=errors)

    appended = 0
    skipped_existing = 0
    for slot, new_rows in validated_by_slot.items():
        fname, base_cols = MANUAL_ENTRY_SLOT_FILE[slot]
        fpath = mdir / fname
        existing_verified = _verified_names_in_manual_csv(fpath)

        existing_rows: list[dict[str, str]] = []
        fieldnames = list(base_cols)
        if fpath.is_file():
            with fpath.open("r", newline="", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                if reader.fieldnames:
                    fieldnames = list(reader.fieldnames)
                existing_rows = list(reader)
        if "snapshot_id" not in fieldnames:
            fieldnames.append("snapshot_id")

        to_add: list[dict[str, str]] = []
        for nr in new_rows:
            nm = _normalize_name(nr.get("product_name") or nr.get("shop_product_name") or "")
            if nm in existing_verified:
                skipped_existing += 1
                continue
            existing_verified.add(nm)
            to_add.append({c: nr.get(c, "") for c in fieldnames})

        if to_add:
            tmp = fpath.with_suffix(".csv.tmp")
            with tmp.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
                writer.writeheader()
                for er in existing_rows:
                    writer.writerow({c: er.get(c, "") for c in fieldnames})
                for ar in to_add:
                    writer.writerow(ar)
            os.replace(tmp, fpath)
            appended += len(to_add)

    return {
        "snapshot_id": sid,
        "appended": appended,
        "skipped_existing_verified": skipped_existing,
        "queue": get_manual_entry_queue(sid, manual_dir=mdir),
    }


# ---------------------------------------------------------------------------
# Atomic publish, rollback, and retention pruning (Sections 25.3 & 25.9)
# ---------------------------------------------------------------------------
def _prune_old_snapshots(active_id: str, previous_id: Optional[str]) -> list[str]:
    keep_limit = int(config.SNAPSHOT_KEEP)
    protected = {active_id}
    if previous_id:
        protected.add(previous_id)
    if not config.SNAPSHOTS_DIR.is_dir():
        return []
    dirs = [p for p in config.SNAPSHOTS_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")]
    if len(dirs) <= keep_limit:
        return []
    # Sort oldest first by directory name (YYYY-MM-DD_n)
    dirs.sort(key=lambda p: p.name)
    removed: list[str] = []
    excess = len(dirs) - keep_limit
    for d in dirs:
        if excess <= 0:
            break
        if d.name in protected:
            continue
        shutil.rmtree(d, ignore_errors=True)
        removed.append(d.name)
        excess -= 1
    return removed


def publish(snapshot_id: str, *, note: str = "") -> dict[str, Any]:
    """Atomically publish ``snapshot_id`` if and only if its Stage 12 publish gate passed (Section 25.9)."""
    sid = validate_snapshot_id(snapshot_id)
    sdir = snapshot_dir(sid)
    if not sdir.is_dir():
        raise SnapshotNotFoundError(f"Snapshot {sid!r} does not exist.")
    if active_job_lock() is not None:
        raise JobConflictError("Cannot publish while a refresh job is currently running.")

    harness = _read_json(sdir / "reports" / "harness_report.json")
    if not isinstance(harness, dict) or not harness.get("passed", False):
        raise JobConflictError(
            f"Publish gate has not passed for snapshot {sid!r}. Run Rebuild and resolve gate failures first."
        )
    if not gate_is_current(sdir):
        raise JobConflictError(
            f"The staged files of snapshot {sid!r} changed after the publish gate ran. Run Rebuild again first."
        )
    for shop in config.SHOP_IDS:
        if not (sdir / "processed" / f"catalogue_{shop}.csv").is_file():
            raise JobConflictError(f"Staged catalogue for {shop} is missing in snapshot {sid!r}.")

    cur = read_active_pointer()
    cur_active = cur.get("snapshot_id")
    previous = cur_active if (cur_active and cur_active != sid) else cur.get("previous")
    now = _utc_now()
    new_ptr = {
        "snapshot_id": sid,
        "published_at": now,
        "previous": previous,
    }
    _atomic_write_json(config.ACTIVE_SNAPSHOT_FILE, new_ptr)

    status = _read_json(sdir / "status.json", default={}) or {}
    status["state"] = "published"
    status["published"] = True
    status["published_at"] = now
    status["updated_at"] = now
    _atomic_write_json(sdir / "status.json", status)

    _append_history("publish", sid, previous, note=note)
    pruned = _prune_old_snapshots(sid, previous)
    return {
        "snapshot_id": sid,
        "previous": previous,
        "published_at": now,
        "pruned_snapshots": pruned,
    }


def rollback(*, note: str = "") -> str:
    """Atomically roll ``active.json`` back to ``previous`` and log to ``history.csv`` (Section 25.9)."""
    if active_job_lock() is not None:
        raise JobConflictError("Cannot roll back while a refresh job is currently running.")
    cur = read_active_pointer()
    cur_active = str(cur.get("snapshot_id") or "")
    prev = str(cur.get("previous") or "").strip()
    if not prev:
        raise JobConflictError("No previous snapshot recorded for rollback.")
    prev_dir = snapshot_dir(prev)
    if not (prev_dir / "processed" / "catalogue_shop_a.csv").is_file():
        raise JobConflictError(f"Previous snapshot {prev!r} processed catalogues are missing.")

    now = _utc_now()
    new_ptr = {
        "snapshot_id": prev,
        "published_at": now,
        "previous": cur_active or None,
    }
    _atomic_write_json(config.ACTIVE_SNAPSHOT_FILE, new_ptr)
    _append_history("rollback", prev, cur_active, note=note)
    return prev
