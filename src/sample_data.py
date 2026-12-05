"""Synthetic sample-data generator (Sections 5.8 and 22.5). SYNTHETIC DATA ONLY.

Generates fictional catalogues for "Sample Shop A" and "Sample Shop B" in the exact
catalogue format of Section 22.2, so that the real-data code path can be developed and
tested before verified real data exists. Only the file location differs (``config``).

Every product name starts with ``SYN``, every file name contains ``SYNTHETIC_DATA``,
and ``spec_source`` / ``match_method`` are ``synthetic``. No value produced here is real:
names, prices, specifications and benchmark scores are invented for development only.

Run:  ``python -m src.sample_data``  (deterministic, seed = ``config.RANDOM_SEED``)
"""
from __future__ import annotations

import csv
import random
from pathlib import Path
from typing import Any, Optional

from src import config

SHOP_PRICE_DATES: dict[str, str] = {"shop_a": "2026-11-14", "shop_b": "2026-11-16"}
BOTH, ONLY_A, ONLY_B = "both", "shop_a", "shop_b"

# Price-difference plan for products listed by both shops (mirrors Section 23.4)
IDENTICAL_PRICE_SHARE = 0.20      # a fifth of the pairs have identical prices
LARGE_DIFF_COUNT = 4              # "a few up to 10%"
SMALL_DIFF_RANGE_PCT = (0.5, 4.5)
LARGE_DIFF_RANGE_PCT = (6.0, 9.5)
PRICE_ROUNDING_LKR = 50

# ---------------------------------------------------------------------------
# Product tables (all fictional). Columns are documented above each table.
# ---------------------------------------------------------------------------

# name, brand, socket, generation, release_year, cores, threads, base, boost, cache_mb,
# processor_power_w, power_definition, integrated_graphics, boxed_cooler, price, cpu_gaming, availability
_CPUS: list[tuple] = [
    ("SYN AMD Ryzen S3 4100", "AMD", "AM4", "Ryzen S 4000", 2022, 4, 8, 3.8, 4.0, 4, 88, "ppt", False, True, 28000, 38.0, BOTH),
    ("SYN AMD Ryzen S5 5500", "AMD", "AM4", "Ryzen S 5000", 2022, 6, 12, 3.6, 4.2, 16, 88, "ppt", False, True, 42000, 47.0, BOTH),
    ("SYN AMD Ryzen S5 5600", "AMD", "AM4", "Ryzen S 5000", 2022, 6, 12, 3.5, 4.4, 32, 88, "ppt", False, True, 48000, 52.0, BOTH),
    ("SYN AMD Ryzen S5 5600G", "AMD", "AM4", "Ryzen S 5000", 2021, 6, 12, 3.9, 4.4, 16, 88, "ppt", True, True, 52000, 50.0, BOTH),
    ("SYN AMD Ryzen S7 5700X", "AMD", "AM4", "Ryzen S 5000", 2022, 8, 16, 3.4, 4.6, 32, 76, "ppt", False, False, 68000, 57.0, BOTH),
    ("SYN AMD Ryzen S7 5800X3D", "AMD", "AM4", "Ryzen S 5000", 2022, 8, 16, 3.4, 4.5, 96, 142, "ppt", False, False, 105000, 72.0, ONLY_A),
    ("SYN AMD Ryzen S5 7500F", "AMD", "AM5", "Ryzen S 7000", 2023, 6, 12, 3.7, 5.0, 32, 88, "ppt", False, False, 58000, 66.0, BOTH),
    ("SYN AMD Ryzen S5 7600", "AMD", "AM5", "Ryzen S 7000", 2023, 6, 12, 3.8, 5.1, 32, 88, "ppt", True, True, 72000, 67.0, BOTH),
    ("SYN AMD Ryzen S5 9600X", "AMD", "AM5", "Ryzen S 9000", 2024, 6, 12, 3.9, 5.4, 32, 88, "ppt", True, False, 88000, 74.0, BOTH),
    ("SYN AMD Ryzen S7 7700", "AMD", "AM5", "Ryzen S 7000", 2023, 8, 16, 3.8, 5.3, 32, 88, "ppt", True, True, 98000, 70.0, BOTH),
    ("SYN AMD Ryzen S7 9700X", "AMD", "AM5", "Ryzen S 9000", 2024, 8, 16, 3.8, 5.5, 32, 88, "ppt", True, False, 120000, 77.0, BOTH),
    ("SYN AMD Ryzen S7 7800X3D", "AMD", "AM5", "Ryzen S 7000", 2023, 8, 16, 4.2, 5.0, 96, 162, "ppt", True, False, 150000, 88.0, BOTH),
    ("SYN AMD Ryzen S9 9900X", "AMD", "AM5", "Ryzen S 9000", 2024, 12, 24, 4.4, 5.6, 64, 162, "ppt", True, False, 175000, 80.0, BOTH),
    ("SYN AMD Ryzen S9 9950X", "AMD", "AM5", "Ryzen S 9000", 2024, 16, 32, 4.3, 5.7, 64, 230, "ppt", True, False, 240000, 84.0, ONLY_B),
    ("SYN Intel Core S3 12100F", "Intel", "LGA1700", "Core S 12th gen", 2022, 4, 8, 3.3, 4.3, 12, 89, "max_turbo", False, True, 30000, 44.0, BOTH),
    ("SYN Intel Core S5 12400", "Intel", "LGA1700", "Core S 12th gen", 2022, 6, 12, 2.5, 4.4, 18, 117, "max_turbo", True, True, 48000, 55.0, BOTH),
    ("SYN Intel Core S5 13400F", "Intel", "LGA1700", "Core S 13th gen", 2023, 10, 16, 2.5, 4.6, 20, None, None, False, True, 62000, 61.0, BOTH),  # TRAP: processor_power_w empty
    ("SYN Intel Core S5 14600K", "Intel", "LGA1700", "Core S 14th gen", 2023, 14, 20, 3.5, 5.3, 24, 181, "max_turbo", True, False, 105000, 75.0, BOTH),
    ("SYN Intel Core S7 14700K", "Intel", "LGA1700", "Core S 14th gen", 2023, 20, 28, 3.4, 5.6, 33, 253, "max_turbo", True, False, 140000, 80.0, BOTH),
    ("SYN Intel Core S9 14900K", "Intel", "LGA1700", "Core S 14th gen", 2023, 24, 32, 3.2, 6.0, 36, 253, "max_turbo", True, False, 190000, 86.0, ONLY_A),
    ("SYN Intel Core Ultra S5 225", "Intel", "LGA1851", "Core Ultra S 200", 2025, 10, 10, 3.3, 4.9, 20, 121, "max_turbo", True, False, 70000, 64.0, ONLY_B),
    ("SYN Intel Core Ultra S5 245K", "Intel", "LGA1851", "Core Ultra S 200", 2024, 14, 14, 4.2, 5.2, 24, 159, "max_turbo", True, False, 95000, 73.0, BOTH),
    ("SYN Intel Core Ultra S7 265K", "Intel", "LGA1851", "Core Ultra S 200", 2024, 20, 20, 3.9, 5.5, 30, 250, "max_turbo", True, False, 130000, 79.0, BOTH),
    ("SYN Intel Core Ultra S9 285K", "Intel", "LGA1851", "Core Ultra S 200", 2024, 24, 24, 3.7, 5.7, 36, 250, "max_turbo", True, False, 200000, 85.0, BOTH),
]
# TRAP: the CPU with no cpu_mt score (every other CPU has both CPU metrics)
_CPU_WITHOUT_CPU_MT = "SYN AMD Ryzen S7 9700X"

# name, brand, supported_sockets, supported_power_w, cooler_height_mm, price, availability
_COOLERS: list[tuple] = [
    ("SYN DeepCool AK-S200 Basic", "DeepCool", "AM4;AM5;LGA1700", 130, 133.0, 4500, BOTH),
    ("SYN ID-Cooling SE-S214", "ID-Cooling", "AM4;AM5;LGA1700;LGA1851", 150, 150.0, 6500, BOTH),
    ("SYN Cooler Master Hyper S212", "Cooler Master", "AM4;AM5;LGA1200;LGA1700", 150, 158.8, 8500, BOTH),
    ("SYN Thermalright Assassin S120", "Thermalright", "AM4;AM5;LGA1700;LGA1851", 220, 154.0, 11000, BOTH),
    ("SYN DeepCool AK-S400", "DeepCool", "AM4;AM5;LGA1700;LGA1851", 220, 155.0, 12500, BOTH),
    ("SYN Noctua NH-SU12", "Noctua", "AM4;AM5;LGA1700;LGA1851", 200, 158.0, 32000, ONLY_A),
    ("SYN Thermalright Phantom S120 Dual Tower", "Thermalright", "AM4;AM5;LGA1200;LGA1700;LGA1851", 270, 157.0, 18500, BOTH),
    ("SYN Noctua NH-SL9 Low Profile", "Noctua", "LGA1700;LGA1851", 75, 47.0, 21000, BOTH),
    ("SYN AMD-Fit AF-S120", "ID-Cooling", "AM4;AM5", 95, 120.0, 5000, ONLY_B),
    ("SYN be quiet Pure Rock S2", "be quiet!", "AM4;AM5;LGA1700;LGA1851", 150, None, 13500, BOTH),       # TRAP: height empty
    ("SYN Arctic Freezer S36", "Arctic", "AM4;AM5;LGA1700;LGA1851", None, 159.0, 14500, BOTH),            # TRAP: power empty
]

# name, brand, socket, chipset, memory_type, form_factor, price, availability
_MOTHERBOARDS: list[tuple] = [
    ("SYN ASUS PRIME A520M-S", "ASUS", "AM4", "A520", "DDR4", "Micro ATX", 22000, BOTH),
    ("SYN MSI B550 TOMAHAWK-S", "MSI", "AM4", "B550", "DDR4", "ATX", 38000, BOTH),
    ("SYN Gigabyte B550M DS3H-S", "Gigabyte", "AM4", "B550", "DDR4", "Micro ATX", 30000, BOTH),
    ("SYN ASUS PRIME A620M-S", "ASUS", "AM5", "A620", "DDR5", "Micro ATX", 32000, BOTH),
    ("SYN MSI B650 GAMING PLUS-S", "MSI", "AM5", "B650", "DDR5", "ATX", 55000, BOTH),
    ("SYN Gigabyte B650I AORUS-S", "Gigabyte", "AM5", "B650", "DDR5", "Mini ITX", 75000, BOTH),
    ("SYN ASUS TUF X870-S", "ASUS", "AM5", "X870", "DDR5", "ATX", 110000, BOTH),
    ("SYN MSI PRO H610M-S DDR4", "MSI", "LGA1700", "H610", "DDR4", "Micro ATX", 24000, BOTH),
    ("SYN Gigabyte B760M DS3H-S DDR4", "Gigabyte", "LGA1700", "B760", "DDR4", "Micro ATX", 34000, BOTH),
    ("SYN ASUS PRIME B760-S D5", "ASUS", "LGA1700", "B760", "DDR5", "ATX", 45000, BOTH),
    ("SYN MSI Z790 EDGE-S", "MSI", "LGA1700", "Z790", "DDR5", "ATX", 95000, BOTH),
    ("SYN ASUS PRIME B860M-S", "ASUS", "LGA1851", "B860", "DDR5", "Micro ATX", 48000, BOTH),
    ("SYN MSI Z890 TOMAHAWK-S", "MSI", "LGA1851", "Z890", "DDR5", "ATX", 105000, BOTH),
    ("SYN Gigabyte H810M-S", "Gigabyte", "LGA1851", "H810", "DDR5", "Micro ATX", 36000, ONLY_A),
    ("SYN ASRock B650M PRO-S", "ASRock", "AM5", "B650", "DDR5", "Micro ATX", 44000, ONLY_B),
]

# name, brand, ddr_generation, capacity_gb, module_count, speed_mhz, price, availability
_RAM: list[tuple] = [
    ("SYN Kingston Fury-S 8GB DDR4 3200", "Kingston", "DDR4", 8, 1, 3200, 7500, BOTH),
    ("SYN Corsair Vengeance-S 16GB DDR4 3200", "Corsair", "DDR4", 16, 1, 3200, 13000, BOTH),
    ("SYN G.Skill Ripjaws-S 16GB (2x8GB) DDR4 3600", "G.Skill", "DDR4", 16, 2, 3600, 14500, BOTH),
    ("SYN Corsair Vengeance-S 32GB (2x16GB) DDR4 3600", "Corsair", "DDR4", 32, 2, 3600, 27000, BOTH),
    ("SYN Kingston Fury-S 16GB DDR5 5600", "Kingston", "DDR5", 16, 1, 5600, 16500, BOTH),
    ("SYN G.Skill Flare-S 32GB (2x16GB) DDR5 6000", "G.Skill", "DDR5", 32, 2, 6000, 33000, BOTH),
    ("SYN Crucial Pro-S 32GB DDR5 5600", "Crucial", "DDR5", 32, 1, 5600, 31000, BOTH),
    ("SYN Corsair Vengeance-S 64GB (2x32GB) DDR5 6000", "Corsair", "DDR5", 64, 2, 6000, 62000, BOTH),
]

# name, brand, slot, capacity_gb, storage_type, drive_form, price, availability
_STORAGE: list[tuple] = [
    ("SYN Kingston NV-S 250GB M.2 NVMe SSD", "Kingston", "ssd", 250, "m2_nvme", "m2", 8500, BOTH),
    ("SYN Lexar NM-S610 500GB M.2 NVMe SSD", "Lexar", "ssd", 500, "m2_nvme", "m2", 13000, BOTH),
    ("SYN Samsung 980-S 500GB M.2 NVMe SSD", "Samsung", "ssd", 500, "m2_nvme", "m2", 16000, BOTH),
    ("SYN Kingston NV-S 1TB M.2 NVMe SSD", "Kingston", "ssd", 1000, "m2_nvme", "m2", 22000, BOTH),
    ("SYN WD Blue SN-S580 1TB M.2 NVMe SSD", "WD", "ssd", 1000, "m2_nvme", "m2", 26000, BOTH),
    ("SYN Samsung 990-S 2TB M.2 NVMe SSD", "Samsung", "ssd", 2000, "m2_nvme", "m2", 52000, ONLY_A),
    ("SYN Crucial P3-S 2TB M.2 NVMe SSD", "Crucial", "ssd", 2000, "m2_nvme", "m2", 45000, ONLY_B),
    ("SYN Kingston A-S400 250GB 2.5in SATA SSD", "Kingston", "ssd", 250, "sata_ssd", "2.5in", 9000, BOTH),
    ("SYN Crucial MX-S500 500GB 2.5in SATA SSD", "Crucial", "ssd", 500, "sata_ssd", "2.5in", 12500, BOTH),
    ("SYN Samsung 870-S 1TB 2.5in SATA SSD", "Samsung", "ssd", 1000, "sata_ssd", "2.5in", 21000, BOTH),
    ("SYN Crucial MX-S500 2TB 2.5in SATA SSD", "Crucial", "ssd", 2000, "sata_ssd", "2.5in", 42000, BOTH),
    ("SYN Seagate Barracuda-S 1TB 3.5in HDD", "Seagate", "hdd", 1000, "hdd", "3.5in", 14500, BOTH),
    ("SYN WD Blue-S 1TB 3.5in HDD", "WD", "hdd", 1000, "hdd", "3.5in", 15000, BOTH),
    ("SYN Seagate Barracuda-S 2TB 3.5in HDD", "Seagate", "hdd", 2000, "hdd", "3.5in", 19500, BOTH),
    ("SYN Toshiba P-S300 2TB 3.5in HDD", "Toshiba", "hdd", 2000, "hdd", "3.5in", 21000, BOTH),
    ("SYN WD Blue-S 4TB 3.5in HDD", "WD", "hdd", 4000, "hdd", "3.5in", 32000, BOTH),
]

# GPU chips (= benchmark keys): key, vendor, vram_gb, board_power_w, release_year,
# relative performance p (0-1, drives the synthetic scores), recommended_psu_w, base price
_GPU_CHIPS: dict[str, tuple] = {
    "SYN Radeon SX 6500 XT 4GB": ("amd", 4, 107, 2022, 0.08, 450, 52000),
    "SYN GeForce SX 3050 8GB": ("nvidia", 8, 130, 2022, 0.15, 550, 62000),
    "SYN Radeon SX 6600 8GB": ("amd", 8, 132, 2021, 0.27, 450, 78000),
    "SYN GeForce SX 5050 8GB": ("nvidia", 8, 130, 2025, 0.33, 550, 85000),
    "SYN Radeon SX 7600 8GB": ("amd", 8, 165, 2023, 0.37, 550, 95000),
    "SYN GeForce SX 3060 12GB": ("nvidia", 12, 170, 2021, 0.28, 550, 98000),
    "SYN GeForce SX 4060 8GB": ("nvidia", 8, 115, 2023, 0.38, 550, 105000),
    "SYN Radeon SX 7600 XT 16GB": ("amd", 16, 190, 2024, 0.42, 600, 118000),
    "SYN GeForce SX 5060 8GB": ("nvidia", 8, 145, 2025, 0.45, 550, 115000),
    "SYN GeForce SX 4060 Ti 8GB": ("nvidia", 8, 160, 2023, 0.48, 550, 135000),
    "SYN GeForce SX 4060 Ti 16GB": ("nvidia", 16, 165, 2023, 0.50, 550, 155000),
    "SYN Radeon SX 6750 XT 12GB": ("amd", 12, 250, 2022, 0.52, 650, 145000),
    "SYN Radeon SX 9060 XT 16GB": ("amd", 16, 160, 2025, 0.55, 550, 150000),
    "SYN GeForce SX 5060 Ti 16GB": ("nvidia", 16, 180, 2025, 0.56, 600, 170000),
    "SYN Radeon SX 7700 XT 12GB": ("amd", 12, 245, 2023, 0.58, 700, 165000),
    "SYN GeForce SX 4070 Super 12GB": ("nvidia", 12, 220, 2024, 0.66, 650, 230000),
    "SYN Radeon SX 7800 XT 16GB": ("amd", 16, 263, 2023, 0.67, 700, 210000),
    "SYN GeForce SX 5070 12GB": ("nvidia", 12, 250, 2025, 0.68, 650, 220000),
    "SYN Radeon SX 9070 16GB": ("amd", 16, 220, 2025, 0.74, 650, 260000),
    "SYN GeForce SX 5070 Ti 16GB": ("nvidia", 16, 300, 2025, 0.80, 750, 340000),
    "SYN Radeon SX 9070 XT 16GB": ("amd", 16, 304, 2025, 0.82, 750, 300000),
    "SYN GeForce SX 5080 16GB": ("nvidia", 16, 360, 2025, 0.90, 850, 480000),
    "SYN GeForce SX 5090 32GB": ("nvidia", 32, 575, 2025, 1.00, 1000, 1050000),
}
# TRAP: the GPU chip with no gpu_compute score (single product, listed by both shops)
_GPU_CHIP_WITHOUT_COMPUTE = "SYN Radeon SX 9060 XT 16GB"

# chip key, board brand, board variant name, length_mm, price delta vs chip base, availability
_GPUS: list[tuple] = [
    ("SYN Radeon SX 6500 XT 4GB", "Sapphire", "Pulse", 175, 0, ONLY_A),
    ("SYN GeForce SX 3050 8GB", "ZOTAC", "Twin Edge", 200, 0, BOTH),
    ("SYN Radeon SX 6600 8GB", "PowerColor", "Fighter", 190, 0, BOTH),
    ("SYN GeForce SX 5050 8GB", "MSI", "Ventus 2X", 210, 0, BOTH),
    ("SYN Radeon SX 7600 8GB", "Sapphire", "Pulse", 204, 0, BOTH),
    ("SYN Radeon SX 7600 8GB", "PowerColor", "Hellhound", 267, 6000, BOTH),
    ("SYN GeForce SX 3060 12GB", "Gigabyte", "Gaming OC", 242, 0, BOTH),
    ("SYN GeForce SX 4060 8GB", "MSI", "Ventus 2X", 199, 0, BOTH),
    ("SYN GeForce SX 4060 8GB", "ASUS", "Dual OC", 250, 7000, BOTH),
    ("SYN Radeon SX 7600 XT 16GB", "Sapphire", "Pulse", 268, 0, BOTH),
    ("SYN GeForce SX 5060 8GB", "Gigabyte", "Windforce", 240, 0, BOTH),
    ("SYN GeForce SX 4060 Ti 8GB", "MSI", "Gaming X", 251, 0, BOTH),
    ("SYN GeForce SX 4060 Ti 16GB", "ZOTAC", "AMP", 285, 0, BOTH),
    ("SYN Radeon SX 6750 XT 12GB", "PowerColor", "Red Devil", 267, 0, ONLY_B),
    ("SYN Radeon SX 9060 XT 16GB", "Sapphire", "Pulse", 280, 0, BOTH),
    ("SYN GeForce SX 5060 Ti 16GB", "Gigabyte", "Eagle", 230, 0, BOTH),
    ("SYN GeForce SX 5060 Ti 16GB", "ZOTAC", "Twin Edge", 300, 9000, BOTH),
    ("SYN Radeon SX 7700 XT 12GB", "PowerColor", "Hellhound", 280, 0, BOTH),
    ("SYN GeForce SX 4070 Super 12GB", "ASUS", "Dual", 310, 0, ONLY_B),
    ("SYN Radeon SX 7800 XT 16GB", "Sapphire", "Nitro+", 320, 0, BOTH),
    ("SYN GeForce SX 5070 12GB", "MSI", "Shadow 3X", 300, 0, BOTH),
    ("SYN Radeon SX 9070 16GB", "PowerColor", "Reaper", 325, 0, BOTH),
    ("SYN GeForce SX 5070 Ti 16GB", "Gigabyte", "Gaming OC", 330, 0, BOTH),
    ("SYN Radeon SX 9070 XT 16GB", "Sapphire", "Pulse", 340, 0, BOTH),
    ("SYN GeForce SX 5080 16GB", "ASUS", "TUF Gaming", 348, 0, BOTH),
    ("SYN GeForce SX 5090 32GB", "MSI", "Suprim", 357, 0, ONLY_A),
]

# name, brand, rated_wattage_w, price, availability
_PSUS: list[tuple] = [
    ("SYN Antec Atom-S 450W", "Antec", 450, 12000, BOTH),
    ("SYN Cooler Master MWE-S 550W Bronze", "Cooler Master", 550, 14500, BOTH),
    ("SYN Corsair CX-S 550W Bronze", "Corsair", 550, 16000, BOTH),
    ("SYN Cooler Master MWE-S 650W Bronze", "Cooler Master", 650, 19000, BOTH),
    ("SYN Corsair RM-S 650W Gold", "Corsair", 650, 21000, BOTH),
    ("SYN MSI MAG-S 750W Gold", "MSI", 750, 25000, BOTH),
    ("SYN Corsair RM-S 850W Gold", "Corsair", 850, 32000, BOTH),
    ("SYN Seasonic Focus-S 1000W Gold", "Seasonic", 1000, 45000, BOTH),
]

# name, brand, supported_form_factors, max_gpu_length_mm, max_cooler_height_mm,
# drive_bays_3_5, drive_bays_2_5, price, availability
_CASES: list[tuple] = [
    ("SYN NZXT H5-S Flow", "NZXT", "ATX;Micro ATX;Mini ITX", 365, 165, 1, 2, 28000, BOTH),
    ("SYN Lian Li Lancool-S 216", "Lian Li", "EATX;ATX;Micro ATX;Mini ITX", 392, 180, 2, 4, 38000, BOTH),
    ("SYN Corsair 4000D-S Airflow", "Corsair", "ATX;Micro ATX;Mini ITX", 360, 170, 2, 2, 35000, BOTH),
    ("SYN Montech Air-S 100", "Montech", "Micro ATX;Mini ITX", 330, 161, 2, 2, 17000, BOTH),
    ("SYN Cooler Master Q-S300L", "Cooler Master", "Micro ATX;Mini ITX", 360, 159, 1, 4, 16000, BOTH),
    ("SYN Cooler Master NR-S200 Mini", "Cooler Master", "Mini ITX", 250, 155, 1, 3, 30000, BOTH),      # TRAP: small form factor only, shortest GPU clearance
    ("SYN Fractal Pop-S Air", "Fractal Design", "ATX;Micro ATX;Mini ITX", 405, 170, None, 2, 27000, BOTH),  # TRAP: drive_bays_3_5 empty
    ("SYN Antec NX-S410", "Antec", "ATX;Micro ATX;Mini ITX", 350, 165, 0, 2, 15000, BOTH),             # TRAP: drive_bays_3_5 = 0 (verified none)
    ("SYN DeepCool CH-S560", "DeepCool", "ATX;Micro ATX;Mini ITX", 380, 175, 2, 0, 32000, BOTH),       # TRAP: drive_bays_2_5 = 0
    ("SYN Phanteks XT-S Pro", "Phanteks", "EATX;ATX;Micro ATX;Mini ITX", 415, 184, 2, 2, 40000, ONLY_A),
    ("SYN Thermaltake S-S200", "Thermaltake", "ATX;Micro ATX;Mini ITX", 380, 170, 2, 2, 21000, ONLY_B),
]

_WARRANTY: dict[str, str] = {
    "cpu": "3 Years", "cooler": "1 Year", "motherboard": "3 Years", "ram": "Lifetime",
    "ssd": "3 Years", "hdd": "2 Years", "gpu": "3 Years", "psu": "5 Years", "case": "1 Year",
}
_SLOT_ORDER: tuple[str, ...] = ("cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case")


# ---------------------------------------------------------------------------
# Product construction
# ---------------------------------------------------------------------------
def _product(slot: str, name: str, brand: str, price: int, availability: str,
             specs: dict[str, Any], metrics: Optional[dict[str, dict[str, Any]]] = None) -> dict[str, Any]:
    return {"slot": slot, "name": name, "brand": brand, "price": price,
            "availability": availability, "specs": specs, "metrics": metrics or {}}


def _cpu_products(rng: random.Random) -> list[dict[str, Any]]:
    out = []
    for (name, brand, socket, gen, year, cores, threads, base, boost, cache, power, pdef,
         igpu, boxed, price, gaming, avail) in _CPUS:
        key = name
        # Synthetic multi-thread score: grows with cores, extra threads and boost clock
        mt = (cores * 12.0 + (threads - cores) * 4.0) * boost * rng.uniform(0.95, 1.05)
        metrics = {"cpu_gaming": {"key": key, "score": round(gaming * rng.uniform(0.98, 1.02), 1),
                                  "type": "measured"}}
        if name != _CPU_WITHOUT_CPU_MT:
            metrics["cpu_mt"] = {"key": key, "score": round(mt, 1), "type": "measured"}
        specs = {"socket": socket, "generation": gen, "release_year": year, "cores": cores,
                 "threads": threads, "base_clock_ghz": base, "boost_clock_ghz": boost,
                 "cache_mb": cache, "processor_power_w": power, "power_definition": pdef,
                 "integrated_graphics": igpu, "boxed_cooler_included": boxed}
        out.append(_product("cpu", name, brand, price, avail, specs, metrics))
    return out


def _gpu_products(rng: random.Random) -> list[dict[str, Any]]:
    chip_scores: dict[str, tuple[float, float]] = {}
    for key, (vendor, _vram, _bp, _yr, p, _rec, _price) in _GPU_CHIPS.items():
        gaming = 300 + 9500 * p * rng.uniform(0.97, 1.03)                         # 0-10,000 style, modelled
        compute = 200 + 9000 * (p ** 1.2) * (1.0 if vendor == "nvidia" else 0.7) * rng.uniform(0.95, 1.05)
        chip_scores[key] = (round(gaming), round(compute, 1))
    out = []
    for chip, board_brand, variant, length, delta, avail in _GPUS:
        vendor, vram, bp, year, _p, rec, base_price = _GPU_CHIPS[chip]
        gaming, compute = chip_scores[chip]
        metrics = {"gpu_gaming": {"key": chip, "score": gaming, "type": "modelled"}}
        if chip != _GPU_CHIP_WITHOUT_COMPUTE:
            metrics["gpu_compute"] = {"key": chip, "score": compute, "type": "measured"}
        chip_label = chip.removeprefix("SYN ")
        name = f"SYN {board_brand} {chip_label.rsplit(' ', 1)[0]} {variant} {vram}GB"
        specs = {"gpu_model": chip, "gpu_vendor": vendor, "release_year": year, "vram_gb": vram,
                 "board_power_w": bp, "length_mm": length, "recommended_psu_w": rec}
        out.append(_product("gpu", name, board_brand, base_price + delta, avail, specs, metrics))
    return out


def build_products(seed: int = config.RANDOM_SEED) -> list[dict[str, Any]]:
    """Return every synthetic product (both shops) in a fixed slot order."""
    rng = random.Random(seed)
    products = _cpu_products(rng)
    for name, brand, sockets, power, height, price, avail in _COOLERS:
        products.append(_product("cooler", name, brand, price, avail, {
            "supported_sockets": sockets, "supported_power_w": power, "cooler_height_mm": height}))
    for name, brand, socket, chipset, mem, ff, price, avail in _MOTHERBOARDS:
        bc_entry = config.CHIPSET_BOARD_CLASS_TABLE.get((socket, chipset))
        board_class = bc_entry[0] if bc_entry is not None else None
        products.append(_product("motherboard", name, brand, price, avail, {
            "socket": socket, "chipset": chipset, "board_class": board_class,
            "memory_type": mem, "form_factor": ff}))
    for name, brand, gen, cap, modules, speed, price, avail in _RAM:
        products.append(_product("ram", name, brand, price, avail, {
            "ddr_generation": gen, "capacity_gb": cap, "module_count": modules, "speed_mhz": speed}))
    for slot in ("ssd", "hdd"):
        for name, brand, s, cap, stype, form, price, avail in _STORAGE:
            if s == slot:
                products.append(_product(slot, name, brand, price, avail, {
                    "capacity_gb": cap, "storage_type": stype, "drive_form": form}))
    products.extend(_gpu_products(rng))
    for name, brand, watts, price, avail in _PSUS:
        products.append(_product("psu", name, brand, price, avail, {"rated_wattage_w": watts}))
    for name, brand, ffs, gpu_len, cool_h, b35, b25, price, avail in _CASES:
        ff_set = {tok.strip() for tok in ffs.split(config.LIST_SEPARATOR) if tok.strip()} if ffs else set()
        if not ff_set or gpu_len is None or cool_h is None:
            case_class = None
        elif (
            "EATX" in ff_set
            and float(gpu_len) >= config.CASE_CLASS_3_MIN_GPU_MM
            and float(cool_h) >= config.CASE_CLASS_3_MIN_COOLER_MM
        ):
            case_class = 3
        elif (
            "ATX" in ff_set
            and float(gpu_len) >= config.CASE_CLASS_2_MIN_GPU_MM
            and float(cool_h) >= config.CASE_CLASS_2_MIN_COOLER_MM
        ):
            case_class = 2
        else:
            case_class = 1
        products.append(_product("case", name, brand, price, avail, {
            "supported_form_factors": ffs, "max_gpu_length_mm": gpu_len,
            "max_cooler_height_mm": cool_h, "drive_bays_3_5": b35, "drive_bays_2_5": b25,
            "case_class": case_class}))
    products.sort(key=lambda p: _SLOT_ORDER.index(p["slot"]))   # stable: keeps table order
    _assign_shop_prices(products, rng)
    return products


def _round_price(value: float) -> int:
    return int(round(value / PRICE_ROUNDING_LKR) * PRICE_ROUNDING_LKR)


def _assign_shop_prices(products: list[dict[str, Any]], rng: random.Random) -> None:
    """Shop A price = table price; Shop B price for shared products follows the 23.4-like plan."""
    shared = [i for i, p in enumerate(products) if p["availability"] == BOTH]
    order = shared[:]
    rng.shuffle(order)
    n_identical = round(IDENTICAL_PRICE_SHARE * len(shared))
    identical = set(order[:n_identical])
    large = set(order[n_identical:n_identical + LARGE_DIFF_COUNT])
    for i, p in enumerate(products):
        base = p["price"]
        prices: dict[str, int] = {}
        if p["availability"] in (BOTH, ONLY_A):
            prices["shop_a"] = base
        if p["availability"] == ONLY_B:
            prices["shop_b"] = base
        elif p["availability"] == BOTH:
            if i in identical:
                prices["shop_b"] = base
            else:
                lo, hi = LARGE_DIFF_RANGE_PCT if i in large else SMALL_DIFF_RANGE_PCT
                pct = rng.uniform(lo, hi) * rng.choice((-1, 1))
                b_price = _round_price(base * (1 + pct / 100))
                if b_price == base:
                    b_price = base + PRICE_ROUNDING_LKR
                prices["shop_b"] = b_price
        p["prices"] = prices


# ---------------------------------------------------------------------------
# Catalogue rows (Section 22.2 format)
# ---------------------------------------------------------------------------
def _cell(value: Any) -> str:
    """CSV cell: None -> empty, bool -> true/false, everything else as text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def catalogue_rows(products: list[dict[str, Any]], shop: str) -> list[dict[str, str]]:
    """Rows of one shop's catalogue with exactly ``config.CATALOGUE_COLUMNS``."""
    rows: list[dict[str, str]] = []
    counters: dict[str, int] = {}
    price_date = SHOP_PRICE_DATES[shop]
    for p in products:
        if shop not in p["prices"]:
            continue
        slot = p["slot"]
        counters[slot] = counters.get(slot, 0) + 1
        idx = counters[slot]
        row: dict[str, Any] = {c: None for c in config.CATALOGUE_COLUMNS}
        row.update({
            "part_id": f"{shop}:{slot}:{idx:04d}", "slot": slot, "shop": shop,
            "shop_product_name": p["name"], "name": p["name"], "brand": p["brand"],
            "model_code": f"SYN-{slot.upper()}-{abs(hash_name(p['name'])) % 100000:05d}",
            "warranty": _WARRANTY[slot], "price_lkr": p["prices"][shop], "price_date": price_date,
            "match_status": "verified", "match_method": "synthetic", "match_confidence": 100,
            "spec_source": "synthetic", "source_url": None, "date_verified": price_date,
        })
        for col in config.CATALOGUE_SLOT_COLUMNS[slot]:
            row[col] = p["specs"].get(col)
        for metric, m in p["metrics"].items():
            row[f"{metric}_key"] = m["key"]
            row[f"{metric}_score"] = m["score"]
            row[f"{metric}_type"] = m["type"]
            # _pct, _tier and tier_method stay empty: computed later from the market reference set
        rows.append({c: _cell(row[c]) for c in config.CATALOGUE_COLUMNS})
    return rows


def hash_name(name: str) -> int:
    """Deterministic (process-independent) small hash used for synthetic model codes."""
    h = 0
    for ch in name:
        h = (h * 131 + ord(ch)) % 1_000_003
    return h


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


SMALL_FIXTURE_CPU_COUNT = 6
SMALL_FIXTURE_GPU_COUNT = 6


def small_fixture_rows(shop_a_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """A few Shop A CPUs and GPUs (< MIN_PARTS_FOR_KMEANS benchmark models) for the skip path."""
    cpus = [r for r in shop_a_rows if r["slot"] == "cpu" and r["cpu_mt_score"]][:SMALL_FIXTURE_CPU_COUNT]
    gpus, seen = [], set()
    for r in shop_a_rows:
        if r["slot"] == "gpu" and r["gpu_compute_score"] and r["gpu_gaming_key"] not in seen:
            gpus.append(r)
            seen.add(r["gpu_gaming_key"])
        if len(gpus) == SMALL_FIXTURE_GPU_COUNT:
            break
    return cpus + gpus


_README = """# SYNTHETIC DATA — development sample (Section 5.8 / 22.5)

Everything in this folder is **SYNTHETIC DATA**: two fictional shops ("Sample Shop A",
"Sample Shop B"), invented product names (all start with `SYN`), invented LKR prices,
invented specifications and invented benchmark scores. **No value here is real** and none
may be described as real.

Files (exact catalogue columns of Section 22.2):
- `SYNTHETIC_DATA_catalogue_shop_a.csv` - Sample Shop A, price date {date_a}
- `SYNTHETIC_DATA_catalogue_shop_b.csv` - Sample Shop B, price date {date_b}
- `SYNTHETIC_DATA_small_fixture_catalogue.csv` - fewer than MIN_PARTS_FOR_KMEANS benchmark
  models, used to test the K-Means skip path

Regenerate (deterministic): `python -m src.sample_data`

`*_pct`, `*_tier` and `tier_method` are intentionally empty: they are computed from the market
reference set in Steps 4-5, exactly as for real data.

Deliberate trap rows (present in both shops): cooler without `cooler_height_mm`
(`SYN be quiet Pure Rock S2`); cooler without `supported_power_w` (`SYN Arctic Freezer S36`);
CPU without `processor_power_w` (`SYN Intel Core S5 13400F`); case with empty `drive_bays_3_5`
(`SYN Fractal Pop-S Air`); case with `drive_bays_3_5 = 0` (`SYN Antec NX-S410`); case with
`drive_bays_2_5 = 0` (`SYN DeepCool CH-S560`); Mini ITX-only case with the shortest GPU
clearance (`SYN Cooler Master NR-S200 Mini`, GPUs longer than 250 mm do not fit); CPUs without
integrated graphics (`integrated_graphics = false`); CPU with no `cpu_mt` score
(`SYN AMD Ryzen S7 9700X`); GPU with no `gpu_compute` score (`SYN Radeon SX 9060 XT 16GB` chip).
"""


def generate(out_dir: Path = config.SAMPLE_DIR, seed: int = config.RANDOM_SEED) -> dict[str, Path]:
    """Write the synthetic catalogues and the small fixture; return their paths."""
    products = build_products(seed)
    rows = {shop: catalogue_rows(products, shop) for shop in config.SHOP_IDS}
    paths = {
        "shop_a": out_dir / config.CATALOGUE_FILES["sample"]["shop_a"].name,
        "shop_b": out_dir / config.CATALOGUE_FILES["sample"]["shop_b"].name,
        "small_fixture": out_dir / config.SAMPLE_SMALL_FIXTURE_FILE.name,
        "readme": out_dir / "SYNTHETIC_DATA_README.md",
    }
    _write_csv(paths["shop_a"], rows["shop_a"])
    _write_csv(paths["shop_b"], rows["shop_b"])
    _write_csv(paths["small_fixture"], small_fixture_rows(rows["shop_a"]))
    paths["readme"].write_text(
        _README.format(date_a=SHOP_PRICE_DATES["shop_a"], date_b=SHOP_PRICE_DATES["shop_b"]),
        encoding="utf-8", newline="\n")
    return paths


if __name__ == "__main__":
    for label, path in generate().items():
        print(f"[{config.SYNTHETIC_LABEL}] wrote {label}: {path}")
