import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AdminApp from '../components/admin/AdminApp';
import { AdminSignIn } from '../components/admin/AdminSignIn';
import { PublishStep } from '../components/admin/PublishStep';
import { ReviewManualStep } from '../components/admin/ReviewManualStep';
import type { AdminSnapshotSummary, ReviewRowsResponse } from '../types/admin';

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Admin UI components', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  it('shows HTTP 503 disabled and HTTP 401 invalid-token errors in AdminSignIn', async () => {
    const user = userEvent.setup();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'Admin endpoints disabled.' }, 503))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Invalid admin token.' }, 401));
    vi.stubGlobal('fetch', fetchMock);

    render(<AdminSignIn onAuthenticated={vi.fn()} onBackToBuilder={vi.fn()} />);

    const input = screen.getByLabelText(/Admin Token/i);
    const submit = screen.getByRole('button', { name: /Sign In to Admin Workspace/i });

    await user.type(input, 'some-token');
    await user.click(submit);
    expect(await screen.findByText(/Admin mode is disabled on the backend \(HTTP 503\)/i)).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, 'bad-token');
    await user.click(submit);
    expect(await screen.findByText(/Invalid Admin Token \(HTTP 401\)/i)).toBeInTheDocument();
  });

  it('stores authenticated admin token strictly in sessionStorage and never in localStorage', async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/admin/snapshots')) {
        return Promise.resolve(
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
      }
      return Promise.resolve(
        jsonResponse({ status: 'ok', data_source: 'real', snapshot_id: '2026-12-16_1' }, 200),
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<AdminApp onBackToBuilder={vi.fn()} />);

    await user.type(screen.getByLabelText(/Admin Token/i), 'valid-admin-secret');
    await user.click(screen.getByRole('button', { name: /Sign In to Admin Workspace/i }));

    expect(await screen.findByText('SmartBuildLK Admin Console')).toBeInTheDocument();
    expect(window.sessionStorage.getItem('smartbuildlk_admin_token')).toBe('valid-admin-secret');
    expect(window.localStorage.length).toBe(0);
    expect(window.localStorage.getItem('smartbuildlk_admin_token')).toBeNull();
  });

  it('keeps Publish Snapshot Live strictly disabled when gate_passed is false and enables it when true', async () => {
    const user = userEvent.setup();
    const baseSummary: AdminSnapshotSummary = {
      snapshot_id: '2026-12-24_1',
      state: 'rebuilt',
      current_stage: 'diff',
      created_at: '2026-12-24T10:00:00Z',
      updated_at: '2026-12-24T10:05:00Z',
      published_at: null,
      note: 'Test snapshot',
      is_active: false,
      is_previous: false,
      gate_passed: false,
    };

    const { rerender } = render(
      <PublishStep
        token="tok"
        snapshotId="2026-12-24_1"
        summary={baseSummary}
        status={null}
        diff={null}
        jobRunning={false}
        onPublished={vi.fn()}
        onAuthError={vi.fn()}
      />,
    );

    expect(screen.getByText('Publish Gate NOT PASSED')).toBeInTheDocument();
    const publishBtn = screen.getByRole('button', { name: /Publish Snapshot Live/i });
    expect(publishBtn).toBeDisabled();

    rerender(
      <PublishStep
        token="tok"
        snapshotId="2026-12-24_1"
        summary={{ ...baseSummary, gate_passed: true }}
        status={null}
        diff={null}
        jobRunning={false}
        onPublished={vi.fn()}
        onAuthError={vi.fn()}
      />,
    );

    expect(screen.getByText('Publish Gate PASSED')).toBeInTheDocument();
    const enabledBtn = screen.getByRole('button', { name: /Publish Snapshot Live/i });
    expect(enabledBtn).toBeEnabled();

    await user.click(enabledBtn);
    expect(screen.getByText('Confirm Live Snapshot Publish')).toBeInTheDocument();
  });

  it('renders ReviewManualStep decision controls and saves admin review decisions', async () => {
    const user = userEvent.setup();

    const reviewPayload: ReviewRowsResponse = {
      snapshot_id: '2026-12-16_1',
      total: 1,
      page: 1,
      page_size: 30,
      summary: {
        total_rows: 557,
        by_suggested_decision: { exact_carry_over: 556, review: 1 },
        decided_by_admin: 0,
      },
      auto_accept_spot_check: [],
      rows: [
        {
          row_id: 'shop_b:0017',
          task: 'B1',
          shop: 'shop_b',
          slot: 'cpu',
          new_product_name: 'AMD Ryzen 7 9700X',
          brand: 'AMD',
          suggested_decision: 'review',
          veto_reason: null,
          candidates: [
            {
              rank: 1,
              candidate_id: 'shop_a:cpu:0017',
              candidate_name: 'AMD RYZEN 7 7700X',
              p: 0.0,
              similarity: 96.7,
              veto_reason: null,
            },
          ],
          admin_decision: null,
          admin_candidate_id: null,
          decided_at: null,
        },
      ],
    };

    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/review') && init?.method === 'POST') {
        return Promise.resolve(jsonResponse({ saved_count: 1, total_decided: 1 }, 200));
      }
      if (url.includes('/review')) {
        return Promise.resolve(jsonResponse(reviewPayload, 200));
      }
      if (url.includes('/manual-entry')) {
        return Promise.resolve(
          jsonResponse({ snapshot_id: '2026-12-16_1', remaining: 1, items: [] }, 200),
        );
      }
      return Promise.resolve(jsonResponse({}, 200));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <ReviewManualStep
        token="tok"
        snapshotId="2026-12-16_1"
        onNextStep={vi.fn()}
        onAuthError={vi.fn()}
      />,
    );

    expect(await screen.findByText('AMD Ryzen 7 9700X')).toBeInTheDocument();
    expect(screen.getByText(/AMD RYZEN 7 7700X/)).toBeInTheDocument();

    const saveBtn = screen.getByRole('button', { name: /Save 0 Decision/i });
    expect(saveBtn).toBeDisabled();

    await user.click(screen.getByRole('button', { name: /New Product/i }));
    const activeSaveBtn = screen.getByRole('button', { name: /Save 1 Decision/i });
    expect(activeSaveBtn).toBeEnabled();

    await user.click(activeSaveBtn);
    await waitFor(() => {
      expect(screen.getByText(/Saved 1 review decision/i)).toBeInTheDocument();
    });
  });
});
