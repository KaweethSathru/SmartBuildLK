import { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Rocket,
  ShieldCheck,
  ShieldX,
} from 'lucide-react';
import { AdminApiError, postAdminPublish } from '../../api/adminClient';
import type {
  AdminSnapshotSummary,
  DiffReportResponse,
  PublishResponse,
  SnapshotStatusResponse,
} from '../../types/admin';

interface PublishStepProps {
  token: string;
  snapshotId: string;
  summary: AdminSnapshotSummary | null;
  status: SnapshotStatusResponse | null;
  diff: DiffReportResponse | null;
  jobRunning: boolean;
  onPublished: (res: PublishResponse) => Promise<void>;
  onAuthError: (err: AdminApiError) => void;
}

export function PublishStep({
  token,
  snapshotId,
  summary,
  status,
  diff,
  jobRunning,
  onPublished,
  onAuthError,
}: PublishStepProps) {
  const [note, setNote] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [publishedResult, setPublishedResult] = useState<PublishResponse | null>(null);

  const gatePassed = Boolean(summary?.gate_passed);
  const harnessStageState = status?.stages?.harness?.state ?? 'pending';
  const isAlreadyActive = Boolean(summary?.is_active);
  const canPublish = gatePassed && !jobRunning && !publishing;

  const handlePublish = async () => {
    setPublishing(true);
    setErrorMsg(null);
    try {
      const res = await postAdminPublish(token, snapshotId, note.trim());
      setConfirmOpen(false);
      setNote('');
      setPublishedResult(res);
      await onPublished(res);
    } catch (err) {
      if (err instanceof AdminApiError) {
        if (err.status === 401 || err.status === 503) {
          onAuthError(err);
          return;
        }
        setErrorMsg(`HTTP ${err.status}: ${err.detail}`);
      } else if (err instanceof Error) {
        setErrorMsg(err.message);
      }
      setConfirmOpen(false);
    } finally {
      setPublishing(false);
    }
  };

  return (
    <div className="space-y-6">
      {publishedResult && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-5 text-emerald-900 shadow-xs">
          <div className="flex items-start gap-3">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
            <div>
              <h4 className="text-sm font-bold">
                Snapshot <span className="font-mono-num">{publishedResult.snapshot_id}</span> Published Live
              </h4>
              <p className="mt-1 text-xs text-emerald-800">
                Atomically updated <code className="font-mono-num">active.json</code> (previous:{' '}
                <span className="font-mono-num font-semibold">
                  {publishedResult.previous ?? 'none'}
                </span>
                ) and reloaded the live FastAPI catalogues.
              </p>
            </div>
          </div>
        </div>
      )}

      {errorMsg && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Stage 12 Harness Gate Summary */}
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            {gatePassed ? (
              <div className="rounded-xl bg-emerald-100 p-2.5 text-emerald-700">
                <ShieldCheck className="h-6 w-6" />
              </div>
            ) : (
              <div className="rounded-xl bg-rose-100 p-2.5 text-rose-700">
                <ShieldX className="h-6 w-6" />
              </div>
            )}
            <div>
              <h3 className="text-base font-bold text-slate-900">
                Step 4 — Stage 12 Publish Gate &amp; Atomic Publish
              </h3>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">
                Stage 12 verifies both staged catalogues load via{' '}
                <code className="font-mono-num">load_catalogue</code> and runs the 24-request
                deterministic zero-violation harness (48 CP-SAT solves across Gamestreet &amp; MSK
                Computers: 0 rule fail/unverified, 0 budget, 0 storage-mode, 0 mixed-shop violations).
              </p>
            </div>
          </div>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-bold ${
              gatePassed
                ? 'bg-emerald-100 text-emerald-800'
                : 'bg-rose-100 text-rose-800'
            }`}
          >
            {gatePassed ? 'Publish Gate PASSED' : 'Publish Gate NOT PASSED'}
          </span>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
            <div className="text-[10px] font-semibold uppercase text-slate-500">Target Snapshot</div>
            <div className="mt-1 font-mono-num text-sm font-bold text-slate-900">{snapshotId}</div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
            <div className="text-[10px] font-semibold uppercase text-slate-500">Stage 12 Harness</div>
            <div className="mt-1 font-mono-num text-sm font-bold text-slate-900">
              {harnessStageState} ({gatePassed ? '0 violations' : 'blocked'})
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
            <div className="text-[10px] font-semibold uppercase text-slate-500">
              Benchmark Diffs Checked
            </div>
            <div className="mt-1 font-mono-num text-sm font-bold text-slate-900">
              {diff ? `${diff.benchmark_build_diffs.length} / 12 requests` : 'Run Step 3 first'}
            </div>
          </div>
        </div>

        {!gatePassed && (
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
            Publishing is disabled until Stage 12 (Publish Gate) passes with zero violations. Go
            back to Step 3 and click <strong>Rebuild Snapshot</strong>.
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-end justify-between gap-3 border-t border-slate-100 pt-5">
          <div className="min-w-[240px] flex-1">
            <label
              htmlFor="admin-publish-note"
              className="block text-xs font-semibold text-slate-700"
            >
              Publish Note (logged to history.csv)
            </label>
            <input
              id="admin-publish-note"
              type="text"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="e.g., Published verified December 2026 prices"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
            />
          </div>

          <button
            type="button"
            disabled={!canPublish}
            onClick={() => setConfirmOpen(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-xs font-bold text-white shadow-xs hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Rocket className="h-4 w-4" />
            {isAlreadyActive ? 'Re-Publish Active Snapshot' : 'Publish Snapshot Live'}
          </button>
        </div>
      </div>

      {/* Publish Confirmation Dialog */}
      {confirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
            <h4 className="text-base font-bold text-slate-900">Confirm Live Snapshot Publish</h4>
            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              Publish snapshot{' '}
              <span className="font-mono-num font-bold text-slate-900">{snapshotId}</span>? This
              will atomically update <code className="font-mono-num">active.json</code>, reload the
              FastAPI backend catalogues for all users, and record the previous snapshot for
              one-click rollback.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={publishing}
                onClick={() => setConfirmOpen(false)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={publishing}
                onClick={() => void handlePublish()}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
              >
                {publishing ? 'Publishing...' : 'Confirm & Publish'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
