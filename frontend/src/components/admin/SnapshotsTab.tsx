import { useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  History,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  ShieldX,
} from 'lucide-react';
import { AdminApiError, postAdminRollback } from '../../api/adminClient';
import type { AdminSnapshotSummary, SnapshotsListResponse } from '../../types/admin';
import type { HealthResponse } from '../../types/api';

interface SnapshotsTabProps {
  token: string;
  data: SnapshotsListResponse | null;
  health: HealthResponse | null;
  loading: boolean;
  onRefresh: () => Promise<void>;
  onOpenInPipeline: (snapshotId: string) => void;
  onStartNewRefresh: () => void;
  onAuthError: (err: AdminApiError) => void;
}

function fmtDate(iso?: string | null): string {
  if (!iso) return '—';
  return iso.replace('T', ' ').replace('Z', ' UTC');
}

function stateBadgeClass(state: string): string {
  switch (state) {
    case 'published':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    case 'ready_to_publish':
      return 'bg-blue-50 text-blue-700 border-blue-200';
    case 'running':
      return 'bg-indigo-50 text-indigo-700 border-indigo-200';
    case 'waiting_review':
      return 'bg-amber-50 text-amber-800 border-amber-200';
    case 'validation_failed':
    case 'failed':
      return 'bg-rose-50 text-rose-700 border-rose-200';
    default:
      return 'bg-slate-100 text-slate-700 border-slate-200';
  }
}

export function SnapshotsTab({
  token,
  data,
  health,
  loading,
  onRefresh,
  onOpenInPipeline,
  onStartNewRefresh,
  onAuthError,
}: SnapshotsTabProps) {
  const [confirmRollback, setConfirmRollback] = useState(false);
  const [rollbackNote, setRollbackNote] = useState('');
  const [rollingBack, setRollingBack] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [bannerSuccess, setBannerSuccess] = useState<string | null>(null);

  const activeId = data?.active_snapshot_id ?? health?.snapshot_id ?? '—';
  const previousId = data?.previous_snapshot_id ?? null;
  const snapshots: AdminSnapshotSummary[] = data?.snapshots ?? [];
  const history = [...(data?.history ?? [])].reverse();
  const isJobActive = Boolean(data?.active_job);

  const handleConfirmRollback = async () => {
    setRollingBack(true);
    setBannerError(null);
    setBannerSuccess(null);
    try {
      const res = await postAdminRollback(token, rollbackNote.trim());
      setConfirmRollback(false);
      setRollbackNote('');
      setBannerSuccess(
        `Rolled back cleanly to snapshot ${res.active_snapshot_id}. Live API cache reloaded.`,
      );
      await onRefresh();
    } catch (err) {
      if (err instanceof AdminApiError) {
        if (err.status === 401 || err.status === 503) {
          onAuthError(err);
          return;
        }
        setBannerError(`HTTP ${err.status}: ${err.detail}`);
      } else if (err instanceof Error) {
        setBannerError(err.message);
      }
    } finally {
      setRollingBack(false);
    }
  };

  return (
    <div className="space-y-6">
      {bannerError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <span className="font-semibold">Error:</span> {bannerError}
        </div>
      )}
      {bannerSuccess && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{bannerSuccess}</span>
        </div>
      )}

      {/* Top Live Status Strip */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Live Active Snapshot
            </span>
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
              <CheckCircle2 className="h-3 w-3" />
              Active
            </span>
          </div>
          <div className="mt-2 font-mono-num text-xl font-bold text-slate-900">{activeId}</div>
          <p className="mt-1 text-xs text-slate-500">
            Verified via <code className="font-mono-num">/api/health</code>:{' '}
            <span className="font-mono-num font-medium text-slate-700">
              {health?.snapshot_id ?? '—'}
            </span>
          </p>
          {health?.price_dates && (
            <p className="mt-0.5 text-[11px] text-slate-500">
              Shop prices:{' '}
              <span className="font-mono-num">
                {health.price_dates.shop_a ?? '—'} / {health.price_dates.shop_b ?? '—'}
              </span>
            </p>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Previous Snapshot (Rollback Target)
            </span>
            <RotateCcw className="h-4 w-4 text-slate-400" />
          </div>
          <div className="mt-2 font-mono-num text-xl font-bold text-slate-900">
            {previousId ?? 'None'}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Published at:{' '}
            <span className="font-mono-num">{fmtDate(data?.published_at)}</span>
          </p>
          <div className="mt-3">
            <button
              type="button"
              disabled={!previousId || isJobActive || rollingBack}
              onClick={() => setConfirmRollback(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 transition hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Roll Back to Previous
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Quick Actions
            </span>
            <Clock className="h-4 w-4 text-slate-400" />
          </div>
          <div className="mt-2 text-sm font-semibold text-slate-900">
            {snapshots.length} snapshot{snapshots.length === 1 ? '' : 's'} stored
          </div>
          <p className="mt-1 text-xs text-slate-500">
            {isJobActive
              ? `Job running on ${data?.active_job?.snapshot_id} (${data?.active_job?.stages.join(', ')})`
              : 'No background refresh job running.'}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={onStartNewRefresh}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700"
            >
              New Data Refresh
            </button>
            <button
              type="button"
              onClick={() => void onRefresh()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </div>
      </div>

      {/* Snapshots Table */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="text-sm font-bold text-slate-900">All Versioned Snapshots</h2>
            <p className="text-xs text-slate-500">
              Inspect or resume any staged snapshot inside the 4-step Refresh Pipeline.
            </p>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-5 py-3">Snapshot ID</th>
                <th className="px-4 py-3">State</th>
                <th className="px-4 py-3">Publish Gate</th>
                <th className="px-4 py-3">Updated</th>
                <th className="px-4 py-3">Note</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {snapshots.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-8 text-center text-slate-500">
                    No snapshots found in <code className="font-mono-num">data/snapshots/</code>.
                  </td>
                </tr>
              ) : (
                snapshots.map((snap) => (
                  <tr key={snap.snapshot_id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-2">
                        <span className="font-mono-num font-semibold text-slate-900">
                          {snap.snapshot_id}
                        </span>
                        {snap.is_active && (
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                            ACTIVE
                          </span>
                        )}
                        {snap.is_previous && !snap.is_active && (
                          <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                            PREVIOUS
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <span
                        className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${stateBadgeClass(
                          snap.state,
                        )}`}
                      >
                        {snap.state}
                      </span>
                    </td>
                    <td className="px-4 py-3.5">
                      {snap.gate_passed ? (
                        <span className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                          <ShieldCheck className="h-4 w-4 text-emerald-600" />
                          Passed
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 font-medium text-slate-500">
                          <ShieldX className="h-4 w-4 text-slate-400" />
                          Not Passed
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5 font-mono-num text-[11px] text-slate-600">
                      {fmtDate(snap.updated_at || snap.created_at)}
                    </td>
                    <td className="max-w-xs truncate px-4 py-3.5 text-slate-600">
                      {snap.note || '—'}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <button
                        type="button"
                        onClick={() => onOpenInPipeline(snap.snapshot_id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-100"
                      >
                        Open in Pipeline
                        <ArrowUpRight className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Audit History */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="flex items-center gap-2 border-b border-slate-200 px-5 py-4">
          <History className="h-4 w-4 text-slate-500" />
          <div>
            <h2 className="text-sm font-bold text-slate-900">Publish &amp; Rollback Audit Log</h2>
            <p className="text-xs text-slate-500">
              Append-only ledger from <code className="font-mono-num">data/snapshots/history.csv</code>.
            </p>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-5 py-2.5">Timestamp</th>
                <th className="px-4 py-2.5">Action</th>
                <th className="px-4 py-2.5">Snapshot</th>
                <th className="px-4 py-2.5">Previous</th>
                <th className="px-5 py-2.5">Note</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {history.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-6 text-center text-slate-500">
                    No publish or rollback events logged yet.
                  </td>
                </tr>
              ) : (
                history.map((h, i) => (
                  <tr key={`${h.timestamp}-${i}`}>
                    <td className="px-5 py-2.5 font-mono-num text-[11px] text-slate-600">
                      {fmtDate(h.timestamp)}
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                          h.action === 'rollback'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-emerald-100 text-emerald-800'
                        }`}
                      >
                        {h.action}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-mono-num font-semibold text-slate-900">
                      {h.snapshot_id}
                    </td>
                    <td className="px-4 py-2.5 font-mono-num text-slate-600">
                      {h.previous || '—'}
                    </td>
                    <td className="px-5 py-2.5 text-slate-600">{h.note || '—'}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Rollback Confirmation Modal */}
      {confirmRollback && previousId && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-start gap-3">
              <div className="rounded-full bg-amber-100 p-2 text-amber-700">
                <AlertTriangle className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Confirm Snapshot Rollback</h3>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">
                  This will atomically switch the live app from{' '}
                  <span className="font-mono-num font-semibold text-slate-900">{activeId}</span>{' '}
                  back to{' '}
                  <span className="font-mono-num font-semibold text-slate-900">{previousId}</span>{' '}
                  and immediately reload the API catalogues.
                </p>
              </div>
            </div>

            <div className="mt-4">
              <label className="block text-xs font-semibold text-slate-700">
                Rollback reason (optional)
              </label>
              <input
                type="text"
                value={rollbackNote}
                onChange={(e) => setRollbackNote(e.target.value)}
                placeholder="e.g., Reverting price error in Shop B"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
              />
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={rollingBack}
                onClick={() => setConfirmRollback(false)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={rollingBack}
                onClick={() => void handleConfirmRollback()}
                className="rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-60"
              >
                {rollingBack ? 'Rolling Back...' : 'Confirm Rollback'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
