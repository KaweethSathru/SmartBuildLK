"""Name parsers, documented lookup tables, fuzzy-match review sheet, and catalogue builder
(Sections 5.5-5.7, 22.2, 23.2-23.7).

Rules:
- Never guess unknown critical values; unknown = ``None`` (empty cell in CSV), never 0 or -1.
- Every derived value records its ``spec_source``: ``shop_file``, ``parsed_name``,
  ``derived_table``, or ``derived_name_hint`` (Section 23.3).
- RapidFuzz candidates are restricted to matching category/brand and written to a review sheet
  for manual verification (Section 5.5); unverified dataset candidates are NOT auto-filled into
  critical rule fields.
- Blender ``cpu_mt`` allows documented Intel non-F -> F/KF identical-silicon sibling mapping
  (approved by user after Step 2; logged in ``DECISIONS.md`` and ``data_dictionary.md``).
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from rapidfuzz import fuzz, process

from src import config, data_loader, prices
from src.models import ShopId

# ---------------------------------------------------------------------------
# Documented lookup tables (Section 23.3: every row cites a source URL)
# ---------------------------------------------------------------------------
CHIPSET_TO_SOCKET: dict[str, tuple[str, str]] = {
    # AMD AM4
    "A520": ("AM4", "https://www.amd.com/en/products/processors/chipsets/am4.html"),
    "B550": ("AM4", "https://www.amd.com/en/products/processors/chipsets/am4.html"),
    "X570": ("AM4", "https://www.amd.com/en/products/processors/chipsets/am4.html"),
    # AMD AM5
    "A620A": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "A620": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "B650": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "B650E": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "B840": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "B850": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "X670": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "X670E": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "X870": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    "X870E": ("AM5", "https://www.amd.com/en/products/processors/chipsets/am5.html"),
    # Intel LGA1200
    "H510": ("LGA1200", "https://www.intel.com/content/www/us/en/products/platforms/details/rocket-lake-s.html"),
    "B560": ("LGA1200", "https://www.intel.com/content/www/us/en/products/platforms/details/rocket-lake-s.html"),
    "Z590": ("LGA1200", "https://www.intel.com/content/www/us/en/products/platforms/details/rocket-lake-s.html"),
    # Intel LGA1700
    "H610": ("LGA1700", "https://www.intel.com/content/www/us/en/products/platforms/details/alder-lake-s.html"),
    "B660": ("LGA1700", "https://www.intel.com/content/www/us/en/products/platforms/details/alder-lake-s.html"),
    "Z690": ("LGA1700", "https://www.intel.com/content/www/us/en/products/platforms/details/alder-lake-s.html"),
    "B760": ("LGA1700", "https://www.intel.com/content/www/us/en/products/platforms/details/raptor-lake-s.html"),
    "Z790": ("LGA1700", "https://www.intel.com/content/www/us/en/products/platforms/details/raptor-lake-s.html"),
    # Intel LGA1851
    "H810": ("LGA1851", "https://www.intel.com/content/www/us/en/products/platforms/details/arrow-lake-s.html"),
    "B860": ("LGA1851", "https://www.intel.com/content/www/us/en/products/platforms/details/arrow-lake-s.html"),
    "Z890": ("LGA1851", "https://www.intel.com/content/www/us/en/products/platforms/details/arrow-lake-s.html"),
}

# Fixed memory generation for sockets that support only one DDR standard
SOCKET_FIXED_MEMORY_TYPE: dict[str, str] = {
    "AM4": "DDR4",
    "LGA1200": "DDR4",
    "AM5": "DDR5",
    "LGA1851": "DDR5",
    # LGA1700 supports both DDR4 and DDR5 -> must be read from explicit name token or manual entry
}

# CPU family prefix -> (socket, generation, source_url)
CPU_FAMILY_TABLE: list[tuple[re.Pattern[str], str, str, str]] = [
    (re.compile(r"\bRYZEN\s+[3579]\s+(?:PRO\s+)?3\d{3}", re.I), "AM4", "Ryzen 3000", "https://www.amd.com/en/products/processors/desktops/ryzen.html"),
    (re.compile(r"\bRYZEN\s+[3579]\s+(?:PRO\s+)?5\d{3}", re.I), "AM4", "Ryzen 5000", "https://www.amd.com/en/products/processors/desktops/ryzen.html"),
    (re.compile(r"\bRYZEN\s+[3579]\s+(?:PRO\s+)?7\d{3}", re.I), "AM5", "Ryzen 7000", "https://www.amd.com/en/products/processors/desktops/ryzen.html"),
    (re.compile(r"\bRYZEN\s+[3579]\s+(?:PRO\s+)?8\d{3}", re.I), "AM5", "Ryzen 8000", "https://www.amd.com/en/products/processors/desktops/ryzen.html"),
    (re.compile(r"\bRYZEN\s+[3579]\s+(?:PRO\s+)?9\d{3}", re.I), "AM5", "Ryzen 9000", "https://www.amd.com/en/products/processors/desktops/ryzen.html"),
    (re.compile(r"\bCORE\s+I[3579]\s*[- ]?10\d{3}", re.I), "LGA1200", "Intel 10th Gen", "https://www.intel.com/content/www/us/en/ark/products/series/195734/10th-generation-intel-core-desktop-processors.html"),
    (re.compile(r"\bCORE\s+I[3579]\s*[- ]?11\d{3}", re.I), "LGA1200", "Intel 11th Gen", "https://www.intel.com/content/www/us/en/ark/products/series/202985/11th-generation-intel-core-desktop-processors.html"),
    (re.compile(r"\bCORE\s+I[3579]\s*[- ]?12\d{3}", re.I), "LGA1700", "Intel 12th Gen", "https://www.intel.com/content/www/us/en/ark/products/series/134597/12th-generation-intel-core-desktop-processors.html"),
    (re.compile(r"\bCORE\s+I[3579]\s*[- ]?13\d{3}", re.I), "LGA1700", "Intel 13th Gen", "https://www.intel.com/content/www/us/en/ark/products/series/230488/13th-generation-intel-core-desktop-processors.html"),
    (re.compile(r"\bCORE\s+I[3579]\s*[- ]?14\d{3}", re.I), "LGA1700", "Intel 14th Gen", "https://www.intel.com/content/www/us/en/ark/products/series/236773/intel-core-14th-gen-desktop-processors.html"),
    (re.compile(r"\bCORE\s+ULTRA\s+[579]\s+(?:PROCESSOR\s+)?2\d{2}", re.I), "LGA1851", "Intel Core Ultra 200S", "https://www.intel.com/content/www/us/en/ark/products/series/241070/intel-core-ultra-desktop-processors-series-2.html"),
]

# Approved Intel non-F -> F/KF identical-silicon sibling map for Blender cpu_mt (user-approved after Step 2)
INTEL_SIBLING_BLENDER_MAP: dict[str, str] = {
    "core i3 10100": "core i3 10100f",
    "core i5 10400": "core i5 10400f",
    "core i5 14400": "core i5 14400f",
    "core ultra 5 225": "core ultra 5 225f",
    "core ultra 5 245k": "core ultra 5 245kf",
}

_CATEGORY_TO_SLOT: dict[str, str] = {
    "Processor": "cpu",
    "Cooler": "cooler",
    "Motherboards": "motherboard",
    "Memory": "ram",
    "Graphics Card": "gpu",
    "Power Supply": "psu",
    "Casings": "case",
}

_SURVEILLANCE_KEYWORDS: tuple[str, ...] = ("skyhawk", "purple", "surveillance")


# ---------------------------------------------------------------------------
# Category name parsers (Section 23.3)
# ---------------------------------------------------------------------------
def parse_storage(name: str) -> dict[str, Any]:
    """Parse storage_type, drive_form, capacity_gb, slot, and surveillance flag from name."""
    u = name.upper()
    if "NVME" in u or ("M.2" in u and "SATA" not in u):
        storage_type, drive_form, slot = "m2_nvme", "m2", "ssd"
    elif "SSD" in u:
        storage_type, drive_form, slot = "sata_ssd", "2.5in", "ssd"
    else:
        storage_type, drive_form, slot = "hdd", "3.5in", "hdd"

    capacity_gb: Optional[int] = None
    m_tb = re.search(r"\b(\d+)\s*TB\b", u)
    m_gb = re.search(r"\b(\d+)\s*GB\b", u)
    if m_tb:
        capacity_gb = int(m_tb.group(1)) * 1000
    elif m_gb:
        capacity_gb = int(m_gb.group(1))

    is_surveillance = any(kw in name.lower() for kw in _SURVEILLANCE_KEYWORDS)
    return {
        "slot": slot,
        "capacity_gb": capacity_gb,
        "storage_type": storage_type,
        "drive_form": drive_form,
        "is_surveillance_hdd": is_surveillance,
    }


def parse_psu(name: str) -> dict[str, Any]:
    """Parse PSU rated wattage (W) from product name."""
    m = re.search(r"\b(\d{3,4})\s*(?:WATT|W)\b", name, re.I)
    return {"rated_wattage_w": int(m.group(1)) if m else None}


def parse_ram(name: str) -> dict[str, Any]:
    """Parse DDR generation, capacity_gb, speed_mhz, and optional module_count from name."""
    u = name.upper()
    m_ddr = re.search(r"\b(DDR[45])\b", u)
    ddr_gen = m_ddr.group(1) if m_ddr else None

    m_cap = re.search(r"\b(\d+)\s*GB\b", u)
    capacity_gb = int(m_cap.group(1)) if m_cap else None

    # Handle typos like 6000MZ and 6000MT/S
    m_spd = re.search(r"\b(\d{4})\s*(?:MHZ|MZ|MT/S)\b", u)
    speed_mhz = int(m_spd.group(1)) if m_spd else None

    module_count: Optional[int] = None
    m_kit = re.search(r"\((\d+)\s*X\s*(\d+)(?:GB)?\)", u)
    if m_kit and capacity_gb is not None:
        a, b = int(m_kit.group(1)), int(m_kit.group(2))
        if a * b == capacity_gb:
            # Smaller factor (<= 4) is module count (handles both 2X16 and 16X1 / 24X2)
            module_count = min(a, b)

    return {
        "ddr_generation": ddr_gen,
        "capacity_gb": capacity_gb,
        "module_count": module_count,
        "speed_mhz": speed_mhz,
    }


def lookup_board_class(
    socket: Optional[str],
    chipset: Optional[str],
) -> tuple[Optional[int], Optional[str]]:
    """Derive motherboard ``board_class`` (1=Entry, 2=Mainstream, 3=High-End) from (socket, chipset).

    Unknown socket/chipset returns ``(None, None)`` — never ``0`` (Section 22.2 & 23.3).
    """
    if not socket or not chipset:
        return None, None
    entry = config.CHIPSET_BOARD_CLASS_TABLE.get((socket.strip(), chipset.strip().upper()))
    if entry is None:
        return None, None
    return entry


def derive_case_class(
    supported_form_factors: Any,
    max_gpu_length_mm: Optional[float | int],
    max_cooler_height_mm: Optional[float | int],
) -> Optional[int]:
    """Derive case ``case_class`` (1=Entry/Compact, 2=Mainstream Mid-Tower, 3=Enthusiast/Full-Tower)
    strictly from verified physical dimensions (zero price or brand inputs; Section 23.3).

    Any missing critical dimension returns ``None`` (never ``0``). Drive bay counts are
    intentionally not required so SSD-only eligibility is preserved when ``drive_bays_3_5`` is unknown.
    """
    if supported_form_factors is None or max_gpu_length_mm is None or max_cooler_height_mm is None:
        return None
    if isinstance(supported_form_factors, str):
        ffs = {tok.strip() for tok in supported_form_factors.split(config.LIST_SEPARATOR) if tok.strip()}
    else:
        ffs = {str(tok).strip() for tok in supported_form_factors if str(tok).strip()}
    if not ffs:
        return None
    gpu_mm = float(max_gpu_length_mm)
    clr_mm = float(max_cooler_height_mm)
    if (
        "EATX" in ffs
        and gpu_mm >= config.CASE_CLASS_3_MIN_GPU_MM
        and clr_mm >= config.CASE_CLASS_3_MIN_COOLER_MM
    ):
        return 3
    if (
        "ATX" in ffs
        and gpu_mm >= config.CASE_CLASS_2_MIN_GPU_MM
        and clr_mm >= config.CASE_CLASS_2_MIN_COOLER_MM
    ):
        return 2
    return 1


def parse_motherboard(name: str) -> dict[str, Any]:
    """Derive motherboard chipset, socket, board_class, memory_type, and form_factor hint (Section 23.3)."""
    u = name.upper()
    chipset: Optional[str] = None
    socket: Optional[str] = None
    source_url: Optional[str] = None
    form_factor: Optional[str] = None
    ff_source: Optional[str] = None

    # Sort chipsets longest-first so X870E matches before X870 and A620A before A620
    chipset_keys = sorted(CHIPSET_TO_SOCKET, key=len, reverse=True)
    pat = re.compile(r"\b(" + "|".join(re.escape(k) for k in chipset_keys) + r")(M)?(?:\b|-)")
    m = pat.search(u)
    if m:
        chipset = m.group(1)
        socket, source_url = CHIPSET_TO_SOCKET[chipset]
        if m.group(2) == "M":
            form_factor = "Micro ATX"
            ff_source = "derived_name_hint"

    if form_factor is None and re.search(r"\bITX\b", u):
        form_factor = "Mini ITX"
        ff_source = "derived_name_hint"

    board_class, board_class_url = lookup_board_class(socket, chipset)
    if source_url is None:
        source_url = board_class_url

    # Memory type: explicit token first, then socket fixed standard (LGA1700 stays None if ambiguous)
    memory_type: Optional[str] = None
    mem_source: Optional[str] = None
    if re.search(r"\b(?:DDR5|D5)\b", u):
        memory_type, mem_source = "DDR5", "parsed_name"
    elif re.search(r"\b(?:DDR4|D4)\b", u):
        memory_type, mem_source = "DDR4", "parsed_name"
    elif socket in SOCKET_FIXED_MEMORY_TYPE:
        memory_type, mem_source = SOCKET_FIXED_MEMORY_TYPE[socket], "derived_table"

    return {
        "chipset": chipset,
        "socket": socket,
        "board_class": board_class,
        "board_class_source_url": board_class_url,
        "memory_type": memory_type,
        "form_factor": form_factor,
        "socket_source_url": source_url,
        "mem_source": mem_source,
        "ff_source": ff_source,
    }


def extract_cpu_model_name(name: str) -> str:
    """Strip shop marketing/clock/cache suffixes while keeping the exact CPU model identifier."""
    s = name.upper()
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\bUP TO.*", "", s)
    s = re.sub(r"\bPROCESSOR\b", "", s)
    s = re.sub(r"\d+M\s*(?:AMD\s*)?(?:V-)?CACHE.*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_cpu(name: str) -> dict[str, Any]:
    """Derive CPU socket, generation, AMD cores/threads, boost clock, cache, and F-suffix iGPU=False."""
    u = name.upper()
    socket: Optional[str] = None
    generation: Optional[str] = None
    source_url: Optional[str] = None
    for pat, sock, gen, url in CPU_FAMILY_TABLE:
        if pat.search(u):
            socket, generation, source_url = sock, gen, url
            break

    # Cores and threads (AMD names include them; catch '16-TREADS' typo)
    cores: Optional[int] = None
    threads: Optional[int] = None
    m_c = re.search(r"(?:CORES\s+(\d+)|(\d+)\s*-?\s*CORES)", u)
    if m_c:
        cores = int(m_c.group(1) or m_c.group(2))
    m_t = re.search(r"(?:THREADS\s+(\d+)|(\d+)\s*-?\s*TH?READS)", u)
    if m_t:
        threads = int(m_t.group(1) or m_t.group(2))

    # Boost clock (GHz) and cache (MB)
    boost_clock_ghz: Optional[float] = None
    m_clk = re.search(r"UP\s+TO\s+(\d+(?:\.\d+)?)\s*(?:GHZ)?", u)
    if m_clk:
        boost_clock_ghz = float(m_clk.group(1))

    cache_mb: Optional[int] = None
    m_cache = re.search(r"\b(\d+)\s*M\s*(?:AMD\s*)?(?:V-)?CACHE", u)
    if m_cache:
        cache_mb = int(m_cache.group(1))

    # Integrated graphics: F/KF suffix = False; never infer True from missing suffix (Section 23.3)
    model = extract_cpu_model_name(name)
    integrated_graphics: Optional[bool] = False if re.search(r"\d+K?F\b", model) else None

    return {
        "model": model,
        "socket": socket,
        "generation": generation,
        "cores": cores,
        "threads": threads,
        "boost_clock_ghz": boost_clock_ghz,
        "cache_mb": cache_mb,
        "integrated_graphics": integrated_graphics,
        "socket_source_url": source_url,
    }


def parse_gpu(name: str) -> dict[str, Any]:
    """Parse GPU chip model (benchmark_key), vendor, and VRAM GB from product name."""
    u = name.upper()
    m = re.search(r"\b(RTX|GTX)\s*(\d{4})\s*(TI|SUPER)?\b", u)
    gpu_model: Optional[str] = None
    gpu_vendor: Optional[str] = None
    if m:
        prefix = m.group(1)
        num = m.group(2)
        suffix = m.group(3)
        suffix_fmt = {"TI": " Ti", "SUPER": " Super", None: ""}[suffix]
        gpu_model = f"GeForce {prefix} {num}{suffix_fmt}"
        gpu_vendor = "nvidia"

    m_vram = re.search(r"\b(\d+)\s*GB?\b", u)
    vram_gb = int(m_vram.group(1)) if m_vram else None

    return {
        "gpu_model": gpu_model,
        "gpu_vendor": gpu_vendor,
        "vram_gb": vram_gb,
    }


# ---------------------------------------------------------------------------
# Benchmark matching (FPSHQ + Blender Open Data)
# ---------------------------------------------------------------------------
def _norm_cpu_key(text: str) -> str:
    s = re.sub(r"\(tm\)|\(r\)", " ", text.lower())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(amd|intel|processor|cpu|with|radeon|graphics|12th|13th|14th|gen)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _load_benchmark_tables() -> dict[str, Any]:
    fpshq_cpu = data_loader.load_raw_csv("fpshq-cpu-rating-2026.10.10.csv")
    fpshq_gpu = data_loader.load_raw_csv("fpshq-gpu-rating-2026.10.13.csv")
    blender_cpu = data_loader.load_raw_csv("Blender - Open Data_cpu.csv")
    blender_gpu = data_loader.load_raw_csv("Blender - Open Data_gpu.csv")
    return {
        "fpshq_cpu": [(_norm_cpu_key(r["cpu"]), str(r["cpu"]), float(r["gaming_score"])) for _, r in fpshq_cpu.iterrows()],
        "blender_cpu": [(_norm_cpu_key(r["Device Name"]), str(r["Device Name"]), float(r["Median Score"])) for _, r in blender_cpu.iterrows()],
        "fpshq_gpu": [(str(r["gpu"]), float(r["bench_score"])) for _, r in fpshq_gpu.iterrows()],
        "blender_gpu": [(str(r["Device Name"]), float(r["Median Score"])) for _, r in blender_gpu.iterrows()],
    }


def _find_cpu_bench(key: str, entries: list[tuple[str, str, float]]) -> Optional[tuple[str, float]]:
    for norm_k, orig, score in entries:
        if norm_k == key:
            return orig, score
    pat = re.compile(r"^" + re.escape(key) + r"(?:\s+\d+\s+core\b|\s+\d+\s+\d+ghz\b|\s*$)")
    for norm_k, orig, score in entries:
        if pat.search(norm_k):
            return orig, score
    return None


def _find_gpu_bench(chip: str, entries: list[tuple[str, float]]) -> Optional[tuple[str, float]]:
    chip_u = chip.upper().replace("GEFORCE ", "")
    for orig, score in entries:
        u = orig.upper()
        if any(w in u for w in ("LAPTOP", "MOBILE", "MAX-Q")):
            continue
        if not re.search(r"\b" + re.escape(chip_u) + r"\b", u):
            continue
        if ("TI" in u) != ("TI" in chip_u):
            continue
        if ("SUPER" in u) != ("SUPER" in chip_u):
            continue
        return orig, score
    return None


def match_cpu_benchmarks(cpu_model: str, bench: dict[str, Any]) -> dict[str, Any]:
    """Match a shop CPU model to FPSHQ ``cpu_gaming`` and Blender ``cpu_mt``."""
    key = _norm_cpu_key(cpu_model)
    out: dict[str, Any] = {}

    f_hit = _find_cpu_bench(key, bench["fpshq_cpu"])
    if f_hit is not None:
        out["cpu_gaming_key"] = f_hit[0]
        out["cpu_gaming_score"] = f_hit[1]
        out["cpu_gaming_type"] = "measured"

    b_hit = _find_cpu_bench(key, bench["blender_cpu"])
    if b_hit is not None:
        out["cpu_mt_key"] = b_hit[0]
        out["cpu_mt_score"] = b_hit[1]
        out["cpu_mt_type"] = "measured"
        out["cpu_mt_match_note"] = "exact"
    elif key in INTEL_SIBLING_BLENDER_MAP:
        sib_hit = _find_cpu_bench(INTEL_SIBLING_BLENDER_MAP[key], bench["blender_cpu"])
        if sib_hit is not None:
            out["cpu_mt_key"] = sib_hit[0]
            out["cpu_mt_score"] = sib_hit[1]
            out["cpu_mt_type"] = "measured"
            out["cpu_mt_match_note"] = "intel_fkf_sibling"

    return out


def match_gpu_benchmarks(gpu_model: Optional[str], bench: dict[str, Any]) -> dict[str, Any]:
    """Match a shop GPU chip to FPSHQ ``gpu_gaming`` (modelled) and Blender ``gpu_compute``."""
    if not gpu_model:
        return {}
    out: dict[str, Any] = {}
    f_hit = _find_gpu_bench(gpu_model, bench["fpshq_gpu"])
    if f_hit is not None:
        out["gpu_gaming_key"] = gpu_model
        out["gpu_gaming_score"] = f_hit[1]
        out["gpu_gaming_type"] = "modelled"

    b_hit = _find_gpu_bench(gpu_model, bench["blender_gpu"])
    if b_hit is not None:
        out["gpu_compute_key"] = gpu_model
        out["gpu_compute_score"] = b_hit[1]
        out["gpu_compute_type"] = "measured"
    return out


# ---------------------------------------------------------------------------
# RapidFuzz candidate review sheet (Section 5.5)
# ---------------------------------------------------------------------------
def build_match_review_sheet(
    df_a: Optional[pd.DataFrame] = None,
    df_b: Optional[pd.DataFrame] = None,
    out_path: Optional[Path] = None,
) -> pd.DataFrame:
    """Generate a RapidFuzz candidate review sheet for unique shop items across datasets."""
    if df_a is None:
        df_a = data_loader.load_raw_shop_excel("shop_a")
    if df_b is None:
        df_b = data_loader.load_raw_shop_excel("shop_b")

    docyx_map = {
        "Processor": ("cpu.csv", "name"),
        "Cooler": ("cpu-cooler.csv", "name"),
        "Motherboards": ("motherboard.csv", "name"),
        "Memory": ("memory.csv", "name"),
        "Storage": ("internal-hard-drive.csv", "name"),
        "Graphics Card": ("video-card.csv", "name"),
        "Power Supply": ("power-supply.csv", "name"),
        "Casings": ("case.csv", "name"),
    }
    docyx_choices: dict[str, list[str]] = {}
    for cat, (fname, col) in docyx_map.items():
        df_d = data_loader.load_raw_csv(fname)
        docyx_choices[cat] = sorted(df_d[col].dropna().astype(str).unique())

    # Collect unique shop items
    seen: dict[str, dict[str, Any]] = {}
    for shop, df in (("shop_a", df_a), ("shop_b", df_b)):
        for _, r in df.iterrows():
            name = str(r["Product name"]).strip()
            key = prices.normalize_product_name(name)
            if key not in seen:
                seen[key] = {
                    "category": str(r["Category"]).strip(),
                    "brand": str(r["Brand"]).strip(),
                    "shop_product_name": name,
                    "shops": [shop],
                }
            elif shop not in seen[key]["shops"]:
                seen[key]["shops"].append(shop)

    rows: list[dict[str, Any]] = []
    for item in seen.values():
        cat = item["category"]
        brand = item["brand"]
        name = item["shop_product_name"]
        pool = docyx_choices[cat]
        # Restrict candidates to same brand when brand matches at least one dataset record
        brand_l = brand.lower()
        brand_pool = [c for c in pool if brand_l in c.lower()]
        search_pool = brand_pool if brand_pool else pool

        query = extract_cpu_model_name(name) if cat == "Processor" else name
        best = process.extractOne(query, search_pool, scorer=fuzz.token_sort_ratio)
        suggested = best[0] if best else ""
        score = round(float(best[1]), 1) if best else 0.0

        rows.append({
            "category": cat,
            "shops": ";".join(item["shops"]),
            "brand": brand,
            "shop_product_name": name,
            "dataset_file": docyx_map[cat][0],
            "brand_filtered": bool(brand_pool),
            "suggested_match": suggested,
            "rapidfuzz_score": score,
            "accept_reject": "",
            "reviewer_notes": "",
        })

    review_df = pd.DataFrame(rows).sort_values(["category", "shop_product_name"], ignore_index=True)
    target = out_path if out_path is not None else config.INTERIM_DIR / "match_review_sheet.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    review_df.to_csv(target, index=False, encoding="utf-8", lineterminator="\n")
    return review_df


# ---------------------------------------------------------------------------
# Manual-entry verified specification merger (Section 23.7)
# ---------------------------------------------------------------------------
_MANUAL_ENTRY_FILES: dict[str, tuple[str, tuple[str, ...]]] = {
    "cpu": (
        "01_cpus_manual_entry.csv",
        ("cores", "threads", "processor_power_w", "power_definition", "boxed_cooler_included", "integrated_graphics"),
    ),
    "motherboard": (
        "02_motherboards_manual_entry.csv",
        ("form_factor", "memory_type"),
    ),
    "gpu": (
        "03_gpus_manual_entry.csv",
        ("vram_gb", "length_mm", "board_power_w", "recommended_psu_w"),
    ),
    "case": (
        "04_cases_manual_entry.csv",
        ("drive_bays_3_5", "drive_bays_2_5"),
    ),
}

_POWER_DEF_MAP: dict[str, str] = {
    "tdp": "tdp",
    "ppt": "ppt",
    "max_turbo": "max_turbo",
    "maximum turbo power": "max_turbo",
    "max turbo power": "max_turbo",
}

_MANUAL_INT_COLS: frozenset[str] = frozenset({
    "cores", "threads", "processor_power_w", "vram_gb",
    "board_power_w", "recommended_psu_w", "drive_bays_3_5", "drive_bays_2_5",
})
_MANUAL_FLOAT_COLS: frozenset[str] = frozenset({"length_mm"})
_MANUAL_BOOL_COLS: frozenset[str] = frozenset({"boxed_cooler_included", "integrated_graphics"})


def _parse_manual_value(col: str, raw: str) -> Any:
    text = raw.strip()
    if text == "":
        return None
    if col == "power_definition":
        low = text.lower()
        return _POWER_DEF_MAP.get(low, low)
    if col in _MANUAL_BOOL_COLS:
        low = text.lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no"):
            return False
        raise ValueError(f"Invalid boolean in manual entry column {col!r}: {raw!r}")
    if col in _MANUAL_INT_COLS:
        return _clean_num(text, as_int=True)
    if col in _MANUAL_FLOAT_COLS:
        return _clean_num(text, as_int=False)
    return text


def load_manual_entry_overrides(
    manual_dir: Optional[Path] = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Load verified manufacturer-page overrides from ``data/manual_entry/*.csv``.

    Returns a mapping ``(slot, normalized_product_name) -> verified field dict`` containing
    only rows with at least one verified specification and a non-empty ``source_url`` /
    ``date_verified`` (never guesses or zero-fills blank cells).
    """
    target_dir = manual_dir if manual_dir is not None else config.MANUAL_ENTRY_DIR
    overrides: dict[tuple[str, str], dict[str, Any]] = {}
    if not target_dir.is_dir():
        return overrides

    for slot, (fname, spec_cols) in _MANUAL_ENTRY_FILES.items():
        fpath = target_dir / fname
        if not fpath.is_file():
            continue
        with fpath.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for r in reader:
                prod_name = (r.get("product_name") or "").strip()
                if not prod_name:
                    continue
                source_url = (r.get("source_url") or "").strip()
                date_verified = (r.get("date_verified") or "").strip()
                if not source_url and not date_verified:
                    continue
                fields: dict[str, Any] = {}
                for col in spec_cols:
                    val = _parse_manual_value(col, r.get(col) or "")
                    if val is not None:
                        fields[col] = val
                if not fields:
                    continue
                if source_url:
                    fields["source_url"] = source_url
                if date_verified:
                    fields["date_verified"] = date_verified
                overrides[(slot, prices.normalize_product_name(prod_name))] = fields
    return overrides


def _has_populated_manual_entries(path: Path) -> bool:
    """Return True if an existing manual-entry CSV already contains verified rows."""
    if not path.is_file():
        return False
    with path.open("r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if (row.get("source_url") or "").strip() or (row.get("date_verified") or "").strip():
                return True
    return False


# ---------------------------------------------------------------------------
# Catalogue builder (exact Section 22.2 columns)
# ---------------------------------------------------------------------------
def _csv_cell(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _clean_num(val: Any, as_int: bool = False) -> Any:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    f = float(val)
    if as_int or f.is_integer():
        return int(f)
    return round(f, 2)


def build_shop_catalogue(
    shop: ShopId,
    raw_df: Optional[pd.DataFrame] = None,
    bench: Optional[dict[str, Any]] = None,
    out_path: Optional[Path] = None,
    manual_overrides: Optional[dict[tuple[str, str], dict[str, Any]]] = None,
    snapshot_id: Optional[str] = None,
) -> pd.DataFrame:
    """Build one shop's catalogue with exact Section 22.2 columns and save to CSV."""
    if raw_df is None:
        raw_df = data_loader.load_raw_shop_excel(shop)
    if bench is None:
        bench = _load_benchmark_tables()
    if manual_overrides is None:
        manual_overrides = load_manual_entry_overrides()

    counters: dict[str, int] = {}
    records: list[dict[str, str]] = []

    for _, r in raw_df.iterrows():
        cat = str(r["Category"]).strip()
        name = str(r["Product name"]).strip()
        brand = str(r["Brand"]).strip()
        model_code = "" if pd.isna(r["Model code"]) else str(r["Model code"]).strip()
        warranty = "" if pd.isna(r["Warranty"]) else str(r["Warranty"]).strip()
        price_lkr = prices.parse_price_lkr(r["Price"])
        price_date = prices.normalize_price_date(r["Price date"])

        row: dict[str, Any] = {col: None for col in config.CATALOGUE_COLUMNS}
        row["snapshot_id"] = snapshot_id if snapshot_id is not None else config.DEFAULT_SNAPSHOT_ID

        if cat == "Storage":
            st = parse_storage(name)
            slot = st["slot"]
            row["capacity_gb"] = st["capacity_gb"]
            row["storage_type"] = st["storage_type"]
            row["drive_form"] = st["drive_form"]
            row["spec_source"] = "parsed_name"
            row["match_status"] = "parsed"
            row["match_method"] = "parsed_name"
            row["match_confidence"] = 100
        else:
            slot = _CATEGORY_TO_SLOT[cat]

        if slot == "cooler":
            row["supported_sockets"] = str(r["supported_sockets"]).strip() if pd.notna(r["supported_sockets"]) else None
            row["supported_power_w"] = _clean_num(r["supported_power_W"], as_int=True)
            row["cooler_height_mm"] = _clean_num(r["cooler_height_mm"], as_int=False)
            row["spec_source"] = "shop_file"
            row["match_status"] = "verified"
            row["match_method"] = "shop_file"
            row["match_confidence"] = 100
        elif slot == "case":
            row["supported_form_factors"] = str(r["supported_motherboard_form_factors"]).strip() if pd.notna(r["supported_motherboard_form_factors"]) else None
            row["max_gpu_length_mm"] = _clean_num(r["max_GPU_length_mm"], as_int=True)
            row["max_cooler_height_mm"] = _clean_num(r["max_cooler_height_mm"], as_int=True)
            row["case_class"] = derive_case_class(
                row["supported_form_factors"],
                row["max_gpu_length_mm"],
                row["max_cooler_height_mm"],
            )
            # drive_bays_3_5 and drive_bays_2_5 stay None (manual entry Priority 4)
            row["spec_source"] = "shop_file"
            row["match_status"] = "partial"
            row["match_method"] = "shop_file"
            row["match_confidence"] = 100
        elif slot == "psu":
            p = parse_psu(name)
            row["rated_wattage_w"] = p["rated_wattage_w"]
            row["spec_source"] = "parsed_name"
            row["match_status"] = "parsed"
            row["match_method"] = "parsed_name"
            row["match_confidence"] = 100
        elif slot == "ram":
            rm = parse_ram(name)
            row["ddr_generation"] = rm["ddr_generation"]
            row["capacity_gb"] = rm["capacity_gb"]
            row["module_count"] = rm["module_count"]
            row["speed_mhz"] = rm["speed_mhz"]
            row["spec_source"] = "parsed_name"
            row["match_status"] = "parsed"
            row["match_method"] = "parsed_name"
            row["match_confidence"] = 100
        elif slot == "motherboard":
            mb = parse_motherboard(name)
            row["socket"] = mb["socket"]
            row["chipset"] = mb["chipset"]
            row["board_class"] = mb["board_class"]
            row["memory_type"] = mb["memory_type"]
            row["form_factor"] = mb["form_factor"]
            row["source_url"] = mb["socket_source_url"] or mb["board_class_source_url"]
            row["spec_source"] = "derived_name_hint" if mb["form_factor"] else "derived_table"
            row["match_status"] = (
                "partial"
                if (mb["form_factor"] is None or mb["memory_type"] is None or mb["board_class"] is None)
                else "derived"
            )
            row["match_method"] = "derived_table"
            row["match_confidence"] = 100
        elif slot == "cpu":
            cp = parse_cpu(name)
            row["socket"] = cp["socket"]
            row["generation"] = cp["generation"]
            row["cores"] = cp["cores"]
            row["threads"] = cp["threads"]
            row["boost_clock_ghz"] = cp["boost_clock_ghz"]
            row["cache_mb"] = cp["cache_mb"]
            row["integrated_graphics"] = cp["integrated_graphics"]
            row["source_url"] = cp["socket_source_url"]
            # processor_power_w, power_definition, boxed_cooler_included stay None (manual Priority 1)
            row["spec_source"] = "derived_table"
            row["match_status"] = "partial"
            row["match_method"] = "derived_table"
            row["match_confidence"] = 100
            bm = match_cpu_benchmarks(cp["model"], bench)
            for k in ("cpu_gaming_key", "cpu_gaming_score", "cpu_gaming_type",
                      "cpu_mt_key", "cpu_mt_score", "cpu_mt_type"):
                if k in bm:
                    row[k] = bm[k]
        elif slot == "gpu":
            gp = parse_gpu(name)
            row["gpu_model"] = gp["gpu_model"]
            row["gpu_vendor"] = gp["gpu_vendor"]
            row["vram_gb"] = gp["vram_gb"]
            # board_power_w, length_mm, recommended_psu_w stay None (manual Priority 3)
            row["spec_source"] = "parsed_name"
            row["match_status"] = "partial"
            row["match_method"] = "parsed_name"
            row["match_confidence"] = 100
            bm = match_gpu_benchmarks(gp["gpu_model"], bench)
            for k in ("gpu_gaming_key", "gpu_gaming_score", "gpu_gaming_type",
                      "gpu_compute_key", "gpu_compute_score", "gpu_compute_type"):
                if k in bm:
                    row[k] = bm[k]

        counters[slot] = counters.get(slot, 0) + 1
        row.update({
            "part_id": f"{shop}:{slot}:{counters[slot]:04d}",
            "slot": slot,
            "shop": shop,
            "shop_product_name": name,
            "name": name,
            "brand": brand,
            "model_code": model_code or None,
            "warranty": warranty or None,
            "price_lkr": price_lkr,
            "price_date": price_date,
            "date_verified": price_date,
        })

        # Merge verified manufacturer-page fields from data/manual_entry/*.csv
        override = manual_overrides.get((slot, prices.normalize_product_name(name)))
        if override:
            for k, v in override.items():
                if v is not None:
                    row[k] = v
            row["spec_source"] = "manufacturer_manual"
            row["match_status"] = "verified"
            row["match_confidence"] = 100

        records.append({c: _csv_cell(row[c]) for c in config.CATALOGUE_COLUMNS})

    target = out_path if out_path is not None else config.CATALOGUE_FILES["real"][shop]
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    return pd.DataFrame(records, columns=list(config.CATALOGUE_COLUMNS))


# ---------------------------------------------------------------------------
# Manual-entry templates (Section 23.7)
# ---------------------------------------------------------------------------
def generate_manual_entry_templates(
    cat_a: pd.DataFrame,
    cat_b: pd.DataFrame,
    out_dir: Optional[Path] = None,
    overwrite: bool = False,
) -> dict[str, Path]:
    """Generate the 4 priority manual-entry CSV templates in ``data/manual_entry/``.

    Preserves any existing template file that already holds verified manufacturer entries
    unless ``overwrite=True`` is explicitly requested.
    """
    target_dir = out_dir if out_dir is not None else config.MANUAL_ENTRY_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    combined = pd.concat([cat_a, cat_b], ignore_index=True)
    combined["_norm"] = combined["shop_product_name"].map(prices.normalize_product_name)

    def _dedup(slot_name: str) -> pd.DataFrame:
        sub = combined[combined["slot"] == slot_name].copy()
        grouped = []
        for norm, grp in sub.groupby("_norm", sort=False):
            first = grp.iloc[0]
            grouped.append({
                "part_id": ";".join(grp["part_id"].tolist()),
                "shops": ";".join(sorted(set(grp["shop"].tolist()))),
                "product_name": first["shop_product_name"],
                "_row": first,
            })
        return pd.DataFrame(grouped).sort_values("product_name", ignore_index=True)

    written: dict[str, Path] = {}

    # Priority 1: CPUs (all 42 unique)
    path1 = target_dir / "01_cpus_manual_entry.csv"
    if overwrite or not _has_populated_manual_entries(path1):
        cpus = _dedup("cpu")
        p1 = pd.DataFrame([{
            "part_id": r["part_id"],
            "shops": r["shops"],
            "product_name": r["product_name"],
            "socket": r["_row"]["socket"],
            "cores": r["_row"]["cores"],
            "threads": r["_row"]["threads"],
            "processor_power_w": "",
            "power_definition": "",
            "boxed_cooler_included": "",
            "integrated_graphics": r["_row"]["integrated_graphics"],
            "source_url": "",
            "date_verified": "",
        } for _, r in cpus.iterrows()])
        p1.to_csv(path1, index=False, encoding="utf-8", lineterminator="\n")
    written["cpus"] = path1

    # Priority 2: Motherboards missing form_factor (23) or memory_type (3)
    path2 = target_dir / "02_motherboards_manual_entry.csv"
    if overwrite or not _has_populated_manual_entries(path2):
        mbs = _dedup("motherboard")
        p2_rows = []
        for _, r in mbs.iterrows():
            ff = r["_row"]["form_factor"]
            mt = r["_row"]["memory_type"]
            if ff == "" or mt == "":
                p2_rows.append({
                    "part_id": r["part_id"],
                    "shops": r["shops"],
                    "product_name": r["product_name"],
                    "socket": r["_row"]["socket"],
                    "chipset": r["_row"]["chipset"],
                    "form_factor": ff,
                    "memory_type": mt,
                    "source_url": "",
                    "date_verified": "",
                })
        p2 = pd.DataFrame(p2_rows)
        p2.to_csv(path2, index=False, encoding="utf-8", lineterminator="\n")
    written["motherboards"] = path2

    # Priority 3: GPUs (all 33 unique products, 16 chips)
    path3 = target_dir / "03_gpus_manual_entry.csv"
    if overwrite or not _has_populated_manual_entries(path3):
        gpus = _dedup("gpu")
        p3 = pd.DataFrame([{
            "part_id": r["part_id"],
            "shops": r["shops"],
            "product_name": r["product_name"],
            "gpu_model": r["_row"]["gpu_model"],
            "vram_gb": r["_row"]["vram_gb"],
            "length_mm": "",
            "board_power_w": "",
            "recommended_psu_w": "",
            "source_url": "",
            "date_verified": "",
        } for _, r in gpus.iterrows()])
        p3.to_csv(path3, index=False, encoding="utf-8", lineterminator="\n")
    written["gpus"] = path3

    # Priority 4: Cases (all 37 unique)
    path4 = target_dir / "04_cases_manual_entry.csv"
    if overwrite or not _has_populated_manual_entries(path4):
        cases = _dedup("case")
        p4 = pd.DataFrame([{
            "part_id": r["part_id"],
            "shops": r["shops"],
            "product_name": r["product_name"],
            "supported_form_factors": r["_row"]["supported_form_factors"],
            "max_gpu_length_mm": r["_row"]["max_gpu_length_mm"],
            "max_cooler_height_mm": r["_row"]["max_cooler_height_mm"],
            "drive_bays_3_5": "",
            "drive_bays_2_5": "",
            "source_url": "",
            "date_verified": "",
        } for _, r in cases.iterrows()])
        p4.to_csv(path4, index=False, encoding="utf-8", lineterminator="\n")
    written["cases"] = path4

    return written


def blocking_query_text(name: str, slot: str, task: str = "B1") -> str:
    """Clean query string for RapidFuzz blocking (reuses Step 3 model cleaners for B2)."""
    if task == "B2":
        if slot == "cpu":
            return prices.normalize_product_name(extract_cpu_model_name(name))
        if slot == "gpu":
            gp = parse_gpu(name)
            if gp.get("gpu_model"):
                return prices.normalize_product_name(gp["gpu_model"])
    return prices.normalize_product_name(name)


def rank_blocking_candidates(
    query_name: str,
    query_brand: str,
    slot: str,
    records: list[dict[str, Any]],
    *,
    task: str = "B1",
    k: int = config.MATCH_CANDIDATES_K,
) -> list[dict[str, Any]]:
    """Deterministic RapidFuzz top-K candidate blocking (Section 24.3.2).

    Filters to the same ``slot`` and (except B2 GPUs) the same ``brand`` when available,
    then keeps the top ``k`` candidates by ``token_set_ratio`` on normalised names.
    """
    slot_pool = [r for r in records if str(r.get("slot", "")).strip().lower() == slot.lower()]
    if not slot_pool:
        return []

    q_brand = (query_brand or "").strip().lower()
    skip_brand = (task == "B2" and slot.lower() == "gpu")
    if not skip_brand and q_brand:
        brand_pool = [
            r for r in slot_pool
            if (r.get("brand") or "").strip().lower() == q_brand
        ]
        cand_pool = brand_pool if brand_pool else slot_pool
    else:
        cand_pool = slot_pool

    q_text = blocking_query_text(query_name, slot, task=task)
    scored: list[tuple[float, float, str, str, int]] = []
    for idx, rec in enumerate(cand_pool):
        c_norm = prices.normalize_product_name(str(rec.get("name", "")))
        ts = float(fuzz.token_set_ratio(q_text, c_norm))
        srt = float(fuzz.token_sort_ratio(q_text, c_norm))
        cid = str(rec.get("id", rec.get("part_id", idx)))
        scored.append((ts, srt, c_norm, cid, idx))

    scored.sort(key=lambda item: (-item[0], -item[1], item[2], item[3]))
    return [cand_pool[item[4]] for item in scored[: max(1, int(k))]]


def carry_over_verified_specs(
    new_row: dict[str, Any],
    matched_row: dict[str, Any],
    probability: float,
) -> dict[str, Any]:
    """Copy ONLY verified spec columns from ``matched_row`` into ``new_row`` (Section 24.3.8).

    Price, price date, shop, and product name always come from ``new_row``.
    ``spec_source`` is preserved unchanged from ``matched_row``; critical spec values are
    never invented if absent in ``matched_row``.
    """
    out = dict(new_row)
    slot = str(out.get("slot") or matched_row.get("slot") or "").strip()
    spec_cols = config.CATALOGUE_SLOT_COLUMNS.get(slot, ())

    for col in spec_cols:
        val = matched_row.get(col)
        if val is not None and not (isinstance(val, float) and pd.isna(val)) and str(val).strip() != "":
            out[col] = val

    # Preserve provenance from the matched verified record
    for prov_col in ("spec_source", "source_url", "date_verified"):
        val = matched_row.get(prov_col)
        if val is not None and not (isinstance(val, float) and pd.isna(val)) and str(val).strip() != "":
            out[prov_col] = val

    matched_status = str(matched_row.get("match_status") or "").strip()
    out["match_status"] = matched_status if matched_status else "verified"
    out["match_method"] = "ml_classifier"
    out["match_confidence"] = int(round(100.0 * float(probability)))
    return out


def match_with_model(
    queries_df: pd.DataFrame,
    known_df: pd.DataFrame,
    model_path: str | Path,
    *,
    task: str = "B1",
    k: int = config.MATCH_CANDIDATES_K,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run Model B candidate blocking, prediction, and B1 verified-spec carry-over (Section 24.3.9).

    Uses a lazy local import of ``src.match_model`` so importing ``src.matching`` does not
    eagerly import scikit-learn.
    """
    from src import match_model  # lazy local import keeps matching.py lightweight

    pairs = match_model.generate_candidate_pairs(queries_df, known_df, task=task, k=k)  # type: ignore[arg-type]
    decisions = match_model.predict_decisions(pairs, str(model_path))

    if task != "B1" or decisions.empty:
        return decisions, pd.DataFrame(columns=list(queries_df.columns))

    q_id_col = "query_id" if "query_id" in queries_df.columns else "part_id"
    k_id_col = "candidate_id" if "candidate_id" in known_df.columns else "part_id"
    q_lookup = {str(r[q_id_col]): dict(r) for _, r in queries_df.iterrows()}
    k_lookup = {str(r[k_id_col]): dict(r) for _, r in known_df.iterrows()}

    # Pick top decision row per query for auto_accept carry-over
    carried_rows: list[dict[str, Any]] = []
    for qid, grp in decisions.groupby("query_id", sort=True):
        top = grp.sort_values(["p", "candidate_id"], ascending=[False, True]).iloc[0]
        if str(top["decision"]) != "auto_accept":
            continue
        q_row = q_lookup.get(str(qid))
        k_row = k_lookup.get(str(top["candidate_id"]))
        if q_row is None or k_row is None:
            continue
        carried_rows.append(carry_over_verified_specs(q_row, k_row, float(top["p"])))

    carried_df = pd.DataFrame(carried_rows) if carried_rows else pd.DataFrame(columns=list(queries_df.columns))
    return decisions, carried_df


def build_all() -> dict[str, Any]:
    """Run the full Step 3 cleaning, matching, catalogue, and template pipeline."""
    raw_csvs = prices.export_raw_price_csvs()
    df_a = data_loader.load_raw_shop_excel("shop_a")
    df_b = data_loader.load_raw_shop_excel("shop_b")
    price_cmp = prices.compare_shop_prices(df_a, df_b)
    price_cmp_path = config.INTERIM_DIR / "shop_price_comparison.csv"
    price_cmp.to_csv(price_cmp_path, index=False, encoding="utf-8", lineterminator="\n")

    review_df = build_match_review_sheet(df_a, df_b)
    bench = _load_benchmark_tables()
    cat_a = build_shop_catalogue("shop_a", df_a, bench)
    cat_b = build_shop_catalogue("shop_b", df_b, bench)
    templates = generate_manual_entry_templates(cat_a, cat_b)

    return {
        "raw_csvs": raw_csvs,
        "price_comparison_path": price_cmp_path,
        "review_sheet_rows": len(review_df),
        "catalogue_a_rows": len(cat_a),
        "catalogue_b_rows": len(cat_b),
        "templates": templates,
    }


if __name__ == "__main__":
    summary = build_all()
    print("Step 3 pipeline complete:", summary)
