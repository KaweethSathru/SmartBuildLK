import { useRef, useState, type DragEvent } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  Loader2,
  UploadCloud,
  XCircle,
} from 'lucide-react';
import { AdminApiError, postAdminUploadSnapshot } from '../../api/adminClient';
import {
  PIPELINE_STAGE_LABELS,
  PIPELINE_STAGE_ORDER,
  type SnapshotStatusResponse,
  type ValidationReportResponse,
} from '../../types/admin';

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024; // 10 MB (config.ADMIN_MAX_UPLOAD_MB)

interface UploadValidateStepProps {
  token: string;
  activeSnapshotId: string | null;
  status: SnapshotStatusResponse | null;
  validation: ValidationReportResponse | null;
  jobRunning: boolean;
  onUploaded: (snapshotId: string, status: SnapshotStatusResponse) => Promise<void>;
  onNextStep: () => void;
  onAuthError: (err: AdminApiError) => void;
}

function validateFileClient(file: File): string | null {
  if (!file.name.toLowerCase().endsWith('.xlsx')) {
    return `"${file.name}" is not an .xlsx Excel workbook.`;
  }
  if (file.size <= 0) {
    return `"${file.name}" is empty.`;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return `"${file.name}" is ${(file.size / (1024 * 1024)).toFixed(2)} MB (max 10 MB).`;
  }
  return null;
}

function stageChipStyle(state?: string): { cls: string; icon: 'done' | 'run' | 'fail' | 'idle' } {
  switch (state) {
    case 'done':
      return { cls: 'border-emerald-200 bg-emerald-50 text-emerald-800', icon: 'done' };
    case 'running':
      return { cls: 'border-blue-200 bg-blue-50 text-blue-800', icon: 'run' };
    case 'blocked':
    case 'failed':
      return { cls: 'border-rose-200 bg-rose-50 text-rose-800', icon: 'fail' };
    default:
      return { cls: 'border-slate-200 bg-slate-50 text-slate-500', icon: 'idle' };
  }
}

export function UploadValidateStep({
  token,
  activeSnapshotId,
  status,
  validation,
  jobRunning,
  onUploaded,
  onNextStep,
  onAuthError,
}: UploadValidateStepProps) {
  const [fileA, setFileA] = useState<File | null>(null);
  const [fileB, setFileB] = useState<File | null>(null);
  const [note, setNote] = useState('');
  const [clientError, setClientError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<{ status?: number; message: string } | null>(null);
  const [uploading, setUploading] = useState(false);

  const inputARef = useRef<HTMLInputElement>(null);
  const inputBRef = useRef<HTMLInputElement>(null);

  const pickFile = (shop: 'a' | 'b', f: File | undefined) => {
    if (!f) return;
    const err = validateFileClient(f);
    if (err) {
      setClientError(err);
      return;
    }
    setClientError(null);
    if (shop === 'a') setFileA(f);
    else setFileB(f);
  };

  const handleDrop = (shop: 'a' | 'b', e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    pickFile(shop, e.dataTransfer.files?.[0]);
  };

  const handleUpload = async () => {
    if (!fileA || !fileB) {
      setClientError('Please select both Shop A (Gamestreet) and Shop B (MSK Computers) .xlsx files.');
      return;
    }
    setUploading(true);
    setClientError(null);
    setServerError(null);
    try {
      const res = await postAdminUploadSnapshot(token, fileA, fileB, note.trim());
      setFileA(null);
      setFileB(null);
      setNote('');
      await onUploaded(res.snapshot_id, res.status);
    } catch (err) {
      if (err instanceof AdminApiError) {
        if (err.status === 401 || err.status === 503) {
          onAuthError(err);
          return;
        }
        setServerError({ status: err.status, message: err.detail });
      } else if (err instanceof Error) {
        setServerError({ message: err.message });
      }
    } finally {
      setUploading(false);
    }
  };

  const linkDone = status?.stages?.link?.state === 'done';
  const canContinue = Boolean(validation?.valid && linkDone && !jobRunning);

  return (
    <div className="space-y-6">
      {/* Upload Card */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Step 1 — Upload Shop Price Lists (Stages 1–4: Upload, Validate, Clean, Link)
            </h3>
            <p className="mt-0.5 text-xs text-slate-500">
              Both workbooks must contain sheet{' '}
              <code className="font-mono-num">PC Shop Inventory</code> with the exact 13 Section 23.1
              columns (≤ 10 MB each).
            </p>
          </div>
          {activeSnapshotId && (
            <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono-num text-xs font-semibold text-slate-700">
              Working Snapshot: {activeSnapshotId}
            </span>
          )}
        </div>

        {clientError && (
          <div className="mt-4 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <span>{clientError}</span>
          </div>
        )}

        {serverError && (
          <div
            className={`mt-4 flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
              serverError.status === 409
                ? 'border-amber-200 bg-amber-50 text-amber-900'
                : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <span className="font-semibold">
                {serverError.status === 409
                  ? 'Concurrent Refresh Job Active (HTTP 409): '
                  : `Upload Error${serverError.status ? ` (HTTP ${serverError.status})` : ''}: `}
              </span>
              {serverError.message}
            </div>
          </div>
        )}

        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
          {(
            [
              { key: 'a' as const, label: 'Shop A — Gamestreet (.xlsx)', file: fileA, ref: inputARef },
              { key: 'b' as const, label: 'Shop B — MSK Computers (.xlsx)', file: fileB, ref: inputBRef },
            ] as const
          ).map(({ key, label, file, ref }) => (
            <div
              key={key}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => handleDrop(key, e)}
              onClick={() => ref.current?.click()}
              className={`cursor-pointer rounded-xl border-2 border-dashed p-5 text-center transition ${
                file
                  ? 'border-emerald-300 bg-emerald-50/40'
                  : 'border-slate-300 bg-slate-50/60 hover:border-blue-400 hover:bg-blue-50/30'
              }`}
            >
              <input
                ref={ref}
                type="file"
                accept=".xlsx"
                className="hidden"
                onChange={(e) => pickFile(key, e.target.files?.[0])}
              />
              {file ? (
                <div className="flex flex-col items-center gap-1.5">
                  <FileSpreadsheet className="h-7 w-7 text-emerald-600" />
                  <div className="text-xs font-bold text-slate-900">{label}</div>
                  <div className="font-mono-num text-xs text-emerald-800">{file.name}</div>
                  <div className="font-mono-num text-[11px] text-slate-500">
                    {(file.size / 1024).toFixed(1)} KB — Click to replace
                  </div>
                </div>
              ) : (
                <div className="flex flex-col items-center gap-1.5">
                  <UploadCloud className="h-7 w-7 text-slate-400" />
                  <div className="text-xs font-bold text-slate-800">{label}</div>
                  <div className="text-[11px] text-slate-500">
                    Drag &amp; drop an <code className="font-mono-num">.xlsx</code> file here, or
                    click to browse (max 10 MB)
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>

        <div className="mt-4 flex flex-wrap items-end gap-3">
          <div className="min-w-[240px] flex-1">
            <label className="block text-xs font-semibold text-slate-700">
              Snapshot Note (optional)
            </label>
            <input
              type="text"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="e.g., December 2026 monthly shop price refresh"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
            />
          </div>
          <button
            type="button"
            disabled={!fileA || !fileB || uploading || jobRunning}
            onClick={() => void handleUpload()}
            className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {uploading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Uploading...
              </>
            ) : (
              <>
                <UploadCloud className="h-4 w-4" />
                Upload &amp; Run Stages 1–4
              </>
            )}
          </button>
        </div>
      </div>

      {/* Live 13-Stage Progress Tracker */}
      {status && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                Live 13-Stage Pipeline Tracker —{' '}
                <span className="font-mono-num text-blue-700">{status.snapshot_id}</span>
              </h4>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Overall state:{' '}
                <span className="font-mono-num font-semibold text-slate-800">{status.state}</span>
                {status.job_running ? ' (polling every 2s...)' : ''}
              </p>
            </div>
            {status.job_running && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Running {status.current_stage ?? 'pipeline'}...
              </span>
            )}
          </div>

          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
            {PIPELINE_STAGE_ORDER.map((st) => {
              const info = status.stages?.[st];
              const style = stageChipStyle(info?.state);
              return (
                <div
                  key={st}
                  className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium ${style.cls}`}
                  title={info?.message || info?.state || 'pending'}
                >
                  {style.icon === 'done' && <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />}
                  {style.icon === 'run' && <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />}
                  {style.icon === 'fail' && <XCircle className="h-3.5 w-3.5 shrink-0" />}
                  {style.icon === 'idle' && <Clock className="h-3.5 w-3.5 shrink-0 opacity-60" />}
                  <span className="truncate">{PIPELINE_STAGE_LABELS[st]}</span>
                </div>
              );
            })}
          </div>

          {status.errors && status.errors.length > 0 && (
            <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
              <div className="font-semibold">Latest Pipeline Error</div>
              <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap font-mono-num text-[11px] text-rose-700">
                {status.errors[status.errors.length - 1]?.message}
              </pre>
            </div>
          )}
        </div>
      )}

      {/* Validation Report Panel */}
      {validation && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h4 className="text-sm font-bold text-slate-900">Stage 2 Validation Report</h4>
              <p className="mt-0.5 text-xs text-slate-500">
                Shop A ({validation.shop_row_counts.shop_a ?? 0} rows,{' '}
                <span className="font-mono-num">{validation.shop_dates.shop_a ?? '—'}</span>) · Shop B (
                {validation.shop_row_counts.shop_b ?? 0} rows,{' '}
                <span className="font-mono-num">{validation.shop_dates.shop_b ?? '—'}</span>)
              </p>
            </div>
            <div className="flex items-center gap-2">
              {validation.valid ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-800">
                  <CheckCircle2 className="h-4 w-4" />
                  0 Blocking Errors
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-3 py-1 text-xs font-semibold text-rose-800">
                  <XCircle className="h-4 w-4" />
                  {validation.blocking_error_count} Blocking Error(s)
                </span>
              )}
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
                <AlertTriangle className="h-3.5 w-3.5" />
                {validation.warning_count} Warning(s)
              </span>
            </div>
          </div>

          {validation.blocking_errors.length > 0 && (
            <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50/70 p-4">
              <div className="text-xs font-bold text-rose-900">
                Blocking Errors — Pipeline Halted (Fix source Excel files &amp; re-upload)
              </div>
              <ul className="mt-2 max-h-56 space-y-1.5 overflow-y-auto text-xs text-rose-800">
                {validation.blocking_errors.map((err, i) => (
                  <li key={`${err.check}-${i}`} className="flex gap-2">
                    <span className="shrink-0 rounded bg-rose-200/70 px-1.5 py-0.5 font-mono-num text-[10px] font-bold uppercase text-rose-900">
                      {err.shop} · {err.check}
                    </span>
                    <span>{err.message}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {validation.warnings.length > 0 && (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
              <div className="text-xs font-bold text-amber-900">
                Non-Blocking Warnings ({validation.warnings.length}) — Safe to Continue
              </div>
              <ul className="mt-2 max-h-56 space-y-1.5 overflow-y-auto text-xs text-amber-900">
                {validation.warnings.map((w, i) => (
                  <li key={`${w.check}-${i}`} className="flex gap-2">
                    <span className="shrink-0 rounded bg-amber-200/70 px-1.5 py-0.5 font-mono-num text-[10px] font-bold uppercase text-amber-950">
                      {w.shop} · {w.check}
                    </span>
                    <span>{w.message}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="mt-5 flex justify-end">
            <button
              type="button"
              disabled={!canContinue}
              onClick={onNextStep}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Continue to Step 2: Review &amp; Manual Entry
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
