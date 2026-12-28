/**
 * Strict TypeScript DTOs mirroring all 13 Admin Data Refresh endpoints
 * in `api/admin.py` and `src/refresh_jobs.py` (v3.6 Section 25.11).
 */

import type { ShopId, Slot } from './api';

export type PipelineStageName =
  | 'upload'
  | 'validate'
  | 'clean'
  | 'link'
  | 'review'
  | 'build_catalogues'
  | 'ml3_apply'
  | 'reference_set'
  | 'tiers'
  | 'price_model'
  | 'match_model_retrain'
  | 'harness'
  | 'diff';

export const PIPELINE_STAGE_ORDER: readonly PipelineStageName[] = [
  'upload',
  'validate',
  'clean',
  'link',
  'review',
  'build_catalogues',
  'ml3_apply',
  'reference_set',
  'tiers',
  'price_model',
  'match_model_retrain',
  'harness',
  'diff',
] as const;

export const PIPELINE_STAGE_LABELS: Record<PipelineStageName, string> = {
  upload: '1. Upload',
  validate: '2. Validate',
  clean: '3. Clean',
  link: '4. Link (Model B)',
  review: '5. Review',
  build_catalogues: '6. Build Catalogues',
  ml3_apply: '7. ML-3 Apply',
  reference_set: '8. Reference Set',
  tiers: '9. Tiers',
  price_model: '10. Fair Price (Model A)',
  match_model_retrain: '11. Model B Sync/Retrain',
  harness: '12. Publish Gate',
  diff: '13. Diff Report',
};

export interface AdminFieldError {
  index?: number;
  field: string;
  message: string;
}

export interface ActiveJobLock {
  job_id: string;
  snapshot_id: string;
  stages: string[];
  pid: number;
  started_at: string;
}

export interface AdminSnapshotSummary {
  snapshot_id: string;
  state: string;
  current_stage: string | null;
  created_at: string | null;
  updated_at: string | null;
  published_at: string | null;
  note: string;
  is_active: boolean;
  is_previous: boolean;
  gate_passed: boolean;
}

export interface SnapshotHistoryEntry {
  timestamp: string;
  action: string;
  snapshot_id: string;
  previous: string;
  note: string;
}

export interface SnapshotsListResponse {
  active_snapshot_id: string;
  previous_snapshot_id: string | null;
  published_at: string | null;
  active_job: ActiveJobLock | null;
  snapshots: AdminSnapshotSummary[];
  history: SnapshotHistoryEntry[];
}

export interface StageStateInfo {
  state: string;
  started_at?: string;
  finished_at?: string;
  updated_at?: string;
  message?: string;
  decided_rows?: number;
}

export interface SnapshotStatusResponse {
  snapshot_id: string;
  state: string;
  current_stage?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  note?: string;
  job_id?: string | null;
  job_running?: boolean;
  active_lock?: ActiveJobLock | null;
  log_available?: boolean;
  published?: boolean;
  published_at?: string | null;
  files?: Record<
    string,
    {
      original_filename?: string;
      stored_path?: string;
      bytes?: number;
      sha256?: string;
    }
  >;
  stages: Record<string, StageStateInfo>;
  errors?: Array<{ timestamp?: string; stage?: string; message: string }>;
}

export interface CreateSnapshotResponse {
  snapshot_id: string;
  job_id: string;
  stages: string[];
  status: SnapshotStatusResponse;
}

export interface ValidationIssue {
  shop: string;
  check: string;
  row: number | null;
  message: string;
}

export interface ValidationReportResponse {
  snapshot_id: string;
  valid: boolean;
  blocking_error_count: number;
  warning_count: number;
  shop_dates: Partial<Record<ShopId, string | null>>;
  shop_row_counts: Partial<Record<ShopId, number>>;
  blocking_errors: ValidationIssue[];
  warnings: ValidationIssue[];
}

export interface ReviewCandidateDto {
  rank: number;
  candidate_id: string;
  candidate_name: string;
  p: number | null;
  similarity: number | null;
  veto_reason: string | null;
}

export interface ReviewRowDto {
  row_id: string;
  task: string;
  shop: string;
  slot: string;
  new_product_name: string;
  brand: string;
  suggested_decision: string;
  veto_reason: string | null;
  candidates: ReviewCandidateDto[];
  admin_decision: 'accept' | 'new_product' | 'skip' | null;
  admin_candidate_id: string | null;
  decided_at: string | null;
}

export interface ReviewRowsResponse {
  snapshot_id: string;
  total: number;
  page: number;
  page_size: number;
  summary: {
    total_rows?: number;
    by_suggested_decision?: Record<string, number>;
    decided_by_admin?: number;
  };
  rows: ReviewRowDto[];
  auto_accept_spot_check: ReviewRowDto[];
}

export interface ReviewDecisionInput {
  row_id: string;
  decision: 'accept' | 'new_product' | 'skip';
  candidate_id?: string | null;
}

export interface SaveReviewResponse {
  snapshot_id: string;
  saved_count: number;
  total_decided: number;
}

export interface ManualEntryQueueItem {
  slot: string;
  product_name: string;
  brand: string;
  shops: string;
  row_id: string;
  missing_fields: string[];
  required_meta: string[];
  completed: boolean;
}

export interface ManualEntryQueueResponse {
  snapshot_id: string;
  total: number;
  completed: number;
  remaining: number;
  progress_text: string;
  items: ManualEntryQueueItem[];
}

export interface ManualEntrySubmitItem {
  slot: string;
  product_name: string;
  part_id?: string;
  shops?: string;
  shop?: string;
  source_url: string;
  date_verified: string;
  fields: Record<string, string | number | boolean | null>;
}

export interface SaveManualEntriesResponse {
  snapshot_id: string;
  appended: number;
  skipped_existing_verified: number;
  queue: ManualEntryQueueResponse;
}

export interface RebuildResponse {
  snapshot_id: string;
  job_id: string;
  stages: string[];
  status: SnapshotStatusResponse;
}

export interface DiffSlotSkuChange {
  added: number;
  removed: number;
  price_changed: number;
  median_pct_change: number;
  max_abs_pct_change: number;
}

export interface DiffShopSkuChange {
  old_total: number;
  new_total: number;
  added: number;
  removed: number;
  price_changed: number;
  median_pct_change: number;
  max_abs_pct_change: number;
  by_slot: Record<string, DiffSlotSkuChange>;
}

export interface DiffEligibilityChange {
  old_eligible: number;
  new_eligible: number;
  delta: number;
}

export interface DiffTierShift {
  shared_products: number;
  tier_changed_count: number;
  median_abs_pct_change: number;
  max_abs_pct_change: number;
}

export interface DiffModelASlot {
  old_gate_passed: boolean;
  old_mape: number | null;
  new_gate_passed: boolean;
  new_mape: number | null;
}

export interface DiffBenchmarkBuild {
  scenario_id: string;
  use: string;
  resolution: string | null;
  budget_lkr: number;
  old_shop: ShopId | null;
  new_shop: ShopId | null;
  old_total_lkr: number | null;
  new_total_lkr: number | null;
  total_delta_lkr: number | null;
  old_suitability: number | null;
  new_suitability: number | null;
  suitability_delta: number | null;
  changed_parts: Array<{ slot: string; old_part: string | null; new_part: string | null }>;
  changed_count: number;
}

export interface DiffReportResponse {
  snapshot_id: string;
  compared_against: string;
  generated_at: string;
  sku_changes: Partial<Record<ShopId, DiffShopSkuChange>>;
  eligibility_changes: Record<string, DiffEligibilityChange>;
  tier_shifts: Record<string, DiffTierShift>;
  model_a_diff: Record<string, DiffModelASlot>;
  benchmark_build_diffs: DiffBenchmarkBuild[];
}

export interface PublishResponse {
  snapshot_id: string;
  previous: string | null;
  published_at: string;
  pruned_snapshots: string[];
  reloaded: boolean;
}

export interface RollbackResponse {
  active_snapshot_id: string;
  reloaded: boolean;
}

export interface Ml3MetricsJson {
  metric?: string;
  snapshot_id?: string;
  n_train_all?: number;
  chosen_model?: string;
  candidates?: Record<
    string,
    {
      random?: { r2?: number; mae?: number; mape?: number };
      newgen?: { r2?: number; mae?: number; mape?: number };
    }
  >;
  gate?: {
    passed?: boolean;
    min_newgen_r2?: number;
    max_newgen_mape?: number;
    reasons?: string[];
  };
  interval?: {
    target_coverage?: number;
    calibration_n?: number;
    conformal_q?: number;
    in_cal_coverage?: number;
    bootstrap_coverage_mean?: number;
  };
  application?: {
    estimated_rows?: number;
    unique_estimated_keys?: number;
    missing_feature_rows?: number;
    measured_tier_changes?: number;
  };
}

export interface PriceModelSlotMetricsJson {
  slot?: string;
  skipped?: boolean;
  skip_reason?: string | null;
  n_total?: number;
  n_train?: number;
  n_groups?: number;
  chosen_model?: string | null;
  mae_gain_pct?: number | null;
  gate?: { passed?: boolean; reasons?: string[] };
  candidates?: Record<
    string,
    {
      mae_mean?: number;
      mape_mean?: number;
      mape_sd?: number;
      log_r2_mean?: number;
    }
  >;
  interval?: {
    empirical_coverage_pct?: number;
    approx_half_width_pct?: number;
  };
  published_shop_rows?: number;
}

export interface PriceModelMetricsJson {
  snapshot_id?: string;
  passing_slots?: Slot[];
  failing_slots?: Slot[];
  skipped_slots?: Slot[];
  slots?: Record<string, PriceModelSlotMetricsJson>;
}

export interface MatchModelCandidateMetrics {
  auto_accept_enabled?: boolean;
  auto_accept_threshold?: number | null;
  overall?: {
    n_pairs?: number;
    n_queries?: number;
    pr_auc?: number;
    top1_hits?: number;
    top1_accuracy?: number;
    precision?: number;
    recall?: number;
    f1?: number;
    auto_accept_count?: number;
    auto_accept_rate?: number;
    false_auto_accept_veto_margin?: number;
  };
}

export interface MatchModelMetricsJson {
  snapshot_id?: string;
  copied_from_snapshot?: string | null;
  chosen_model?: string;
  auto_accept_enabled?: boolean;
  auto_accept_threshold?: number | null;
  candidates?: Record<string, MatchModelCandidateMetrics>;
  training_pairs?: {
    total_pairs?: number;
    total_queries?: number;
    b1_queries?: number;
    b2_queries?: number;
    b1_recall_at_k?: number;
    b2_recall_at_k?: number;
  };
}

export interface SnapshotModelsResponse {
  snapshot_id: string;
  ml3: {
    cpu_mt: Ml3MetricsJson | null;
    gpu_compute: Ml3MetricsJson | null;
  };
  price_model: PriceModelMetricsJson | null;
  match_model: MatchModelMetricsJson | null;
  weight_learning: Record<string, unknown> | null;
}
