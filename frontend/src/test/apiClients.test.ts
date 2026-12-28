import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  AdminApiError,
  getAdminSnapshots,
  postAdminManualEntry,
  postAdminPublish,
  postAdminUploadSnapshot,
} from '../api/adminClient';
import { ApiError, getHealth, postAutoRecommend } from '../api/client';

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Public & Admin API clients', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('attaches X-Admin-Token on GET /api/admin/snapshots', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          active_snapshot_id: '2026-12-16_1',
          previous_snapshot_id: '2026-11-14_1',
          snapshots: [],
          history: [],
        },
        200,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const data = await getAdminSnapshots('secret-token-123');
    expect(data.active_snapshot_id).toBe('2026-12-16_1');
    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/admin/snapshots');
    expect((init.headers as Record<string, string>)['X-Admin-Token']).toBe('secret-token-123');
  });

  it('sends multipart/form-data on upload without overriding Content-Type', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          snapshot_id: '2026-12-24_1',
          job_id: 'job-001',
          stages: ['upload', 'validate', 'clean', 'link'],
        },
        200,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const fileA = new File(['dummy-a'], 'shop_a.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    const fileB = new File(['dummy-b'], 'shop_b.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });

    const res = await postAdminUploadSnapshot('tok-xyz', fileA, fileB, 'Dec refresh');
    expect(res.snapshot_id).toBe('2026-12-24_1');

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/admin/snapshots');
    expect(init.method).toBe('POST');
    expect(init.body).toBeInstanceOf(FormData);
    const fd = init.body as FormData;
    expect(fd.get('note')).toBe('Dec refresh');
    expect(fd.get('shop_a_file')).toBeInstanceOf(File);
    expect(fd.get('shop_b_file')).toBeInstanceOf(File);

    const headers = init.headers as Record<string, string>;
    expect(headers['X-Admin-Token']).toBe('tok-xyz');
    expect(headers['Content-Type']).toBeUndefined();
  });

  it('surfaces HTTP 503 (disabled), 401 (invalid token), and 409 (conflict) as AdminApiError', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'Admin mode is disabled.' }, 503))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Invalid admin token.' }, 401))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Publish gate has not passed.' }, 409));
    vi.stubGlobal('fetch', fetchMock);

    await expect(getAdminSnapshots('tok')).rejects.toMatchObject({
      name: 'AdminApiError',
      status: 503,
      detail: 'Admin mode is disabled.',
    });

    await expect(getAdminSnapshots('wrong')).rejects.toMatchObject({
      name: 'AdminApiError',
      status: 401,
      detail: 'Invalid admin token.',
    });

    await expect(postAdminPublish('tok', '2026-12-24_1', 'note')).rejects.toMatchObject({
      name: 'AdminApiError',
      status: 409,
      detail: 'Publish gate has not passed.',
    });
  });

  it('preserves structured HTTP 400 field_errors on AdminApiError', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          detail: {
            message: 'Manual entry validation failed.',
            field_errors: [
              {
                index: 0,
                product_name: 'AMD Ryzen 7 9700X',
                field: 'processor_power_w',
                error: 'Must be between 15 and 400 W.',
              },
            ],
          },
        },
        400,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    try {
      await postAdminManualEntry('tok', '2026-12-16_1', [
        {
          slot: 'cpu',
          product_name: 'AMD Ryzen 7 9700X',
          shops: 'shop_b',
          source_url: 'https://www.amd.com',
          date_verified: '2026-12-16',
          fields: { processor_power_w: 999 },
        },
      ]);
      expect.unreachable('Expected AdminApiError to be thrown');
    } catch (err) {
      expect(err).toBeInstanceOf(AdminApiError);
      const apiErr = err as AdminApiError;
      expect(apiErr.status).toBe(400);
      expect(apiErr.detail).toBe('Manual entry validation failed.');
      expect(apiErr.fieldErrors).toHaveLength(1);
      expect(apiErr.fieldErrors[0].field).toBe('processor_power_w');
    }
  });

  it('parses public client responses and throws typed ApiError on failures', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ status: 'ok', data_source: 'real', snapshot_id: '2026-12-16_1' }, 200),
      )
      .mockResolvedValueOnce(jsonResponse({ detail: 'Single-shop rule violation' }, 400));
    vi.stubGlobal('fetch', fetchMock);

    const health = await getHealth();
    expect(health.status).toBe('ok');

    await expect(
      postAutoRecommend({ uses: ['gaming'], resolution: '1080p', budget_lkr: 300000 }),
    ).rejects.toSatisfy((err: unknown) => err instanceof ApiError && err.status === 400);
  });
});
