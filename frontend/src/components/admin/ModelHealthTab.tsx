import { useCallback, useEffect, useState } from 'react';
import { Activity, CheckCircle2, RefreshCw, XCircle } from 'lucide-react';
import { AdminApiError, getAdminModels } from '../../api/adminClient';
import type { AdminSnapshotSummary, SnapshotModelsResponse } from '../../types/admin';

interface ModelHealthTabProps {
  token: string;
  snapshots: AdminSnapshotSummary[];
  defaultSnapshotId: string;
  onAuthError: (err: AdminApiError) => void;
}

function fmtNum(v: number | null | undefined, digits = 2, suffix = ''): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—';
  return `${v.toFixed(digits)}${suffix}`;
}

export function ModelHealthTab({
  token,
  snapshots,
  defaultSnapshotId,
  onAuthError,
}: ModelHealthTabProps) {
  const [selectedId, setSelectedId] = useState<string>(defaultSnapshotId);
  const [models, setModels] = useState<SnapshotModelsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedId && defaultSnapshotId) {
      setSelectedId(defaultSnapshotId);
    }
  }, [defaultSnapshotId, selectedId]);

  const loadModels = useCallback(
    async (sid: string) => {
      if (!sid) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getAdminModels(token, sid);
        setModels(res);
      } catch (err) {
        if (err instanceof AdminApiError) {
          if (err.status === 401 || err.status === 503) {
            onAuthError(err);
            return;
          }
          setError(`HTTP ${err.status}: ${err.detail}`);
        } else if (err instanceof Error) {
          setError(err.message);
        }
      } finally {
        setLoading(false);
      }
    },
    [token, onAuthError],
  );

  useEffect(() => {
    if (selectedId) {
      void loadModels(selectedId);
    }
  }, [selectedId, loadModels]);

  const ml3Cpu = models?.ml3.cpu_mt;
  const ml3Gpu = models?.ml3.gpu_compute;
  const priceModel = models?.price_model;
  const matchModel = models?.match_model;
  const matchWinnerKey = matchModel?.chosen_model ?? 'hist_gb';
  const matchWinner = matchModel?.candidates?.[matchWinnerKey];

  return (
    <div className="space-y-6">
      {/* Selector Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-5 py-4 shadow-xs">
        <div className="flex items-center gap-2.5">
          <Activity className="h-4 w-4 text-blue-600" />
          <div>
            <h2 className="text-sm font-bold text-slate-900">ML Model Health &amp; Acceptance Gates</h2>
            <p className="text-xs text-slate-500">
              Read-only metrics loaded from saved snapshot artifacts (<code className="font-mono-num">models/*_metrics.json</code>).
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor="model-snapshot-select" className="text-xs font-semibold text-slate-600">
            Snapshot:
          </label>
          <select
            id="model-snapshot-select"
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono-num text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
          >
            {snapshots.map((s) => (
              <option key={s.snapshot_id} value={s.snapshot_id}>
                {s.snapshot_id} {s.is_active ? '(Active)' : ''}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void loadModels(selectedId)}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          {error}
        </div>
      )}

      {/* ML-3 Section */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <h3 className="text-sm font-bold text-slate-900">
          ML-3 — Live Estimated Benchmark Scores (Newest-Gen Split Gate)
        </h3>
        <p className="mt-0.5 text-xs text-slate-500">
          Acceptance gate: Newest-Gen R² ≥ 0.60, Newest-Gen MAPE ≤ 25.0%, beats training median MAE.
        </p>

        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
          {[
            { label: 'CPU Multi-Thread (cpu_mt)', data: ml3Cpu },
            { label: 'GPU Compute (gpu_compute)', data: ml3Gpu },
          ].map(({ label, data: m }) => {
            const chosen = m?.chosen_model ?? '';
            const ng = chosen ? m?.candidates?.[chosen]?.newgen : undefined;
            const passed = Boolean(m?.gate?.passed);
            return (
              <div
                key={label}
                className="rounded-xl border border-slate-200 bg-slate-50/60 p-4"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-900">{label}</span>
                  {m ? (
                    passed ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Gate Passed
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800">
                        <XCircle className="h-3.5 w-3.5" />
                        Gate Failed (Not Applied)
                      </span>
                    )
                  ) : (
                    <span className="text-[11px] text-slate-400">No metrics file</span>
                  )}
                </div>

                {m && (
                  <div className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                    <div>
                      <div className="text-[10px] uppercase text-slate-500">Winner</div>
                      <div className="font-mono-num font-semibold text-slate-900">{chosen || '—'}</div>
                    </div>
                    <div>
                      <div className="text-[10px] uppercase text-slate-500">NewGen R²</div>
                      <div className="font-mono-num font-semibold text-slate-900">
                        {fmtNum(ng?.r2, 4)}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] uppercase text-slate-500">NewGen MAPE</div>
                      <div className="font-mono-num font-semibold text-slate-900">
                        {fmtNum(ng?.mape, 2, '%')}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] uppercase text-slate-500">80% Coverage</div>
                      <div className="font-mono-num font-semibold text-slate-900">
                        {m.interval?.in_cal_coverage !== undefined
                          ? `${(m.interval.in_cal_coverage * 100).toFixed(1)}%`
                          : '—'}
                      </div>
                    </div>
                  </div>
                )}

                {m?.gate?.reasons && m.gate.reasons.length > 0 && (
                  <p className="mt-2.5 text-[11px] text-amber-800">
                    Reason: {m.gate.reasons.join('; ')}
                  </p>
                )}
                {passed && m?.application && (
                  <p className="mt-2.5 text-[11px] text-emerald-800">
                    Applied to <span className="font-mono-num font-semibold">{m.application.estimated_rows ?? 0}</span> shop rows
                    (conformal q = <span className="font-mono-num">{fmtNum(m.interval?.conformal_q, 2)}</span>).
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Model A — Fair Price */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="border-b border-slate-200 px-5 py-4">
          <h3 className="text-sm font-bold text-slate-900">
            Model A — Fair Price Model (Per-Slot Hedonic Pricing, Grouped Repeated 5-Fold CV)
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            Acceptance gate: MAPE ≤ 15.0% and MAE ≥ 20% better than median baseline (n ≥ 20 unified SKUs).
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-5 py-2.5">Slot</th>
                <th className="px-4 py-2.5">n (Groups)</th>
                <th className="px-4 py-2.5">Winner</th>
                <th className="px-4 py-2.5">CV MAPE</th>
                <th className="px-4 py-2.5">Log R²</th>
                <th className="px-4 py-2.5">MAE Gain</th>
                <th className="px-4 py-2.5">80% Emp. Cov</th>
                <th className="px-5 py-2.5">Gate Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {!priceModel?.slots ? (
                <tr>
                  <td colSpan={8} className="px-5 py-6 text-center text-slate-500">
                    No Model A metrics found for this snapshot.
                  </td>
                </tr>
              ) : (
                Object.entries(priceModel.slots).map(([slot, info]) => {
                  const chosen = info.chosen_model ?? '';
                  const cand = chosen ? info.candidates?.[chosen] : undefined;
                  const passed = Boolean(info.gate?.passed);
                  return (
                    <tr key={slot} className="hover:bg-slate-50/70">
                      <td className="px-5 py-2.5 font-mono-num font-semibold uppercase text-slate-900">
                        {slot}
                      </td>
                      <td className="px-4 py-2.5 font-mono-num text-slate-700">
                        {info.n_total ?? 0} ({info.n_groups ?? 0})
                      </td>
                      <td className="px-4 py-2.5 font-mono-num text-slate-700">
                        {info.skipped ? '—' : chosen || '—'}
                      </td>
                      <td className="px-4 py-2.5 font-mono-num font-semibold text-slate-900">
                        {info.skipped ? '—' : fmtNum(cand?.mape_mean, 2, '%')}
                      </td>
                      <td className="px-4 py-2.5 font-mono-num text-slate-700">
                        {info.skipped ? '—' : fmtNum(cand?.log_r2_mean, 4)}
                      </td>
                      <td className="px-4 py-2.5 font-mono-num text-slate-700">
                        {info.skipped ? '—' : fmtNum(info.mae_gain_pct, 1, '%')}
                      </td>
                      <td className="px-4 py-2.5 font-mono-num text-slate-700">
                        {passed ? fmtNum(info.interval?.empirical_coverage_pct, 1, '%') : '—'}
                      </td>
                      <td className="px-5 py-2.5">
                        {info.skipped ? (
                          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-600">
                            Skipped (n &lt; 20)
                          </span>
                        ) : passed ? (
                          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                            Passed ({info.published_shop_rows ?? 0} rows)
                          </span>
                        ) : (
                          <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800">
                            Failed (Unpublished)
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Model B — Product Matching Classifier */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Model B — Product Matching Classifier (Entity Resolution, 5-Fold GroupKFold)
            </h3>
            <p className="mt-0.5 text-xs text-slate-500">
              Calibrated for ≥ 98% OOF precision with hard-veto protection on VRAM, suffixes, wattage, and mobile GPUs.
            </p>
          </div>
          {matchModel?.copied_from_snapshot && (
            <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
              Carried from <span className="font-mono-num">{matchModel.copied_from_snapshot}</span>
            </span>
          )}
        </div>

        {!matchModel || !matchWinner?.overall ? (
          <p className="mt-4 text-xs text-slate-500">No Model B metrics found for this snapshot.</p>
        ) : (
          <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Chosen Model</div>
              <div className="mt-1 font-mono-num text-sm font-bold text-slate-900">
                {matchWinnerKey}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">PR-AUC</div>
              <div className="mt-1 font-mono-num text-sm font-bold text-blue-700">
                {fmtNum(matchWinner.overall.pr_auc, 4)}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Top-1 Acc</div>
              <div className="mt-1 font-mono-num text-sm font-bold text-slate-900">
                {matchWinner.overall.top1_accuracy !== undefined
                  ? `${(matchWinner.overall.top1_accuracy * 100).toFixed(1)}%`
                  : '—'}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Calibrated t</div>
              <div className="mt-1 font-mono-num text-sm font-bold text-slate-900">
                {matchModel.auto_accept_enabled
                  ? fmtNum(matchModel.auto_accept_threshold, 4)
                  : 'Disabled'}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Auto-Accept</div>
              <div className="mt-1 font-mono-num text-sm font-bold text-emerald-700">
                {matchWinner.overall.auto_accept_rate !== undefined
                  ? `${(matchWinner.overall.auto_accept_rate * 100).toFixed(1)}%`
                  : '—'}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Query False Acc.</div>
              <div className="mt-1 font-mono-num text-sm font-bold text-emerald-700">
                {matchWinner.overall.false_auto_accept_veto_margin ?? 0} /{' '}
                {matchWinner.overall.n_queries ?? 0}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
