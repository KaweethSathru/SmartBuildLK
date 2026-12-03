"""Folder tree (Section 4.1) and .gitignore (Section 19) checks."""
from __future__ import annotations

import pytest

from src import config

ROOT = config.PROJECT_ROOT
DIRS = ["data/raw", "data/interim", "data/processed", "data/manual_entry", "data/sample",
        "notebooks", "src", "models", "app", "tests", "reports"]


@pytest.mark.parametrize("rel", DIRS)
def test_directory_exists(rel: str) -> None:
    assert (ROOT / rel).is_dir(), rel


@pytest.mark.parametrize("rel", ["requirements.txt", "PROGRESS.md", "DECISIONS.md", "src/config.py",
                                 "src/models.py", "app/app.py"])
def test_step1_files_exist(rel: str) -> None:
    assert (ROOT / rel).is_file(), rel


def test_gitignore_excludes_raw_data() -> None:
    lines = [ln.strip() for ln in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]
    assert "data/raw/" in lines


def test_requirements_are_pinned() -> None:
    reqs = [ln.strip() for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]
    assert reqs and all("==" in r for r in reqs)
    names = {r.split("==")[0].lower() for r in reqs}
    assert {"pandas", "numpy", "scikit-learn", "rapidfuzz", "ortools", "streamlit", "plotly",
            "reportlab", "joblib", "scipy", "statsmodels", "pytest"} <= names
