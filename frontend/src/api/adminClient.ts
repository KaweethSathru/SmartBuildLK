/**
 * Typed fetch client for all 13 Admin Data Refresh endpoints (`/api/admin/*`).
 *
 * Attaches `X-Admin-Token` per request (stored only in sessionStorage by AdminApp,
 * never hardcoded or placed in localStorage) and preserves structured HTTP 400
 * `field_errors` alongside HTTP 401 / 409 / 503 status codes.
 */

import type {
  AdminFieldError,
  CreateSnapshotResponse,
  DiffReportResponse,
  ManualEntryQueueResponse,
  ManualEntrySubmitItem,
  PublishResponse,
  RebuildResponse,
  ReviewDecisionInput,
  ReviewRowsResponse,
  RollbackResponse,
  SaveManualEntriesResponse,
  SaveReviewResponse,
  SnapshotModelsResponse,
  SnapshotsListResponse,
  SnapshotStatusResponse,
  ValidationReportResponse,
} from '../types/admin';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export class AdminApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly fieldErrors: AdminFieldError[];

  constructor(status: number, detail: string, fieldErrors: AdminFieldError[] = []) {
    super(detail || `Admin request failed with HTTP ${status}`);
    this.name = 'AdminApiError';
    this.status = status;
    this.detail = detail;
    this.fieldErrors = fieldErrors;
  }
}

function buildAdminUrl(path: string, params?: URLSearchParams): string {
  const qs = params && params.toString() ? `?${params.toString()}` : '';
  return `${API_BASE}${path}${qs}`;
}

async function parseAdminError(resp: Response): Promise<AdminApiError> {
  try {
    const data = await resp.json();
    const detail = data?.detail;
    if (typeof detail === 'string') {
      return new AdminApiError(resp.status, detail);
    }
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      const msg = typeof detail.message === 'string' ? detail.message : JSON.stringify(detail);
      const fieldErrors: AdminFieldError[] = Array.isArray(detail.field_errors)
        ? detail.field_errors
        : [];
      return new AdminApiError(resp.status, msg, fieldErrors);
    }
    if (Array.isArray(detail)) {
      const msg = detail
        .map((item: { msg?: string }) => item?.msg || JSON.stringify(item))
        .join('; ');
      return new AdminApiError(resp.status, msg);
    }
    return new AdminApiError(resp.status, JSON.stringify(data));
  } catch {
    return new AdminApiError(resp.status, resp.statusText || `HTTP ${resp.status}`);
  }
}

async function adminRequest<T>(
  token: string,
  path: string,
  init?: RequestInit,
  params?: URLSearchParams,
): Promise<T> {
  const isFormData = typeof FormData !== 'undefined' && init?.body instanceof FormData;
  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-Admin-Token': token,
  };
  if (init?.body && !isFormData) {
    headers['Content-Type'] = 'application/json';
  }

  const resp = await fetch(buildAdminUrl(path, params), {
    ...init,
    headers: {
      ...headers,
      ...(init?.headers as Record<string, string> | undefined),
    },
  });

  if (!resp.ok) {
    throw await parseAdminError(resp);
  }
  return (await resp.json()) as T;
}

// 1. GET /api/admin/snapshots
export function getAdminSnapshots(token: string): Promise<SnapshotsListResponse> {
  return adminRequest<SnapshotsListResponse>(token, '/api/admin/snapshots');
}

// 2. POST /api/admin/snapshots (multipart)
export function postAdminUploadSnapshot(
  token: string,
  shopAFile: File,
  shopBFile: File,
  note: string,
): Promise<CreateSnapshotResponse> {
  const fd = new FormData();
  fd.append('shop_a_file', shopAFile);
  fd.append('shop_b_file', shopBFile);
  fd.append('note', note);
  return adminRequest<CreateSnapshotResponse>(token, '/api/admin/snapshots', {
    method: 'POST',
    body: fd,
  });
}

// 3. GET /api/admin/snapshots/{id}/status
export function getAdminSnapshotStatus(
  token: string,
  snapshotId: string,
): Promise<SnapshotStatusResponse> {
  return adminRequest<SnapshotStatusResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/status`,
  );
}

// 4. GET /api/admin/snapshots/{id}/validation
export function getAdminValidation(
  token: string,
  snapshotId: string,
): Promise<ValidationReportResponse> {
  return adminRequest<ValidationReportResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/validation`,
  );
}

// 5. GET /api/admin/snapshots/{id}/review
export function getAdminReview(
  token: string,
  snapshotId: string,
  opts?: { slot?: string; decision?: string; page?: number; pageSize?: number },
): Promise<ReviewRowsResponse> {
  const params = new URLSearchParams();
  if (opts?.slot) params.set('slot', opts.slot);
  if (opts?.decision) params.set('decision', opts.decision);
  if (opts?.page) params.set('page', String(opts.page));
  if (opts?.pageSize) params.set('page_size', String(opts.pageSize));
  return adminRequest<ReviewRowsResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/review`,
    undefined,
    params,
  );
}

// 6. POST /api/admin/snapshots/{id}/review
export function postAdminReview(
  token: string,
  snapshotId: string,
  decisions: ReviewDecisionInput[],
): Promise<SaveReviewResponse> {
  return adminRequest<SaveReviewResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/review`,
    {
      method: 'POST',
      body: JSON.stringify({ decisions }),
    },
  );
}

// 7. GET /api/admin/snapshots/{id}/manual-entry
export function getAdminManualEntry(
  token: string,
  snapshotId: string,
): Promise<ManualEntryQueueResponse> {
  return adminRequest<ManualEntryQueueResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/manual-entry`,
  );
}

// 8. POST /api/admin/snapshots/{id}/manual-entry
export function postAdminManualEntry(
  token: string,
  snapshotId: string,
  entries: ManualEntrySubmitItem[],
): Promise<SaveManualEntriesResponse> {
  return adminRequest<SaveManualEntriesResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/manual-entry`,
    {
      method: 'POST',
      body: JSON.stringify({ entries }),
    },
  );
}

// 9. POST /api/admin/snapshots/{id}/rebuild
export function postAdminRebuild(
  token: string,
  snapshotId: string,
  retrainMatchModel: boolean = false,
): Promise<RebuildResponse> {
  return adminRequest<RebuildResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/rebuild`,
    {
      method: 'POST',
      body: JSON.stringify({ retrain_match_model: retrainMatchModel }),
    },
  );
}

// 10. GET /api/admin/snapshots/{id}/diff
export function getAdminDiff(token: string, snapshotId: string): Promise<DiffReportResponse> {
  return adminRequest<DiffReportResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/diff`,
  );
}

// 11. POST /api/admin/snapshots/{id}/publish
export function postAdminPublish(
  token: string,
  snapshotId: string,
  note: string = '',
): Promise<PublishResponse> {
  return adminRequest<PublishResponse>(
    token,
    `/api/admin/snapshots/${encodeURIComponent(snapshotId)}/publish`,
    {
      method: 'POST',
      body: JSON.stringify({ note }),
    },
  );
}

// 12. POST /api/admin/rollback
export function postAdminRollback(token: string, note: string = ''): Promise<RollbackResponse> {
  return adminRequest<RollbackResponse>(token, '/api/admin/rollback', {
    method: 'POST',
    body: JSON.stringify({ note }),
  });
}

// 13. GET /api/admin/models/{id}
export function getAdminModels(
  token: string,
  snapshotId: string,
): Promise<SnapshotModelsResponse> {
  return adminRequest<SnapshotModelsResponse>(
    token,
    `/api/admin/models/${encodeURIComponent(snapshotId)}`,
  );
}
