"""Pydantic v2 request and validation schemas for the thin FastAPI bridge (Section 22.3)."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src import config
from src.models import Request, ShopId, Slot, StorageMode, Style

SortOption = Literal["price_asc", "price_desc", "name_asc"]
ResolutionOption = Literal["1080p", "1440p", "4K"]


class AutoRequestPayload(BaseModel):
    """REST payload mirroring ``src.models.Request``."""

    uses: list[str] = Field(default_factory=lambda: ["gaming"], min_length=1)
    resolution: Optional[ResolutionOption] = "1080p"
    budget_lkr: int = Field(default=450000, gt=0)
    cpu_brand: Literal["any", "intel", "amd"] = "any"
    gpu_brand: Literal["any", "nvidia", "amd"] = "any"
    storage_mode: StorageMode = "ssd_only"
    ssd_size_gb: Optional[int] = Field(default=None, gt=0)
    hdd_size_gb: Optional[int] = Field(default=None, gt=0)
    style: Style = "best_performance"

    @field_validator("uses")
    @classmethod
    def _validate_uses(cls, v: list[str]) -> list[str]:
        invalid = [u for u in v if u not in config.USE_PROFILES]
        if invalid:
            raise ValueError(f"Unknown use(s): {invalid}. Expected keys from {list(config.USE_PROFILES)}.")
        # Deduplicate while preserving order
        seen: dict[str, None] = {}
        for u in v:
            seen.setdefault(u, None)
        return list(seen.keys())

    def to_request(self) -> Request:
        """Convert validated payload into an immutable ``src.models.Request``."""
        uses_tuple = tuple(self.uses)
        res = (self.resolution or "1080p") if "gaming" in uses_tuple else None
        return Request(
            uses=uses_tuple,
            resolution=res,  # type: ignore[arg-type]
            budget_lkr=int(self.budget_lkr),
            cpu_brand=self.cpu_brand,
            gpu_brand=self.gpu_brand,
            storage_mode=self.storage_mode,
            ssd_size_gb=self.ssd_size_gb,
            hdd_size_gb=self.hdd_size_gb if self.storage_mode == "ssd_hdd" else None,
            style=self.style,
        )


class AutoCompatiblePartsPayload(BaseModel):
    """Payload to query compatible replacement parts for one slot in one shop."""

    shop: ShopId
    storage_mode: StorageMode = "ssd_only"
    slot: Slot
    part_ids_by_slot: dict[str, str] = Field(default_factory=dict)


class AutoEditPayload(BaseModel):
    """Stateless payload to re-evaluate an edited Auto Build for one shop."""

    request: AutoRequestPayload
    shop: ShopId
    storage_mode: StorageMode = "ssd_only"
    part_ids_by_slot: dict[str, str] = Field(default_factory=dict)
    locked_slots: list[str] = Field(default_factory=list)
    other_shop_part_ids: Optional[dict[str, str]] = None
    choice_reason: Optional[str] = None


class AutoFixPayload(BaseModel):
    """Stateless payload to run ``recommender.fix_build`` with soft locks inside one shop."""

    request: AutoRequestPayload
    shop: ShopId
    storage_mode: StorageMode = "ssd_only"
    part_ids_by_slot: dict[str, str] = Field(default_factory=dict)
    edited_part_ids: dict[str, str] = Field(default_factory=dict)
    locked_slots: list[str] = Field(default_factory=list)


class SlotFilterControl(BaseModel):
    """Optional search, filter, and sort parameters for one Manual Build slot."""

    search_query: str = ""
    filters: dict[str, Any] = Field(default_factory=dict)
    sort_by: SortOption = "price_asc"


class ManualEvaluatePayload(BaseModel):
    """Payload for live Manual Build summary, R1-R13 validation, and per-slot filtering."""

    selections: dict[str, Optional[str]] = Field(default_factory=dict)
    smart_filter: bool = True
    slot: Optional[Slot] = None
    search_query: str = ""
    filters: dict[str, Any] = Field(default_factory=dict)
    sort_by: SortOption = "price_asc"
    per_slot_controls: Optional[dict[str, SlotFilterControl]] = None


class ManualComparePayload(BaseModel):
    """Payload to resolve and compare a Manual Build across Gamestreet & MSK Computers."""

    selections: dict[str, Optional[str]] = Field(default_factory=dict)
    overrides_by_shop: Optional[dict[ShopId, dict[str, str]]] = None
    use_case: Optional[str] = None
    resolution: Optional[ResolutionOption] = None

    @field_validator("use_case")
    @classmethod
    def _validate_use_case(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if v not in config.USE_PROFILES:
            raise ValueError(f"Unknown use_case {v!r}; expected one of {list(config.USE_PROFILES)}.")
        return v


class BudgetSensitivityPayload(BaseModel):
    """Payload for live diminishing-returns budget sensitivity analysis."""

    request: AutoRequestPayload
    max_points: int = Field(default=config.SENSITIVITY_CURVE_DEFAULT_POINTS, ge=3, le=15)


class ExportPayload(BaseModel):
    """Unified payload for CSV and ReportLab PDF exports (Auto Build or Manual Build)."""

    mode: Literal["auto", "manual"]
    shop: ShopId
    auto_state: Optional[AutoEditPayload] = None
    manual_state: Optional[ManualComparePayload] = None

    @model_validator(mode="after")
    def _validate_mode_payload(self) -> "ExportPayload":
        if self.mode == "auto" and self.auto_state is None:
            raise ValueError("auto_state is required when mode='auto'.")
        if self.mode == "manual" and self.manual_state is None:
            raise ValueError("manual_state is required when mode='manual'.")
        return self
