"""Tests for Step 13: README completeness (Section 20) and 06_evaluation.ipynb artifacts."""
from __future__ import annotations

import json

from src import config


def test_readme_covers_all_section_20_and_19_requirements() -> None:
    readme_path = config.PROJECT_ROOT / "README.md"
    assert readme_path.is_file()
    text = readme_path.read_text(encoding="utf-8")

    required_phrases = [
        "requirements.txt",
        "pytest",
        "streamlit run app/app.py",
        "data/raw/",
        "data/manual_entry/",
        "drive_bays_3_5",
        "processor_power_w",
        "python -m src.reference_set",
        "nbconvert",
        "SYNTHETIC DATA",
        "TechFuelHQ",
        "CC BY 4.0",
        "PCPartPicker",
        "Blender Open Data",
        "FPSHQ",
        "Availability is not checked.",
    ]
    for phrase in required_phrases:
        assert phrase in text, f"README.md missing required content: {phrase!r}"


def test_evaluation_notebook_executed_cleanly_and_figures_exist() -> None:
    nb_path = config.PROJECT_ROOT / "notebooks" / "06_evaluation.ipynb"
    assert nb_path.is_file()
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) >= 7
    for idx, cell in enumerate(code_cells):
        assert cell.get("execution_count") is not None, f"Code cell {idx} was not executed"
        errors = [o for o in cell.get("outputs", []) if o.get("output_type") == "error"]
        assert not errors, f"Code cell {idx} had error: {errors}"

    assert (config.REPORTS_DIR / "fig_08_eval_budget_suitability.png").is_file()
    assert (config.REPORTS_DIR / "fig_09_eval_storage_and_runtime.png").is_file()
    assert (config.REPORTS_DIR / "fig_13_weight_sensitivity.png").is_file()
    assert (config.REPORTS_DIR / "fig_14_ablation_study.png").is_file()

    # Verify Section 26.6 ML-4 reframing (no circular 'Deterministic rules.py + CP-SAT' FPR comparison row)
    nb_text = nb_path.read_text(encoding="utf-8")
    assert "Deterministic rules.py + CP-SAT (SmartBuildLK)" not in nb_text
    assert "by construction" in nb_text
