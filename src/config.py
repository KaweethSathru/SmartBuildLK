"""SmartBuildLK configuration: every tunable constant lives here (Sections 20 and 22.4).

Values marked [ASSUMPTION] in the specification are defaults that can be changed here.
Do not rename a constant or change a default without recording it in DECISIONS.md
(Section 0, rule 11).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Data source and file paths (Section 5.8: only the file location changes)
# ---------------------------------------------------------------------------
DATA_SOURCE: str = "real"            # "sample" until real files exist; "real" otherwise (22.4)

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = PROJECT_ROOT / "data"
RAW_DIR: Path = DATA_DIR / "raw"                 # never edited
INTERIM_DIR: Path = DATA_DIR / "interim"
PROCESSED_DIR: Path = DATA_DIR / "processed"
MANUAL_ENTRY_DIR: Path = DATA_DIR / "manual_entry"
EVALUATION_DIR: Path = DATA_DIR / "evaluation"
SNAPSHOTS_DIR: Path = DATA_DIR / "snapshots"
ACTIVE_SNAPSHOT_FILE: Path = SNAPSHOTS_DIR / "active.json"
SNAPSHOT_HISTORY_FILE: Path = SNAPSHOTS_DIR / "history.csv"
SAMPLE_DIR: Path = DATA_DIR / "sample"
ASSETS_DIR: Path = PROJECT_ROOT / "assets"
IMAGES_DIR: Path = ASSETS_DIR / "images"
PRODUCT_IMAGES_DIR: Path = IMAGES_DIR / "products"
PLACEHOLDER_IMAGES_DIR: Path = IMAGES_DIR / "placeholders"
PRODUCT_IMAGES_MANIFEST_FILE: Path = MANUAL_ENTRY_DIR / "product_images.csv"
ML3_FEATURES_MANUAL_ENTRY_FILE: Path = MANUAL_ENTRY_DIR / "05_ml3_features_manual_entry.csv"
MODELS_DIR: Path = PROJECT_ROOT / "models"
REPORTS_DIR: Path = PROJECT_ROOT / "reports"
DEFAULT_SNAPSHOT_ID: str = "2026-11-14_1"    # Initial real snapshot id (Section 25.3)
SNAPSHOT_KEEP: int = 10                       # Max non-active/non-previous snapshots to retain (25.3)
REFRESH_PRICE_JUMP_FLAG_PCT: int = 30         # [ASSUMPTION] 25.5 price jump warning vs previous snapshot (%)
ADMIN_MAX_UPLOAD_MB: int = 10                 # 25.11 max upload size per shop file (MB)


def active_snapshot_id() -> str:
    """Return the active snapshot ID from ``active.json``, falling back to ``DEFAULT_SNAPSHOT_ID``."""
    if ACTIVE_SNAPSHOT_FILE.is_file():
        try:
            payload = json.loads(ACTIVE_SNAPSHOT_FILE.read_text(encoding="utf-8"))
            sid = str(payload.get("snapshot_id") or "").strip()
            if sid:
                return sid
        except (OSError, ValueError):
            pass
    return DEFAULT_SNAPSHOT_ID


def active_processed_dir(snapshot_id: Optional[str] = None) -> Path:
    """Return ``data/snapshots/<id>/processed`` if present, else fall back to ``PROCESSED_DIR`` (25.3)."""
    sid = snapshot_id if snapshot_id is not None else active_snapshot_id()
    snap_proc = SNAPSHOTS_DIR / sid / "processed"
    if snap_proc.is_dir():
        return snap_proc
    return PROCESSED_DIR


def active_models_dir(snapshot_id: Optional[str] = None) -> Path:
    """Return ``data/snapshots/<id>/models`` if present, else fall back to ``MODELS_DIR`` (25.3)."""
    sid = snapshot_id if snapshot_id is not None else active_snapshot_id()
    snap_models = SNAPSHOTS_DIR / sid / "models"
    if snap_models.is_dir():
        return snap_models
    return MODELS_DIR

SHOP_IDS: tuple[str, ...] = ("shop_a", "shop_b")

# Raw shop price files (Section 23: Shop 1 = A, Shop 2 = B [ASSUMPTION])
RAW_SHOP_FILES: dict[str, Path] = {
    "shop_a": RAW_DIR / "PC_Shop_1_price.xlsx",
    "shop_b": RAW_DIR / "PC_Shop_2_price.xlsx",
}
RAW_SHOP_SHEET: str = "PC Shop Inventory"

# Catalogues per data source (22.2 columns in both cases)
CATALOGUE_FILES: dict[str, dict[str, Path]] = {
    "real": {
        "shop_a": PROCESSED_DIR / "catalogue_shop_a.csv",
        "shop_b": PROCESSED_DIR / "catalogue_shop_b.csv",
    },
    "sample": {
        "shop_a": SAMPLE_DIR / "SYNTHETIC_DATA_catalogue_shop_a.csv",
        "shop_b": SAMPLE_DIR / "SYNTHETIC_DATA_catalogue_shop_b.csv",
    },
}
MARKET_REFERENCE_SET_FILE: Path = PROCESSED_DIR / "market_reference_set.csv"
# Separate small fixture (< MIN_PARTS_FOR_KMEANS benchmark models) for the K-Means skip path (22.5)
SAMPLE_SMALL_FIXTURE_FILE: Path = SAMPLE_DIR / "SYNTHETIC_DATA_small_fixture_catalogue.csv"

SHOP_DISPLAY_NAMES_REAL: dict[str, str] = {
    "shop_a": "Gamestreet",
    "shop_b": "MSK Computers",
}
SHOP_DISPLAY_NAMES_SAMPLE: dict[str, str] = {
    "shop_a": "Sample Shop A",
    "shop_b": "Sample Shop B",
}
SHOP_DISPLAY_NAMES: dict[str, dict[str, str]] = {
    "real": SHOP_DISPLAY_NAMES_REAL,
    "sample": SHOP_DISPLAY_NAMES_SAMPLE,
}


def shop_display_name(shop_id: str, data_source: Optional[str] = None) -> str:
    """Return user-facing display name for ``shop_id`` under ``data_source`` (defaults to ``DATA_SOURCE``)."""
    src = DATA_SOURCE if data_source is None else data_source
    return SHOP_DISPLAY_NAMES.get(src, {}).get(shop_id, shop_id)

# Labelling of synthetic data (Section 5.8, 22.5)
SYNTHETIC_LABEL: str = "SYNTHETIC DATA"
SYNTHETIC_BANNER_TEXT: str = (
    "SYNTHETIC DATA — fictional shops, prices, specifications and benchmark scores "
    "for development only. Nothing shown here is real."
)
APP_TITLE: str = "SmartBuildLK"


def app_header(data_source: str = DATA_SOURCE) -> str:
    """Header text for the app; always says SYNTHETIC DATA while sample data is loaded."""
    if data_source == "sample":
        return f"{APP_TITLE} — {SYNTHETIC_LABEL}"
    return APP_TITLE


# ---------------------------------------------------------------------------
# Vocabulary (Section 23.2) and storage modes (Section 3.1)
# ---------------------------------------------------------------------------
SOCKETS: tuple[str, ...] = ("AM4", "AM5", "LGA1200", "LGA1700", "LGA1851")
FORM_FACTORS: tuple[str, ...] = ("ATX", "EATX", "Micro ATX", "Mini ITX")
MEMORY_TYPES: tuple[str, ...] = ("DDR4", "DDR5")
STORAGE_TYPES: tuple[str, ...] = ("m2_nvme", "sata_ssd", "hdd")
DRIVE_FORMS: tuple[str, ...] = ("m2", "2.5in", "3.5in")
POWER_DEFINITIONS: tuple[str, ...] = ("max_turbo", "ppt", "tdp")
GPU_VENDORS: tuple[str, ...] = ("nvidia", "amd")
METRIC_TYPES: tuple[str, ...] = ("measured", "modelled", "estimated", "proxy")

BOARD_CLASS_LABELS: dict[int, str] = {1: "Entry", 2: "Mainstream", 3: "High-End"}
CASE_CLASS_LABELS: dict[int, str] = {1: "Entry / Compact", 2: "Mainstream Mid-Tower", 3: "Enthusiast / Full-Tower"}

# Deterministic (socket, chipset) -> (board_class, official_source_url) lookup table (Section 23.3)
_AM5_URL = "https://www.amd.com/en/products/processors/chipsets/am5.html"
_AM4_URL = "https://www.amd.com/en/products/processors/chipsets/am4.html"
_LGA1851_URL = "https://www.intel.com/content/www/us/en/products/platforms/details/arrow-lake-s.html"
_LGA1700_URL = "https://www.intel.com/content/www/us/en/products/platforms/details/raptor-lake-s.html"
_LGA1200_URL = "https://www.intel.com/content/www/us/en/products/platforms/details/rocket-lake-s.html"

CHIPSET_BOARD_CLASS_TABLE: dict[tuple[str, str], tuple[int, str]] = {
    # AM5
    ("AM5", "A620"): (1, _AM5_URL),
    ("AM5", "A620A"): (1, _AM5_URL),
    ("AM5", "B650"): (2, _AM5_URL),
    ("AM5", "B650E"): (2, _AM5_URL),
    ("AM5", "B840"): (2, _AM5_URL),
    ("AM5", "B850"): (2, _AM5_URL),
    ("AM5", "X670"): (3, _AM5_URL),
    ("AM5", "X670E"): (3, _AM5_URL),
    ("AM5", "X870"): (3, _AM5_URL),
    ("AM5", "X870E"): (3, _AM5_URL),
    # AM4
    ("AM4", "A320"): (1, _AM4_URL),
    ("AM4", "A520"): (1, _AM4_URL),
    ("AM4", "B450"): (2, _AM4_URL),
    ("AM4", "B550"): (2, _AM4_URL),
    ("AM4", "X570"): (3, _AM4_URL),
    # LGA1851
    ("LGA1851", "H810"): (1, _LGA1851_URL),
    ("LGA1851", "B860"): (2, _LGA1851_URL),
    ("LGA1851", "Z890"): (3, _LGA1851_URL),
    # LGA1700
    ("LGA1700", "H610"): (1, _LGA1700_URL),
    ("LGA1700", "B660"): (2, _LGA1700_URL),
    ("LGA1700", "B760"): (2, _LGA1700_URL),
    ("LGA1700", "Z690"): (3, _LGA1700_URL),
    ("LGA1700", "Z790"): (3, _LGA1700_URL),
    # LGA1200
    ("LGA1200", "H410"): (1, _LGA1200_URL),
    ("LGA1200", "H510"): (1, _LGA1200_URL),
    ("LGA1200", "B460"): (2, _LGA1200_URL),
    ("LGA1200", "B560"): (2, _LGA1200_URL),
    ("LGA1200", "Z490"): (3, _LGA1200_URL),
    ("LGA1200", "Z590"): (3, _LGA1200_URL),
}

STORAGE_MODE_LABELS: dict[str, str] = {"ssd_only": "SSD only", "ssd_hdd": "SSD + HDD (Mixed)"}
DEFAULT_STORAGE_MODE: str = "ssd_only"
LIST_SEPARATOR: str = ";"

# ---------------------------------------------------------------------------
# Metrics (Section 8.1) and use profiles (Section 8.2)
# ---------------------------------------------------------------------------
METRICS: dict[str, dict[str, Any]] = {
    "cpu_gaming": {
        "category": "cpu",
        "measures": "gaming performance",
        "candidate_source": "FPSHQ Open Data",
        "score_name": "gaming_score",
        "label": "FPSHQ score",
        "used_by": ("gaming",),
    },
    "cpu_mt": {
        "category": "cpu",
        "measures": "multi-thread throughput (rendering, encoding, compiling-type work)",
        "candidate_source": "Blender Open Data (CPU)",
        "score_name": "Blender CPU score (samples per minute)",
        "label": "Blender score",
        "used_by": ("video_editing", "programming", "education", "general", "office"),
    },
    "gpu_gaming": {
        "category": "gpu",
        "measures": "gaming performance (modelled)",
        "candidate_source": "FPSHQ Open Data",
        "score_name": "bench_score",
        "label": "FPSHQ score",
        "used_by": ("gaming", "education", "general"),
    },
    "gpu_compute": {
        "category": "gpu",
        "measures": "GPU compute and render throughput",
        "candidate_source": "Blender Open Data (GPU)",
        "score_name": "Blender GPU score (samples per minute)",
        "label": "Blender score",
        "used_by": ("video_editing", "programming"),
    },
}

# Weights from the original design; metric/target columns, RAM and storage targets are [ASSUMPTION].
USE_PROFILES: dict[str, dict[str, Any]] = {
    "gaming": {
        "label": "Gaming",
        "weights": {"cpu": 0.30, "gpu": 0.50, "ram": 0.10, "storage": 0.10},
        "cpu_metric": "cpu_gaming", "gpu_metric": "gpu_gaming",
        "cpu_target_pct": 100, "gpu_target_pct": 100,
        "ram_target_gb": 16, "storage_target_gb": 1000,
    },
    "video_editing": {
        "label": "Video Editing and Content Creation",
        "weights": {"cpu": 0.35, "gpu": 0.30, "ram": 0.20, "storage": 0.15},
        "cpu_metric": "cpu_mt", "gpu_metric": "gpu_compute",
        "cpu_target_pct": 100, "gpu_target_pct": 100,
        "ram_target_gb": 32, "storage_target_gb": 2000,
    },
    "programming": {
        "label": "Programming (incl. data science)",
        "weights": {"cpu": 0.40, "gpu": 0.10, "ram": 0.30, "storage": 0.20},
        "cpu_metric": "cpu_mt", "gpu_metric": "gpu_compute",
        "cpu_target_pct": 80, "gpu_target_pct": 50,
        "ram_target_gb": 32, "storage_target_gb": 500,
    },
    "office": {
        "label": "Office Work",
        "weights": {"cpu": 0.40, "gpu": 0.00, "ram": 0.30, "storage": 0.30},
        "cpu_metric": "cpu_mt", "gpu_metric": None,
        "cpu_target_pct": 40, "gpu_target_pct": None,
        "ram_target_gb": 16, "storage_target_gb": 500,
    },
    "education": {
        "label": "Education and Study",
        "weights": {"cpu": 0.35, "gpu": 0.10, "ram": 0.30, "storage": 0.25},
        "cpu_metric": "cpu_mt", "gpu_metric": "gpu_gaming",
        "cpu_target_pct": 50, "gpu_target_pct": 40,
        "ram_target_gb": 16, "storage_target_gb": 500,
    },
    "general": {
        "label": "General Use",
        "weights": {"cpu": 0.35, "gpu": 0.20, "ram": 0.25, "storage": 0.20},
        "cpu_metric": "cpu_mt", "gpu_metric": "gpu_gaming",
        "cpu_target_pct": 60, "gpu_target_pct": 50,
        "ram_target_gb": 16, "storage_target_gb": 500,
    },
}

# Section 8.3 [ASSUMPTION]: GPU required if any of these uses is selected
GPU_REQUIRED_USES: tuple[str, ...] = ("gaming", "video_editing")
GAMING_RESOLUTIONS: tuple[str, ...] = ("1080p", "1440p", "4K")
GPU_PERCENTILE_FLOOR: dict[str, int] = {"1080p": 0, "1440p": 40, "4K": 60}
GAMING_HIGH_RES_RAM_TARGET_GB: int = 32       # gaming RAM target at every resolution and budget [ASSUMPTION]
# RAM credit by target: (capacity GB, credit) points joined by straight lines [ASSUMPTION].
# A 32 GB target gives 8 GB no credit and 16 GB most of it, so 8 -> 16 GB matters more than 16 -> 32 GB.
RAM_CREDIT_CURVES: dict[int, tuple[tuple[int, float], ...]] = {
    16: ((0, 0.0), (16, 1.0)),
    32: ((8, 0.0), (16, 0.65), (32, 1.0)),
}

MIN_METRIC_COVERAGE: float = 0.80          # [ASSUMPTION] 5.7, 8.1
PROXY_MIN_SPEARMAN: float = 0.85           # [ASSUMPTION] 8.1
KMEANS_MIN_FEATURE_COVERAGE: float = 0.90  # [ASSUMPTION] 7.1

# ---------------------------------------------------------------------------
# Storage (8.2, R10, 11.2, 11.3)
# ---------------------------------------------------------------------------
HDD_CREDIT: float = 0.5
MIN_PRIMARY_SSD_GB: int = 250
SSD_500GB_BUDGET_LKR: int = 350000         # Auto primary SSD preference -> 500 GB at/above this budget [ASSUMPTION]
SSD_1TB_BUDGET_LKR: int = 650000           # Auto primary SSD preference -> 1000 GB at/above this budget [ASSUMPTION]
SSD_2TB_BUDGET_LKR: int = 1200000          # Auto primary SSD preference -> 2000 GB at/above this budget [ASSUMPTION]
SSD_SHORTFALL_PENALTY: int = 300           # per capacity step below the Auto SSD preference; outranks the other tie-breaks [ASSUMPTION]
NVME_PRIMARY_BONUS_BEST_PERF: int = 15     # soft M.2 NVMe preference in best_performance [ASSUMPTION]
NVME_PRIMARY_BONUS_BEST_VALUE: int = 0     # best_value never overpays for NVMe over SATA [ASSUMPTION]

# ---------------------------------------------------------------------------
# Power (Section 10, R9)
# ---------------------------------------------------------------------------
BASE_SYSTEM_W: int = 50
HDD_EXTRA_W: int = 10
PSU_HARD_MARGIN_PCT: int = 120             # R9: PSU >= 1.2 x peak
PSU_RECOMMEND_MARGIN_PCT: int = 130
STANDARD_PSU_SIZES_W: tuple[int, ...] = (450, 550, 600, 650, 750, 850, 1000, 1200, 1600)
PSU_LOAD_GREEN_MAX_PCT: int = 60
PSU_LOAD_AMBER_MAX_PCT: int = 80

# ---------------------------------------------------------------------------
# Compatibility (Section 9)
# ---------------------------------------------------------------------------
R7_WARNING_MIN_PCT: int = 80

# ---------------------------------------------------------------------------
# Tiers (Section 7.1, 22.6)
# ---------------------------------------------------------------------------
TIER_METHOD: str = "percentile_bands"
TIER_BAND_EDGES: tuple[int, int] = (33, 67)
TIER_TIE_TOLERANCE_PCT: float = 1
MIN_PARTS_FOR_KMEANS: int = 15
KMEANS_K_RANGE_SMALL: tuple[int, int] = (2, 4)   # used when n < KMEANS_LARGE_N_THRESHOLD
KMEANS_K_RANGE_LARGE: tuple[int, int] = (2, 6)
KMEANS_LARGE_N_THRESHOLD: int = 40

# ---------------------------------------------------------------------------
# Scoring (Section 8.4)
# ---------------------------------------------------------------------------
BALANCE_PCT_GAP: int = 30

# ---------------------------------------------------------------------------
# General
# ---------------------------------------------------------------------------
RANDOM_SEED: int = 42
PRICE_FLAG_PCT: float = 8                  # [ASSUMPTION] 5.2
TWO_SHOP_TOLERANCE: float = 0.02           # Section 12

# ---------------------------------------------------------------------------
# Budget list (Section 11.7) [ASSUMPTION]
# ---------------------------------------------------------------------------
BUDGET_STEPS: tuple[tuple[int, int], ...] = ((500000, 10000), (1500000, 25000), (3000000, 100000))
BUDGET_MAX_LKR: int = 3000000
BUDGET_START_ROUNDING_LKR: int = 10000     # 22.6: start at min rounded up to LKR 10,000

# ---------------------------------------------------------------------------
# Optimiser (Section 11, 22.6)
# ---------------------------------------------------------------------------
VALUE_FLOOR_PCT: int = 60
VALUE_LAMBDA_PCT: int = 50                 # lambda = 0.50 [ASSUMPTION]
COOLING_HEADROOM_WEIGHT: int = 20          # per 1000 suitability units in best_performance [ASSUMPTION]
COOLING_HEADROOM_WEIGHT_BEST_VALUE: int = 0  # best_value does not overpay above R7/R12 [ASSUMPTION]
COOLING_HEADROOM_CAP: float = 1.3          # min(cooler_supported_W / CPU_power_W, 1.3) (11.3)
COOLER_HIGH_CPU_MIN_W: int = 220           # R12 min tower-cooler rating for High/X3D/unlocked/>=105W CPUs [ASSUMPTION]
COOLER_HIGH_CPU_POWER_W: int = 105         # R12 CPU sustained power threshold [ASSUMPTION]
COOLER_CAPACITY_CAP_W: int = 270           # cap for CPU-neutral cooler capacity bonus [ASSUMPTION]
COOLER_CAPACITY_WEIGHT_BEST_PERF: int = 30 # CPU-neutral cooler capacity bonus in best_performance [ASSUMPTION]
COOLER_CAPACITY_WEIGHT_BEST_VALUE: int = 0 # best_value does not overpay for extra capacity [ASSUMPTION]
BOARD_HIGH_BUDGET_LKR: int = 700000        # budget threshold for class-3 board target [ASSUMPTION]
BOARD_CLASS_BONUS_BEST_PERF: int = 25      # per class step up to target in best_performance [ASSUMPTION]
BOARD_CLASS_BONUS_BEST_VALUE: int = 0      # best_value does not overpay above R11 min [ASSUMPTION]
BOARD_CLASS_PENALTY: int = 30              # per class step below target (0 above R11 min in best_value) [ASSUMPTION]
CASE_CLASS_3_MIN_GPU_MM: int = 390         # Class 3 Enthusiast/Full-Tower min max_gpu_length_mm (with EATX) [ASSUMPTION]
CASE_CLASS_3_MIN_COOLER_MM: int = 175      # Class 3 wide-body min max_cooler_height_mm [ASSUMPTION]
CASE_CLASS_2_MIN_GPU_MM: int = 360         # Class 2 Mainstream Mid-Tower min max_gpu_length_mm (with ATX) [ASSUMPTION]
CASE_CLASS_2_MIN_COOLER_MM: int = 160      # Class 2 Mainstream Mid-Tower min max_cooler_height_mm [ASSUMPTION]
CASE_HIGH_GPU_POWER_W: int = 250           # GPU board power threshold triggering R13 case_class >= 2 [ASSUMPTION]
CASE_MID_BUDGET_LKR: int = 400000          # budget threshold for Class-2 mid-tower target [ASSUMPTION]
CASE_HIGH_BUDGET_LKR: int = 700000         # budget threshold for Class-3 enthusiast chassis target [ASSUMPTION]
CASE_CLASS_BONUS_BEST_PERF: int = 15       # per class step up to target in best_performance [ASSUMPTION]
CASE_CLASS_BONUS_BEST_VALUE: int = 0       # best_value does not overpay above R13 min [ASSUMPTION]
CASE_CLASS_PENALTY: int = 20               # per class step below target (0 above R13 min in best_value) [ASSUMPTION]
LOCK_PENALTY: int = 150                    # per locked slot changed [ASSUMPTION]
EDIT_PENALTY: int = 100000                 # user's edited part in auto-fix
SUITABILITY_SCALE: int = 1000              # 22.6: integer suitability units
SUITABILITY_PRECISION: int = 1000          # sub-units per suitability unit, so rounding never decides a build
SOLVE_TIME_LIMIT_S: int = 60               # wall-clock safety cap only
SOLVE_MAX_DETERMINISTIC_TIME: int = 20
TEST_SOLVE_MAX_DETERMINISTIC_TIME: int = 5  # [ASSUMPTION] property tests (22.8)

# Analytics (Section 6 & 14: Pareto value anomaly detection & sensitivity curve)
VALUE_OUTLIER_Z_THRESHOLD: float = 1.0      # [ASSUMPTION] +-1.0 sigma log-linear residual cutoff
SENSITIVITY_CURVE_DEFAULT_POINTS: int = 9   # [ASSUMPTION] budget points for live sensitivity curve

# ML-3 live integration (v3.6 Addendum Section 24.1 & 28.1)
ML3_NEWGEN_YEAR: int = 2024
ML3_MIN_NEWGEN_R2: float = 0.60             # [ASSUMPTION] 24.1.5
ML3_MAX_NEWGEN_MAPE: float = 25.0           # [ASSUMPTION] 24.1.5 (%)
ML3_INTERVAL_COVERAGE: float = 0.80         # [ASSUMPTION] 24.1.6 split-conformal coverage
ML3_COVERAGE_CALIBRATION_YEARS: int = 2      # [ASSUMPTION] years before ML3_NEWGEN_YEAR that set the interval in the out-of-sample coverage check
ML3_ESTIMATES_IN_REFERENCE_SET: bool = True # [ASSUMPTION] 24.1.8

# Model A — Fair Price Model / hedonic pricing (v3.6 Addendum Section 24.2 & 28.1)
PRICE_MODEL_MIN_ROWS: int = 20              # [ASSUMPTION] 24.2.2 min unified rows per slot
PRICE_MODEL_CV_REPEATS: int = 5             # 24.2.5 repeated GroupKFold repeats
PRICE_MODEL_MAX_MAPE: float = 15.0          # [ASSUMPTION] 24.2.6 max CV MAPE (%) gate
PRICE_MODEL_MIN_GAIN_PCT: int = 20          # [ASSUMPTION] 24.2.6 min MAE gain (%) vs median baseline
PRICE_MODEL_INTERVAL_COVERAGE: float = 0.80 # [ASSUMPTION] 24.2.7 OOF conformal interval coverage
FAIR_PRICE_ROUNDING_LKR: int = 500          # 24.2.7 round fair_price_lkr to nearest LKR 500
FAIR_PRICE_IN_OPTIMIZER: bool = False       # [ASSUMPTION] 24.2.8 off by default
FAIR_PRICE_PENALTY_BEST_VALUE: int = 10     # [ASSUMPTION] 24.2.8 per-part penalty in best_value when enabled

# Model B — Product Matching Classifier / entity resolution (v3.6 Addendum Section 24.3 & 28.1)
MATCH_CANDIDATES_K: int = 10                # [ASSUMPTION] 24.3.2 top-K blocking candidates
MATCH_TARGET_PRECISION: float = 0.98        # [ASSUMPTION] 24.3.7 target OOF precision for auto-accept
MATCH_REJECT_P: float = 0.20                # [ASSUMPTION] 24.3.7 below this -> reject (new product)
MATCH_MARGIN_P: float = 0.20                # [ASSUMPTION] 24.3.7 min p1 - p2 gap for auto-accept

# Evaluation & mandatory audits (v3.6 Addendum Sections A.4, 25.8, 26.1, 26.2, 26.6b, 28.1)
MATCH_AUDIT_SAMPLE_N: int = 60              # A.4 stratified matching accuracy audit sample size
MANUAL_ENTRY_AUDIT_FRACTION: float = 0.20   # A.4 fraction of manual-entry rows re-checked
SECOND_SNAPSHOT_MIN_DAYS: int = 21          # [ASSUMPTION] 26.6b min days between real price snapshots
REFRESH_BENCHMARK_REQUESTS: tuple[dict[str, Any], ...] = (
    {"id": "gaming_1080p_1.5x", "uses": ("gaming",), "resolution": "1080p", "budget_multiplier": 1.5, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "gaming_1080p_3.0x", "uses": ("gaming",), "resolution": "1080p", "budget_multiplier": 3.0, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "gaming_1440p_1.5x", "uses": ("gaming",), "resolution": "1440p", "budget_multiplier": 1.5, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "gaming_1440p_3.0x", "uses": ("gaming",), "resolution": "1440p", "budget_multiplier": 3.0, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "video_editing_1.5x", "uses": ("video_editing",), "resolution": None, "budget_multiplier": 1.5, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "video_editing_3.0x", "uses": ("video_editing",), "resolution": None, "budget_multiplier": 3.0, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "programming_1.5x", "uses": ("programming",), "resolution": None, "budget_multiplier": 1.5, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "programming_3.0x", "uses": ("programming",), "resolution": None, "budget_multiplier": 3.0, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "office_1.5x", "uses": ("office",), "resolution": None, "budget_multiplier": 1.5, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "office_3.0x", "uses": ("office",), "resolution": None, "budget_multiplier": 3.0, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "general_1.5x", "uses": ("general",), "resolution": None, "budget_multiplier": 1.5, "storage_mode": "ssd_only", "style": "best_performance"},
    {"id": "general_3.0x", "uses": ("general",), "resolution": None, "budget_multiplier": 3.0, "storage_mode": "ssd_only", "style": "best_performance"},
)

# ---------------------------------------------------------------------------
# Catalogue columns (Section 22.2), in a fixed order
# ---------------------------------------------------------------------------
CATALOGUE_COMMON_COLUMNS: tuple[str, ...] = (
    "part_id", "slot", "shop", "shop_product_name", "name", "brand", "model_code", "warranty",
    "price_lkr", "price_date", "match_status", "match_method", "match_confidence",
    "spec_source", "source_url", "date_verified",
)
METRIC_COLUMN_SUFFIXES: tuple[str, ...] = ("key", "score", "type", "pct", "tier")
CATALOGUE_METRIC_COLUMNS: tuple[str, ...] = tuple(
    f"{m}_{s}" for m in METRICS for s in METRIC_COLUMN_SUFFIXES
) + ("tier_method",)
CATALOGUE_SLOT_COLUMNS: dict[str, tuple[str, ...]] = {
    "cpu": ("socket", "generation", "release_year", "cores", "threads", "base_clock_ghz",
            "boost_clock_ghz", "cache_mb", "processor_power_w", "power_definition",
            "integrated_graphics", "boxed_cooler_included"),
    "cooler": ("supported_sockets", "supported_power_w", "cooler_height_mm"),
    "motherboard": ("socket", "chipset", "board_class", "memory_type", "form_factor"),
    "ram": ("ddr_generation", "capacity_gb", "module_count", "speed_mhz"),
    "ssd": ("capacity_gb", "storage_type", "drive_form"),
    "hdd": ("capacity_gb", "storage_type", "drive_form"),
    "gpu": ("gpu_model", "gpu_vendor", "release_year", "vram_gb", "board_power_w", "length_mm",
            "recommended_psu_w"),
    "psu": ("rated_wattage_w",),
    "case": ("supported_form_factors", "max_gpu_length_mm", "max_cooler_height_mm",
             "drive_bays_3_5", "drive_bays_2_5", "case_class"),
}


def _unique_in_order(items: list[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for item in items:
        seen.setdefault(item, None)
    return tuple(seen)


CATALOGUE_SPEC_COLUMNS: tuple[str, ...] = _unique_in_order(
    [c for cols in CATALOGUE_SLOT_COLUMNS.values() for c in cols]
)
METRIC_EST_SUFFIXES: tuple[str, ...] = ("est_low", "est_high", "est_model", "est_snapshot")
CATALOGUE_ML3_ESTIMATE_COLUMNS: tuple[str, ...] = tuple(
    f"{m}_{s}" for m in METRICS for s in METRIC_EST_SUFFIXES
)
CATALOGUE_V36_STEP15_COLUMNS: tuple[str, ...] = ("snapshot_id",) + CATALOGUE_ML3_ESTIMATE_COLUMNS
CATALOGUE_FAIR_PRICE_COLUMNS: tuple[str, ...] = (
    "fair_price_lkr", "fair_price_low_lkr", "fair_price_high_lkr",
    "price_gap_pct", "price_label", "price_model_id",
)
CATALOGUE_COLUMNS: tuple[str, ...] = (
    CATALOGUE_COMMON_COLUMNS
    + CATALOGUE_METRIC_COLUMNS
    + CATALOGUE_SPEC_COLUMNS
    + CATALOGUE_V36_STEP15_COLUMNS
    + CATALOGUE_FAIR_PRICE_COLUMNS
)

MARKET_REFERENCE_SET_COLUMNS: tuple[str, ...] = (
    "metric", "category", "benchmark_key", "model_name", "benchmark_score", "benchmark_type",
    "cores", "threads", "processor_power_w", "vram_gb", "board_power_w", "part_ids", "shops",
    "price_snapshot_dates", "reference_only",
)
