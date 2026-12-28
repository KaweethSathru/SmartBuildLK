/**
 * Strict TypeScript contracts mirroring all 15 endpoints of the thin FastAPI bridge
 * (`api/schemas.py`, `api/serializers.py`, `api/main.py`).
 */

export type ShopId = 'shop_a' | 'shop_b';
export type Slot = 'cpu' | 'cooler' | 'motherboard' | 'ram' | 'ssd' | 'hdd' | 'gpu' | 'psu' | 'case';
export type StorageMode = 'ssd_only' | 'ssd_hdd';
export type BuildStyle = 'best_performance' | 'best_value';
export type ResolutionOption = '1080p' | '1440p' | '4K';
export type SortOption = 'price_asc' | 'price_desc' | 'name_asc';
export type RuleStatus = 'pass' | 'warning' | 'fail' | 'unverified';
export type PsuBand = 'green' | 'amber' | 'red' | 'fail';
export type BalanceLabel = 'balanced' | 'gpu_limits' | 'cpu_limits';
export type AvailabilityCode = 'both' | 'shop_a' | 'shop_b';
export type BuildMode = 'auto' | 'manual';
export type PriceLabel = 'good_deal' | 'fair' | 'overpriced';

export type MetricKey = 'cpu_gaming' | 'cpu_mt' | 'gpu_gaming' | 'gpu_compute';

export interface ShopDisplayNames {
  shop_a: string;
  shop_b: string;
}

export interface PriceDates {
  shop_a?: string;
  shop_b?: string;
}

// ---------------------------------------------------------------------------
// 1. Health & Metadata
// ---------------------------------------------------------------------------
export interface ImageCoverageSummary {
  total: number;
  custom: number;
  placeholder: number;
  coverage_pct: number;
  by_slot?: Record<string, { total: number; custom: number; placeholder: number }>;
}

export interface HealthResponse {
  status: string;
  data_source: 'real' | 'sample';
  snapshot_id?: string;
  shop_display_names: ShopDisplayNames;
  catalogue_counts: {
    shop_a: number;
    shop_b: number;
    unified_unique: number;
  };
  price_dates: PriceDates;
  image_coverage: ImageCoverageSummary;
}

export interface UseOption {
  key: string;
  label: string;
  gpu_required: boolean;
}

export interface KeyLabelOption<T extends string = string> {
  key: T;
  label: string;
}

export interface DataCoverageRow {
  shop: string;
  slot: Slot;
  listed: number;
  eligible: number;
  excluded: number;
  exclusion_reasons: string;
}

export interface MetricCoverageRow {
  shop: string;
  metric: MetricKey;
  category: 'cpu' | 'gpu';
  total: number;
  measured: number;
  modelled: number;
  estimated: number;
  proxy: number;
  missing: number;
}

export interface Ml3GateSummaryDto {
  metric: MetricKey;
  snapshot_id: string;
  chosen_model: string;
  n_train_all: number;
  gate_passed: boolean;
  gate_reasons: string[];
  newgen_r2: number | null;
  newgen_mae: number | null;
  newgen_mape: number | null;
  conformal_q: number | null;
  bootstrap_coverage_mean: number | null;
  estimated_rows: number;
}

export interface PriceModelGateSummaryDto {
  slot: Slot;
  snapshot_id: string;
  skipped: boolean;
  skip_reason: string | null;
  n_total: number;
  n_train: number;
  n_groups: number;
  chosen_model: string | null;
  gate_passed: boolean;
  gate_reasons: string[];
  baseline_mae: number | null;
  mae_mean: number | null;
  mae_gain_pct: number | null;
  mape_mean: number | null;
  mape_sd: number | null;
  medape_mean: number | null;
  log_r2_mean: number | null;
  conformal_q: number | null;
  approx_half_width_pct: number | null;
  empirical_coverage_pct: number | null;
  published_shop_rows: number;
  label_counts: Record<string, number>;
}

export interface MetaOptionsResponse {
  data_source: 'real' | 'sample';
  uses: UseOption[];
  resolutions: ResolutionOption[];
  storage_modes: KeyLabelOption<StorageMode>[];
  styles: KeyLabelOption<BuildStyle>[];
  catalogue_options: {
    cpu_brands: string[];
    gpu_brands: string[];
    ssd_sizes: number[];
    hdd_sizes: number[];
    gpu_required: boolean;
  };
  shop_display_names: ShopDisplayNames;
  price_dates: PriceDates;
  power_disclaimer: string;
  fair_price_disclaimer?: string;
  attributions: string[];
  help_texts: Record<string, string>;
  coverage: DataCoverageRow[];
  metric_coverage?: MetricCoverageRow[];
  ml3_gates?: Ml3GateSummaryDto[];
  price_model_gates?: PriceModelGateSummaryDto[];
}

// ---------------------------------------------------------------------------
// 2. Shared Serialised Entities (Part, Rule, Build, SolveResult, Recommendation)
// ---------------------------------------------------------------------------
export interface MetricDto {
  benchmark_key: string;
  score: number | null;
  type: 'measured' | 'modelled' | 'estimated' | 'proxy';
  percentile: number | null;
  tier: number | null;
  tier_label: string;
  est_low?: number | null;
  est_high?: number | null;
  est_model?: string | null;
}

export interface PartDto {
  part_id: string;
  slot: Slot;
  slot_label: string;
  shop: ShopId;
  shop_display: string;
  name: string;
  brand: string;
  price_lkr: number;
  price_date: string;
  budget_share_pct: number | null;
  specs: Record<string, unknown>;
  metrics: Record<string, MetricDto>;
  image_url: string;
  is_custom_image: boolean;
  fair_price_lkr?: number | null;
  fair_price_low_lkr?: number | null;
  fair_price_high_lkr?: number | null;
  price_gap_pct?: number | null;
  price_label?: PriceLabel | null;
}

export interface RuleResultDto {
  rule_id: string;
  status: RuleStatus;
  reason: string;
}

export interface BuildDto {
  shop: ShopId;
  shop_display: string;
  storage_mode: StorageMode;
  storage_mode_label: string;
  total_price_lkr: number;
  money_left_lkr: number | null;
  locked_slots: Slot[];
  parts: PartDto[];
  parts_by_slot: Partial<Record<Slot, PartDto>>;
}

export interface SolveResultDto {
  status: 'optimal' | 'feasible' | 'infeasible' | 'timeout';
  suitability: number | null;
  suitability_pct: number | null;
  blocking: string[];
  dropped_preferences: string[];
  changes: string[];
  build: BuildDto | null;
}

export interface PsuLoadDto {
  load_pct: number;
  band: PsuBand;
}

export interface BalanceDto {
  label: BalanceLabel;
  gap_pct_pts: number;
}

export interface ShopRecommendationDto extends SolveResultDto {
  shop: ShopId;
  shop_display: string;
  price_date: string;
  rules: RuleResultDto[];
  peak_w: number | null;
  psu_load: PsuLoadDto | null;
  recommended_psu_w: number | null;
  balance: BalanceDto | null;
  platform_balance_note: string;
  thermal_balance_note: string;
  chassis_balance_note: string;
  mandatory_footer: string;
}

export interface AutoRequestPayload {
  uses: string[];
  resolution?: ResolutionOption | null;
  budget_lkr: number;
  cpu_brand?: 'any' | 'intel' | 'amd';
  gpu_brand?: 'any' | 'nvidia' | 'amd';
  storage_mode?: StorageMode;
  ssd_size_gb?: number | null;
  hdd_size_gb?: number | null;
  style?: BuildStyle;
}

export interface RecommendationResponse {
  request: Required<AutoRequestPayload>;
  chosen_shop: ShopId | null;
  chosen_shop_display: string | null;
  choice_reason: string;
  results_by_shop: Partial<Record<ShopId, ShopRecommendationDto>>;
  explanations: string[];
  price_dates: PriceDates;
  mandatory_footer: string;
  attributions: string[];
  fallback_offer: SolveResultDto | null;
}

export interface BudgetListResponse {
  budget_list: number[];
  storage_mode_minimums: {
    ssd_only: number | null;
    ssd_hdd: number | null;
  };
}

export interface AutoCompatiblePartsPayload {
  shop: ShopId;
  storage_mode: StorageMode;
  slot: Slot;
  part_ids_by_slot: Partial<Record<Slot, string>>;
}

export interface CompatiblePartsResponse {
  shop: ShopId;
  shop_display: string;
  slot: Slot;
  slot_label: string;
  count: number;
  parts: PartDto[];
}

export interface AutoEditPayload {
  request: AutoRequestPayload;
  shop: ShopId;
  storage_mode: StorageMode;
  part_ids_by_slot: Partial<Record<Slot, string>>;
  locked_slots?: Slot[];
  other_shop_part_ids?: Partial<Record<Slot, string>> | null;
  choice_reason?: string | null;
}

export interface AutoFixPayload {
  request: AutoRequestPayload;
  shop: ShopId;
  storage_mode: StorageMode;
  part_ids_by_slot: Partial<Record<Slot, string>>;
  edited_part_ids: Partial<Record<Slot, string>>;
  locked_slots?: Slot[];
}

export interface AutoFixResponse {
  solve_result: SolveResultDto;
  recommendation: RecommendationResponse | null;
}

// ---------------------------------------------------------------------------
// 3. Manual Build Types
// ---------------------------------------------------------------------------
export interface UnifiedShopPriceRef {
  part_id: string;
  price_lkr: number;
  shop_display: string;
  fair_price_lkr?: number | null;
  fair_price_low_lkr?: number | null;
  fair_price_high_lkr?: number | null;
  price_gap_pct?: number | null;
  price_label?: PriceLabel | null;
}

export interface UnifiedPartOptionDto {
  key: string;
  slot: Slot;
  slot_label: string;
  name: string;
  brand: string;
  spec_summary: string;
  availability: AvailabilityCode;
  availability_label: string;
  price_min_lkr: number;
  price_max_lkr: number;
  display_label: string;
  image_url: string;
  is_custom_image: boolean;
  specs: Record<string, unknown>;
  fair_price_lkr?: number | null;
  fair_price_low_lkr?: number | null;
  fair_price_high_lkr?: number | null;
  price_gap_pct?: number | null;
  price_label?: PriceLabel | null;
  parts_by_shop: Partial<Record<ShopId, UnifiedShopPriceRef>>;
}

export interface ManualCatalogueResponse {
  slot_order: Slot[];
  slot_labels: Record<Slot, string>;
  total_unique_skus: number;
  availability_counts: {
    both: number;
    shop_a: number;
    shop_b: number;
  };
  shop_display_names: ShopDisplayNames;
  by_slot: Record<Slot, UnifiedPartOptionDto[]>;
  filter_options_by_slot: Record<Slot, Record<string, Array<string | number>>>;
}

export interface SlotFilterControl {
  search_query?: string;
  filters?: Record<string, string | number | null>;
  sort_by?: SortOption;
}

export interface ManualEvaluatePayload {
  selections: Partial<Record<Slot, string | null>>;
  smart_filter?: boolean;
  slot?: Slot | null;
  search_query?: string;
  filters?: Record<string, string | number | null>;
  sort_by?: SortOption;
  per_slot_controls?: Partial<Record<Slot, SlotFilterControl>> | null;
}

export interface PartialBuildSummaryDto {
  parts_chosen_count: number;
  estimated_total_min_lkr: number;
  estimated_total_max_lkr: number;
  estimated_power_w: number;
  suggested_psu_w: number;
}

export interface EvaluatedSlotDto {
  compatible_count: number;
  shown_count: number;
  pinned_current: boolean;
  filter_options: Record<string, Array<string | number>>;
  options: UnifiedPartOptionDto[];
}

export interface ManualEvaluateResponse {
  summary: PartialBuildSummaryDto;
  power_disclaimer: string;
  is_ready: boolean;
  missing_messages: string[];
  live_rules: RuleResultDto[];
  slots: Partial<Record<Slot, EvaluatedSlotDto>>;
}

export interface ManualComparePayload {
  selections: Partial<Record<Slot, string | null>>;
  overrides_by_shop?: Partial<Record<ShopId, Partial<Record<Slot, string>>>> | null;
  use_case?: string | null;
  resolution?: ResolutionOption | null;
}

export interface ShopSlotResolutionDto {
  slot: Slot;
  slot_label: string;
  requested_key: string;
  requested_name: string;
  status: 'exact' | 'substituted' | 'missing';
  reason: string;
  selected_part: PartDto | null;
  auto_substitute: PartDto | null;
  alternatives: PartDto[];
}

export interface ManualShopComparisonDto {
  shop: ShopId;
  shop_display: string;
  is_complete: boolean;
  exact_count: number;
  substituted_count: number;
  missing_count: number;
  total_price_lkr: number;
  price_date: string;
  slot_resolutions: ShopSlotResolutionDto[];
  rules: RuleResultDto[];
  peak_w: number | null;
  psu_load: PsuLoadDto | null;
  recommended_psu_w: number | null;
  suitability: number | null;
  suitability_pct: number | null;
  balance: BalanceDto | null;
  notes: string[];
  mandatory_footer: string;
}

export interface ManualComparisonResponse {
  selections: Partial<Record<Slot, string>>;
  use_case: string | null;
  resolution: ResolutionOption | null;
  cheaper_shop: ShopId | null;
  cheaper_shop_display: string | null;
  savings_lkr: number;
  summary_reason: string;
  by_shop: Record<ShopId, ManualShopComparisonDto>;
  attributions: string[];
}

// ---------------------------------------------------------------------------
// 4. Analytics (Pareto Frontier, Budget Sensitivity, Shop Prices)
// ---------------------------------------------------------------------------
export interface ParetoRowDto {
  name: string;
  brand: string;
  shop: ShopId;
  shop_display: string;
  price_lkr: number;
  score: number;
  percentile: number | null;
  tier: number | null;
  tier_label: string;
  is_pareto: boolean;
  trend_score: number | null;
  residual: number | null;
  z_score: number | null;
  value_label: 'Undervalued Gem' | 'Fair Value' | 'Overpriced Outlier';
}

export interface ParetoResponse {
  metric: MetricKey;
  category: 'cpu' | 'gpu';
  z_threshold: number;
  count: number;
  rows: ParetoRowDto[];
  top_gems: ParetoRowDto[];
}

export interface BudgetSensitivityPayload {
  request: AutoRequestPayload;
  max_points?: number;
}

export interface SensitivityPointDto {
  budget_lkr: number;
  total_price_lkr: number;
  suitability: number;
  suitability_pct: number;
  chosen_shop: ShopId;
  chosen_shop_display: string;
  marginal_gain_per_100k: number | null;
  cpu_name: string;
  gpu_name: string;
  ram_gb: number;
  ssd_gb: number;
  key_upgrade: string;
}

export interface SweetSpotDto {
  budget_lkr: number;
  total_price_lkr: number;
  suitability_pct: number;
  chosen_shop: ShopId;
  chosen_shop_display: string;
  reason: string;
}

export interface BudgetSensitivityResponse {
  current_budget_lkr: number;
  points: SensitivityPointDto[];
  sweet_spot: SweetSpotDto | null;
}

export interface ShopPriceComparisonRowDto {
  slot: Slot;
  slot_label: string;
  name: string;
  brand: string;
  price_a_lkr: number;
  price_b_lkr: number;
  diff_lkr: number;
  abs_pct_diff: number;
  cheaper_shop: 'shop_a' | 'shop_b' | 'identical';
  cheaper_shop_display: string;
  price_flag: boolean;
}

export interface ShopPricesResponse {
  shop_a_display: string;
  shop_b_display: string;
  flag_pct_threshold: number;
  count: number;
  rows: ShopPriceComparisonRowDto[];
}

export interface FairPricePointDto {
  part_id: string;
  shop: ShopId;
  shop_display: string;
  name: string;
  brand: string;
  price_lkr: number;
  fair_price_lkr: number;
  fair_price_low_lkr: number;
  fair_price_high_lkr: number;
  price_gap_pct: number;
  price_label: PriceLabel;
  model_id: string;
  price_date: string;
}

export interface FairPriceSlotSummaryDto {
  slot: Slot;
  slot_label: string;
  gate_passed: boolean;
  count: number;
}

export interface FairPricesResponse {
  slot: Slot;
  slot_label: string;
  gate_passed: boolean;
  gate: PriceModelGateSummaryDto | null;
  message: string | null;
  disclaimer: string;
  count: number;
  rows: FairPricePointDto[];
  available_slots: FairPriceSlotSummaryDto[];
}

// ---------------------------------------------------------------------------
// 5. Exports (CSV & ReportLab PDF)
// ---------------------------------------------------------------------------
export interface ExportPayload {
  mode: BuildMode;
  shop: ShopId;
  auto_state?: AutoEditPayload | null;
  manual_state?: ManualComparePayload | null;
}
