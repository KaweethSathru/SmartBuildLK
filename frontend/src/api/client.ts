/**
 * Typed fetch client for the SmartBuildLK thin FastAPI REST bridge (`api/main.py`).
 *
 * Uses relative `/api/...` URLs by default so Vite's dev proxy forwards requests cleanly
 * to `http://127.0.0.1:8000` (overridable via `VITE_API_BASE_URL` for standalone hosting).
 */

import type {
  AutoCompatiblePartsPayload,
  AutoEditPayload,
  AutoFixPayload,
  AutoFixResponse,
  AutoRequestPayload,
  BudgetListResponse,
  BudgetSensitivityPayload,
  BudgetSensitivityResponse,
  CompatiblePartsResponse,
  ExportPayload,
  FairPricesResponse,
  HealthResponse,
  ManualCatalogueResponse,
  ManualComparePayload,
  ManualComparisonResponse,
  ManualEvaluatePayload,
  ManualEvaluateResponse,
  MetaOptionsResponse,
  MetricKey,
  ParetoResponse,
  RecommendationResponse,
  ResolutionOption,
  ShopPricesResponse,
  Slot,
  StorageMode,
} from '../types/api';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail || `Request failed with HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function buildUrl(path: string, params?: URLSearchParams): string {
  const qs = params && params.toString() ? `?${params.toString()}` : '';
  return `${API_BASE}${path}${qs}`;
}

async function parseErrorDetail(resp: Response): Promise<string> {
  try {
    const data = await resp.json();
    if (typeof data?.detail === 'string') return data.detail;
    if (Array.isArray(data?.detail)) {
      return data.detail
        .map((item: { msg?: string; loc?: string[] }) => item?.msg || JSON.stringify(item))
        .join('; ');
    }
    return JSON.stringify(data);
  } catch {
    return resp.statusText || `HTTP ${resp.status}`;
  }
}

async function requestJson<T>(path: string, init?: RequestInit, params?: URLSearchParams): Promise<T> {
  const resp = await fetch(buildUrl(path, params), {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init?.headers ?? {}),
    },
  });

  if (!resp.ok) {
    const detail = await parseErrorDetail(resp);
    throw new ApiError(resp.status, detail);
  }
  return (await resp.json()) as T;
}

/** Resolve any backend image URL (`/assets/...` or `https://...`) for `<img src>`. */
export function resolveAssetUrl(imageUrl: string): string {
  if (/^https?:\/\//i.test(imageUrl)) return imageUrl;
  return `${API_BASE}${imageUrl.startsWith('/') ? imageUrl : `/${imageUrl}`}`;
}

// ---------------------------------------------------------------------------
// 1. Health & Metadata
// ---------------------------------------------------------------------------
export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>('/api/health');
}

export function getMetaOptions(opts?: {
  uses?: string[];
  resolution?: ResolutionOption | null;
  storageMode?: StorageMode;
}): Promise<MetaOptionsResponse> {
  const params = new URLSearchParams();
  if (opts?.uses?.length) {
    for (const u of opts.uses) params.append('uses', u);
  }
  if (opts?.resolution) params.set('resolution', opts.resolution);
  if (opts?.storageMode) params.set('storage_mode', opts.storageMode);
  return requestJson<MetaOptionsResponse>('/api/meta/options', undefined, params);
}

// ---------------------------------------------------------------------------
// 2. Auto Build Endpoints
// ---------------------------------------------------------------------------
export function postAutoBudgetList(payload: AutoRequestPayload): Promise<BudgetListResponse> {
  return requestJson<BudgetListResponse>('/api/auto/budget-list', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function postAutoRecommend(payload: AutoRequestPayload): Promise<RecommendationResponse> {
  return requestJson<RecommendationResponse>('/api/auto/recommend', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function postAutoCompatibleParts(payload: AutoCompatiblePartsPayload): Promise<CompatiblePartsResponse> {
  return requestJson<CompatiblePartsResponse>('/api/auto/compatible-parts', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function postAutoEditBuild(payload: AutoEditPayload): Promise<RecommendationResponse> {
  return requestJson<RecommendationResponse>('/api/auto/edit-build', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function postAutoFixBuild(payload: AutoFixPayload): Promise<AutoFixResponse> {
  return requestJson<AutoFixResponse>('/api/auto/fix-build', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function postAutoWhatIf(payload: AutoRequestPayload): Promise<RecommendationResponse> {
  return requestJson<RecommendationResponse>('/api/auto/what-if', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// 3. Manual Build Endpoints
// ---------------------------------------------------------------------------
export function getManualCatalogue(): Promise<ManualCatalogueResponse> {
  return requestJson<ManualCatalogueResponse>('/api/manual/catalogue');
}

export function postManualEvaluate(payload: ManualEvaluatePayload): Promise<ManualEvaluateResponse> {
  return requestJson<ManualEvaluateResponse>('/api/manual/evaluate', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function postManualCompare(payload: ManualComparePayload): Promise<ManualComparisonResponse> {
  return requestJson<ManualComparisonResponse>('/api/manual/compare', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// 4. Analytics Endpoints
// ---------------------------------------------------------------------------
export function getAnalyticsPareto(metric: MetricKey): Promise<ParetoResponse> {
  const params = new URLSearchParams({ metric });
  return requestJson<ParetoResponse>('/api/analytics/pareto', undefined, params);
}

export function postAnalyticsBudgetSensitivity(
  payload: BudgetSensitivityPayload,
): Promise<BudgetSensitivityResponse> {
  return requestJson<BudgetSensitivityResponse>('/api/analytics/budget-sensitivity', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getAnalyticsShopPrices(): Promise<ShopPricesResponse> {
  return requestJson<ShopPricesResponse>('/api/analytics/shop-prices');
}

export function getAnalyticsFairPrices(slot: Slot): Promise<FairPricesResponse> {
  const params = new URLSearchParams({ slot });
  return requestJson<FairPricesResponse>('/api/analytics/fair-prices', undefined, params);
}

// ---------------------------------------------------------------------------
// 5. Export Binary Download Helper (CSV & PDF)
// ---------------------------------------------------------------------------
export async function downloadExportBlob(format: 'csv' | 'pdf', payload: ExportPayload): Promise<string> {
  const path = format === 'csv' ? '/api/export/csv' : '/api/export/pdf';
  const resp = await fetch(buildUrl(path), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!resp.ok) {
    const detail = await parseErrorDetail(resp);
    throw new ApiError(resp.status, detail);
  }

  const blob = await resp.blob();
  const disposition = resp.headers.get('content-disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] || `smartbuildlk_${payload.mode}_${payload.shop}.${format}`;

  const objectUrl = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
  return filename;
}
