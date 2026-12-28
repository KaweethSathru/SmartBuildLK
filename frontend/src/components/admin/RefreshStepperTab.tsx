import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, RefreshCw } from 'lucide-react';
import {
  AdminApiError,
  getAdminDiff,
  getAdminSnapshotStatus,
  getAdminValidation,
} from '../../api/adminClient';
import type {
  AdminSnapshotSummary,
  DiffReportResponse,
  PublishResponse,
  SnapshotsListResponse,
  SnapshotStatusResponse,
  ValidationReportResponse,
} from '../../types/admin';
import { PublishStep } from './PublishStep';
import { RebuildDiffStep } from './RebuildDiffStep';
import { ReviewManualStep } from './ReviewManualStep';
import { UploadValidateStep } from './UploadValidateStep';

export type StepperIndex = 1 | 2 | 3 | 4;

interface RefreshStepperTabProps {
  token: string;
  snapshotsData: SnapshotsListResponse | null;
  workingSnapshotId: string | null;
  onSelectWorkingSnapshot: (snapshotId: string | null) => void;
  onRefreshGlobal: () => Promise<void>;
  onAuthError: (err: AdminApiError) => void;
}

const STEPS: Array<{ num: StepperIndex; title: string; subtitle: string }> = [
  { num: 1, title: 'Upload & Validate', subtitle: 'Stages 1–4' },
  { num: 2, title: 'Review & Manual Entry', subtitle: 'Stage 5' },
  { num: 3, title: 'Rebuild & Diff', subtitle: 'Stages 6–13' },
  { num: 4, title: 'Harness Gate & Publish', subtitle: 'Go Live' },
];

export function RefreshStepperTab({
  token,
  snapshotsData,
  workingSnapshotId,
  onSelectWorkingSnapshot,
  onRefreshGlobal,
  onAuthError,
}: RefreshStepperTabProps) {
  const [step, setStep] = useState<StepperIndex>(1);
  const [status, setStatus] = useState<SnapshotStatusResponse | null>(null);
  const [validation, setValidation] = useState<ValidationReportResponse | null>(null);
  const [diff, setDiff] = useState<DiffReportResponse | null>(null);

  const snapshots: AdminSnapshotSummary[] = snapshotsData?.snapshots ?? [];
  const workingSummary =
    snapshots.find((s) => s.snapshot_id === workingSnapshotId) ?? null;

  const fetchSnapshotDetails = useCallback(
    async (sid: string) => {
      try {
        const st = await getAdminSnapshotStatus(token, sid);
        setStatus(st);

        // Fetch validation report if validate stage ran
        if (st.stages?.validate?.state && st.stages.validate.state !== 'pending') {
          try {
            const v = await getAdminValidation(token, sid);
            setValidation(v);
          } catch {
            setValidation(null);
          }
        } else {
          setValidation(null);
        }

        // Fetch diff report if diff stage finished
        if (st.stages?.diff?.state === 'done') {
          try {
            const d = await getAdminDiff(token, sid);
            setDiff(d);
          } catch {
            setDiff(null);
          }
        } else {
          setDiff(null);
        }
      } catch (err) {
        if (err instanceof AdminApiError && (err.status === 401 || err.status === 503)) {
          onAuthError(err);
        }
      }
    },
    [token, onAuthError],
  );

  useEffect(() => {
    if (!workingSnapshotId) {
      setStatus(null);
      setValidation(null);
      setDiff(null);
      return;
    }
    void fetchSnapshotDetails(workingSnapshotId);
  }, [workingSnapshotId, fetchSnapshotDetails]);

  const jobRunning = Boolean(status?.job_running || snapshotsData?.active_job);

  // 2-second polling while a job is running (Section 25.12)
  useEffect(() => {
    if (!workingSnapshotId || !status?.job_running) return;
    const timer = window.setInterval(() => {
      void fetchSnapshotDetails(workingSnapshotId);
      void onRefreshGlobal();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [workingSnapshotId, status?.job_running, fetchSnapshotDetails, onRefreshGlobal]);

  const handleUploaded = async (sid: string, st: SnapshotStatusResponse) => {
    onSelectWorkingSnapshot(sid);
    setStatus(st);
    setValidation(null);
    setDiff(null);
    await onRefreshGlobal();
    await fetchSnapshotDetails(sid);
  };

  const handleRebuildStarted = async (st: SnapshotStatusResponse) => {
    setStatus(st);
    setDiff(null);
    await onRefreshGlobal();
    if (workingSnapshotId) {
      await fetchSnapshotDetails(workingSnapshotId);
    }
  };

  const handlePublished = async (_res: PublishResponse) => {
    await onRefreshGlobal();
    if (workingSnapshotId) {
      await fetchSnapshotDetails(workingSnapshotId);
    }
  };

  return (
    <div className="space-y-6">
      {/* Concurrent Job Banner */}
      {snapshotsData?.active_job && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-xs text-blue-900">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-blue-600" />
            <span>
              Background refresh job <code className="font-mono-num font-bold">{snapshotsData.active_job.job_id}</code>{' '}
              is running on snapshot{' '}
              <code className="font-mono-num font-bold">{snapshotsData.active_job.snapshot_id}</code>{' '}
              ({snapshotsData.active_job.stages.join(', ')}). Concurrent upload/rebuild/publish calls return HTTP 409 until complete.
            </span>
          </div>
          {workingSnapshotId && (
            <button
              type="button"
              onClick={() => void fetchSnapshotDetails(workingSnapshotId)}
              className="inline-flex items-center gap-1 rounded-lg border border-blue-300 bg-white px-2.5 py-1 text-xs font-semibold text-blue-800 hover:bg-blue-100"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Poll Now
            </button>
          )}
        </div>
      )}

      {/* Working Snapshot Switcher & 4-Step Progress Bar */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold text-slate-600">Inspect / Resume Snapshot:</span>
            <select
              value={workingSnapshotId ?? ''}
              onChange={(e) => {
                const next = e.target.value || null;
                onSelectWorkingSnapshot(next);
                if (!next) setStep(1);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono-num text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
            >
              <option value="">+ New Upload (Stage Fresh Snapshot)</option>
              {snapshots.map((s) => (
                <option key={s.snapshot_id} value={s.snapshot_id}>
                  {s.snapshot_id} — {s.state} {s.is_active ? '(Active)' : ''}
                </option>
              ))}
            </select>
          </div>

          {workingSnapshotId && (
            <button
              type="button"
              onClick={() => {
                void fetchSnapshotDetails(workingSnapshotId);
                void onRefreshGlobal();
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh Status
            </button>
          )}
        </div>

        <ol className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-4">
          {STEPS.map((s) => {
            const isCurrent = step === s.num;
            const disabled = s.num > 1 && !workingSnapshotId;
            const isDone =
              (s.num === 1 && Boolean(validation?.valid && status?.stages?.link?.state === 'done')) ||
              (s.num === 3 && status?.stages?.diff?.state === 'done') ||
              (s.num === 4 && Boolean(workingSummary?.is_active));

            return (
              <li key={s.num}>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => setStep(s.num)}
                  className={`flex w-full items-center gap-3 rounded-xl border px-3.5 py-2.5 text-left transition ${
                    isCurrent
                      ? 'border-blue-600 bg-blue-50 text-blue-900 ring-1 ring-blue-500'
                      : isDone
                        ? 'border-emerald-200 bg-emerald-50/50 text-emerald-900 hover:bg-emerald-50'
                        : 'border-slate-200 bg-slate-50/60 text-slate-700 hover:bg-slate-100'
                  } disabled:cursor-not-allowed disabled:opacity-45`}
                >
                  <span
                    className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full font-mono-num text-xs font-bold ${
                      isCurrent
                        ? 'bg-blue-600 text-white'
                        : isDone
                          ? 'bg-emerald-600 text-white'
                          : 'bg-slate-200 text-slate-700'
                    }`}
                  >
                    {isDone && !isCurrent ? <CheckCircle2 className="h-4 w-4" /> : s.num}
                  </span>
                  <div className="min-w-0">
                    <div className="truncate text-xs font-bold">{s.title}</div>
                    <div className="text-[10px] opacity-75">{s.subtitle}</div>
                  </div>
                </button>
              </li>
            );
          })}
        </ol>
      </div>

      {/* Active Step Body */}
      {step === 1 && (
        <UploadValidateStep
          token={token}
          activeSnapshotId={workingSnapshotId}
          status={status}
          validation={validation}
          jobRunning={jobRunning}
          onUploaded={handleUploaded}
          onNextStep={() => setStep(2)}
          onAuthError={onAuthError}
        />
      )}

      {step === 2 && workingSnapshotId && (
        <ReviewManualStep
          token={token}
          snapshotId={workingSnapshotId}
          onNextStep={() => setStep(3)}
          onAuthError={onAuthError}
        />
      )}

      {step === 3 && workingSnapshotId && (
        <RebuildDiffStep
          token={token}
          snapshotId={workingSnapshotId}
          status={status}
          diff={diff}
          jobRunning={jobRunning}
          onRebuildStarted={handleRebuildStarted}
          onNextStep={() => setStep(4)}
          onAuthError={onAuthError}
        />
      )}

      {step === 4 && workingSnapshotId && (
        <PublishStep
          token={token}
          snapshotId={workingSnapshotId}
          summary={workingSummary}
          status={status}
          diff={diff}
          jobRunning={jobRunning}
          onPublished={handlePublished}
          onAuthError={onAuthError}
        />
      )}
    </div>
  );
}
