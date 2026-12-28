import { useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Hammer,
  Loader2,
  XCircle,
} from 'lucide-react';
import { AdminApiError, postAdminRebuild } from '../../api/adminClient';
import {
  PIPELINE_STAGE_LABELS,
  type DiffReportResponse,
  type PipelineStageName,
  type SnapshotStatusResponse,
} from '../../types/admin';
import { formatLkr } from '../../utils/format';

const REBUILD_STAGE_LIST: readonly PipelineStageName[] = [
  'build_catalogues',
  'ml3_apply',
  'reference_set',
  'tiers',
  'price_model',
  'match_model_retrain',
  'harness',
  'diff',
];

interface RebuildDiffStepProps {
  token: string;
  snapshotId: string;
  status: SnapshotStatusResponse | null;
  diff: DiffReportResponse | null;
  jobRunning: boolean;
  onRebuildStarted: (status: SnapshotStatusResponse) => Promise<void>;
  onNextStep: () => void;
  onAuthError: (err: AdminApiError) => void;
}

export function RebuildDiffStep({
  token,
  snapshotId,
  status,
  diff,
  jobRunning,
  onRebuildStarted,
  onNextStep,
  onAuthError,
}: RebuildDiffStepProps) {
  const [retrainMatch, setRetrainMatch] = useState(false);
  const [starting, setStarting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleRebuild = async () => {
    setStarting(true);
    setErrorMsg(null);
    try {
      const res = await postAdminRebuild(token, snapshotId, retrainMatch);
      await onRebuildStarted(res.status);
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
    } finally {
      setStarting(false);
    }
  };

  const diffDone = status?.stages?.diff?.state === 'done' && diff !== null;

  return (
    <div className="space-y-6">
      {/* Rebuild Trigger Card */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Step 3 — Rebuild Snapshot &amp; Inspect Diff (Stages 6–13)
            </h3>
            <p className="mt-0.5 text-xs text-slate-500">
              Builds staged catalogues, runs ML-3 estimates, recomputes reference set &amp; tiers,
              retrains Model A fair prices, runs the 48-solve Publish Gate, and generates the full
              diff report against the live snapshot.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={retrainMatch}
                onChange={(e) => setRetrainMatch(e.target.checked)}
                disabled={jobRunning || starting}
                className="h-4 w-4 rounded border-slate-300 text-blue-600"
              />
              Retrain Model B (optional)
            </label>
            <button
              type="button"
              disabled={jobRunning || starting}
              onClick={() => void handleRebuild()}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {jobRunning || starting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Rebuilding Stages 6–13...
                </>
              ) : (
                <>
                  <Hammer className="h-4 w-4" />
                  Rebuild Snapshot
                </>
              )}
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="mt-4 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Stages 6–13 Chips */}
        <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
          {REBUILD_STAGE_LIST.map((st) => {
            const stState = status?.stages?.[st]?.state;
            const cls =
              stState === 'done'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : stState === 'running'
                  ? 'border-blue-200 bg-blue-50 text-blue-800'
                  : stState === 'failed' || stState === 'blocked'
                    ? 'border-rose-200 bg-rose-50 text-rose-800'
                    : 'border-slate-200 bg-slate-50 text-slate-500';
            return (
              <div
                key={st}
                className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium ${cls}`}
              >
                {stState === 'done' && <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />}
                {stState === 'running' && <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />}
                {(stState === 'failed' || stState === 'blocked') && (
                  <XCircle className="h-3.5 w-3.5 shrink-0" />
                )}
                {(!stState || stState === 'pending') && (
                  <Clock className="h-3.5 w-3.5 shrink-0 opacity-60" />
                )}
                <span className="truncate">{PIPELINE_STAGE_LABELS[st]}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Diff Report Panel */}
      {diff && (
        <div className="space-y-5">
          {/* 1. SKU Changes per Shop */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-bold text-slate-900">
                  Diff Report: <span className="font-mono-num">{diff.snapshot_id}</span> vs{' '}
                  <span className="font-mono-num">{diff.compared_against}</span>
                </h4>
                <p className="text-xs text-slate-500">
                  Added, removed, and price-changed SKUs per shop.
                </p>
              </div>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
              {(
                [
                  { id: 'shop_a' as const, label: 'Shop A — Gamestreet' },
                  { id: 'shop_b' as const, label: 'Shop B — MSK Computers' },
                ] as const
              ).map(({ id, label }) => {
                const s = diff.sku_changes[id];
                if (!s) return null;
                return (
                  <div key={id} className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-900">{label}</span>
                      <span className="font-mono-num text-xs text-slate-600">
                        {s.old_total} → <strong>{s.new_total}</strong> SKUs
                      </span>
                    </div>
                    <div className="mt-3 grid grid-cols-4 gap-2 text-center text-xs">
                      <div className="rounded-lg bg-white p-2 border border-slate-200">
                        <div className="text-[10px] text-slate-500">Added</div>
                        <div className="font-mono-num font-bold text-emerald-700">+{s.added}</div>
                      </div>
                      <div className="rounded-lg bg-white p-2 border border-slate-200">
                        <div className="text-[10px] text-slate-500">Removed</div>
                        <div className="font-mono-num font-bold text-rose-700">-{s.removed}</div>
                      </div>
                      <div className="rounded-lg bg-white p-2 border border-slate-200">
                        <div className="text-[10px] text-slate-500">Price Chg</div>
                        <div className="font-mono-num font-bold text-blue-700">{s.price_changed}</div>
                      </div>
                      <div className="rounded-lg bg-white p-2 border border-slate-200">
                        <div className="text-[10px] text-slate-500">Med / Max %</div>
                        <div className="font-mono-num font-bold text-slate-900">
                          {s.median_pct_change > 0 ? '+' : ''}
                          {s.median_pct_change.toFixed(1)}% / {s.max_abs_pct_change.toFixed(1)}%
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* 2. Eligibility, Tier Shifts & Model A Diff */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {/* Eligibility + Model A */}
            <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
              <div className="border-b border-slate-200 px-4 py-3">
                <h4 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                  Eligibility &amp; Model A Gate Comparison
                </h4>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 text-[10px] font-semibold uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-2">Slot</th>
                      <th className="px-3 py-2">Eligible (Old → New)</th>
                      <th className="px-3 py-2">Model A MAPE</th>
                      <th className="px-4 py-2">Gate</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {Object.entries(diff.eligibility_changes).map(([slot, el]) => {
                      const ma = diff.model_a_diff[slot];
                      return (
                        <tr key={slot}>
                          <td className="px-4 py-2 font-mono-num font-semibold uppercase text-slate-900">
                            {slot}
                          </td>
                          <td className="px-3 py-2 font-mono-num text-slate-700">
                            {el.old_eligible} → <strong>{el.new_eligible}</strong>{' '}
                            {el.delta !== 0 && (
                              <span
                                className={
                                  el.delta > 0 ? 'text-emerald-700 font-semibold' : 'text-rose-700 font-semibold'
                                }
                              >
                                ({el.delta > 0 ? '+' : ''}
                                {el.delta})
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 font-mono-num text-slate-700">
                            {ma?.old_mape !== null && ma?.old_mape !== undefined
                              ? `${ma.old_mape.toFixed(1)}%`
                              : '—'}{' '}
                            →{' '}
                            {ma?.new_mape !== null && ma?.new_mape !== undefined
                              ? `${ma.new_mape.toFixed(1)}%`
                              : '—'}
                          </td>
                          <td className="px-4 py-2">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                ma?.new_gate_passed
                                  ? 'bg-emerald-100 text-emerald-800'
                                  : 'bg-slate-100 text-slate-600'
                              }`}
                            >
                              {ma?.new_gate_passed ? 'Pass' : 'Off'}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {/* CPU / GPU Tier Shifts */}
            <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
              <div className="border-b border-slate-200 px-4 py-3">
                <h4 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                  CPU &amp; GPU Percentile / Tier Stability
                </h4>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 text-[10px] font-semibold uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-2">Metric</th>
                      <th className="px-3 py-2">Shared SKUs</th>
                      <th className="px-3 py-2">Tier Changes</th>
                      <th className="px-4 py-2">Med / Max |Δ pct|</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {Object.entries(diff.tier_shifts).map(([metric, ts]) => (
                      <tr key={metric}>
                        <td className="px-4 py-2.5 font-mono-num font-semibold text-slate-900">
                          {metric}
                        </td>
                        <td className="px-3 py-2.5 font-mono-num text-slate-700">
                          {ts.shared_products}
                        </td>
                        <td className="px-3 py-2.5 font-mono-num font-semibold text-slate-900">
                          {ts.tier_changed_count}
                        </td>
                        <td className="px-4 py-2.5 font-mono-num text-slate-700">
                          {ts.median_abs_pct_change.toFixed(1)} / {ts.max_abs_pct_change.toFixed(1)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          {/* 3. 12 Benchmark Request Build Diffs */}
          <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
            <div className="border-b border-slate-200 px-5 py-4">
              <h4 className="text-sm font-bold text-slate-900">
                12 Benchmark Requests Build Diff (Best Performance, SSD Only)
              </h4>
              <p className="text-xs text-slate-500">
                Fixed at the previous snapshot&apos;s 1.5× and 3.0× minimum feasible budgets (Section 25.8).
              </p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 text-[10px] font-semibold uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Scenario</th>
                    <th className="px-3 py-2.5">Budget</th>
                    <th className="px-3 py-2.5">Shop</th>
                    <th className="px-3 py-2.5">Total Δ</th>
                    <th className="px-3 py-2.5">Suitability Δ</th>
                    <th className="px-4 py-2.5">Changed Parts</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {diff.benchmark_build_diffs.map((b) => (
                    <tr key={b.scenario_id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-2.5 font-mono-num font-semibold text-slate-900">
                        {b.scenario_id}
                      </td>
                      <td className="px-3 py-2.5 font-mono-num text-slate-700">
                        {formatLkr(b.budget_lkr)}
                      </td>
                      <td className="px-3 py-2.5 font-mono-num text-slate-700">
                        {b.old_shop ?? '—'} → <strong>{b.new_shop ?? '—'}</strong>
                      </td>
                      <td className="px-3 py-2.5 font-mono-num">
                        {b.total_delta_lkr === null ? (
                          '—'
                        ) : (
                          <span
                            className={
                              b.total_delta_lkr > 0
                                ? 'text-amber-700 font-semibold'
                                : b.total_delta_lkr < 0
                                  ? 'text-emerald-700 font-semibold'
                                  : 'text-slate-500'
                            }
                          >
                            {b.total_delta_lkr > 0 ? '+' : ''}
                            {formatLkr(b.total_delta_lkr)}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 font-mono-num">
                        {b.suitability_delta === null ? (
                          '—'
                        ) : (
                          <span
                            className={
                              b.suitability_delta > 0
                                ? 'text-emerald-700 font-semibold'
                                : b.suitability_delta < 0
                                  ? 'text-rose-700 font-semibold'
                                  : 'text-slate-500'
                            }
                          >
                            {b.suitability_delta >= 0 ? '+' : ''}
                            {(b.suitability_delta * 100).toFixed(2)}%
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-slate-600">
                        {b.changed_count === 0 ? (
                          <span className="text-slate-400">Unchanged</span>
                        ) : (
                          <span>
                            <strong>{b.changed_count}</strong> (
                            {b.changed_parts.map((p) => p.slot).join(', ')})
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="button"
              disabled={!diffDone || jobRunning}
              onClick={onNextStep}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
            >
              Continue to Step 4: Harness Gate &amp; Publish
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
