import { useEffect } from 'react';
import { BookOpen, Database, X } from 'lucide-react';
import type { MetaOptionsResponse } from '../../types/api';

interface InfoDrawerProps {
  activeTab: 'coverage' | 'guide' | null;
  onClose: () => void;
  onSwitchTab: (tab: 'coverage' | 'guide') => void;
  meta: MetaOptionsResponse | null;
}

export function InfoDrawer({ activeTab, onClose, onSwitchTab, meta }: InfoDrawerProps) {
  useEffect(() => {
    if (!activeTab) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [activeTab, onClose]);

  if (!activeTab) return null;

  const helpEntries = meta ? Object.entries(meta.help_texts) : [];
  const coverageRows = meta?.coverage ?? [];

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div
        className="fixed inset-0 bg-slate-950/50 backdrop-blur-xs"
        onClick={onClose}
        aria-hidden="true"
      />
      <div className="relative z-10 flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
        {/* Drawer header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onSwitchTab('coverage')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === 'coverage'
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              <Database className="h-3.5 w-3.5" />
              Data Coverage
            </button>
            <button
              type="button"
              onClick={() => onSwitchTab('guide')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === 'guide'
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              <BookOpen className="h-3.5 w-3.5" />
              Beginner Hardware Guide
            </button>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close drawer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Drawer body */}
        <div className="flex-1 overflow-y-auto px-6 py-5">
          {!meta ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-6 text-center text-sm text-slate-500">
              Metadata is not loaded yet. Make sure the FastAPI backend is running on port 8000.
            </div>
          ) : activeTab === 'coverage' ? (
            <div>
              <h2 className="text-base font-bold text-slate-900">
                Catalogue Eligibility &amp; Verification Coverage
              </h2>
              <p className="mt-1 text-xs text-slate-500">
                Per-shop, per-slot counts showing verified eligible parts vs excluded items (never treating missing specs as zero).
              </p>

              <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-3.5 py-2.5">Shop</th>
                      <th className="px-3.5 py-2.5">Slot</th>
                      <th className="px-3 py-2.5 text-right">Listed</th>
                      <th className="px-3 py-2.5 text-right">Eligible</th>
                      <th className="px-3 py-2.5 text-right">Excluded</th>
                      <th className="px-3.5 py-2.5">Exclusion Reasons</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {coverageRows.map((row) => (
                      <tr key={`${row.shop}-${row.slot}`} className="hover:bg-slate-50/80">
                        <td className="px-3.5 py-2.5 font-medium text-slate-800 whitespace-nowrap">
                          {row.shop}
                        </td>
                        <td className="px-3.5 py-2.5 font-mono-num uppercase text-slate-600">
                          {row.slot}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono-num text-slate-700">
                          {row.listed}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono-num font-semibold text-emerald-700">
                          {row.eligible}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono-num">
                          <span
                            className={
                              row.excluded > 0
                                ? 'rounded-md bg-amber-50 px-1.5 py-0.5 font-semibold text-amber-700'
                                : 'text-slate-400'
                            }
                          >
                            {row.excluded}
                          </span>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-500">{row.exclusion_reasons}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Per-Shop & Metric Benchmark Provenance Coverage (v3.6 Section 24.1.10) */}
              {meta.metric_coverage && meta.metric_coverage.length > 0 && (
                <div className="mt-6">
                  <h3 className="text-sm font-bold text-slate-900">
                    Benchmark Provenance Coverage (Per Shop &amp; Metric)
                  </h3>
                  <p className="mt-1 text-xs text-slate-500">
                    Breakdown of measured, modelled, ML-3 estimated, proxy, and missing benchmark scores.
                  </p>
                  <div className="mt-3 overflow-x-auto rounded-xl border border-slate-200">
                    <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                      <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                        <tr>
                          <th className="px-3 py-2">Shop</th>
                          <th className="px-3 py-2">Metric</th>
                          <th className="px-2.5 py-2 text-right">Measured</th>
                          <th className="px-2.5 py-2 text-right">Modelled</th>
                          <th className="px-2.5 py-2 text-right">Estimated</th>
                          <th className="px-2.5 py-2 text-right">Proxy</th>
                          <th className="px-2.5 py-2 text-right">Missing</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 bg-white font-mono-num">
                        {meta.metric_coverage.map((m) => (
                          <tr key={`${m.shop}-${m.metric}`} className="hover:bg-slate-50/80">
                            <td className="px-3 py-2 font-sans font-medium text-slate-800 whitespace-nowrap">
                              {m.shop}
                            </td>
                            <td className="px-3 py-2 text-slate-700">{m.metric}</td>
                            <td className="px-2.5 py-2 text-right text-emerald-700">{m.measured}</td>
                            <td className="px-2.5 py-2 text-right text-blue-700">{m.modelled}</td>
                            <td className="px-2.5 py-2 text-right">
                              <span
                                className={
                                  m.estimated > 0
                                    ? 'rounded bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-900'
                                    : 'text-slate-400'
                                }
                              >
                                {m.estimated}
                              </span>
                            </td>
                            <td className="px-2.5 py-2 text-right text-slate-500">{m.proxy}</td>
                            <td className="px-2.5 py-2 text-right text-slate-500">{m.missing}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* ML-3 Acceptance Gate Status */}
              {meta.ml3_gates && meta.ml3_gates.length > 0 && (
                <div className="mt-6">
                  <h3 className="text-sm font-bold text-slate-900">ML-3 Model Acceptance Gates</h3>
                  <div className="mt-3 space-y-2.5">
                    {meta.ml3_gates.map((g) => (
                      <div
                        key={`${g.metric}-${g.snapshot_id}`}
                        className={`rounded-xl border p-3.5 text-xs ${
                          g.gate_passed
                            ? 'border-emerald-200 bg-emerald-50/50'
                            : 'border-amber-200 bg-amber-50/50'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="font-mono-num font-bold text-slate-900">
                            {g.metric}{' '}
                            <span className="font-sans font-normal text-slate-500">
                              ({g.chosen_model}, n={g.n_train_all})
                            </span>
                          </div>
                          <span
                            className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                              g.gate_passed
                                ? 'bg-emerald-100 text-emerald-800'
                                : 'bg-amber-200 text-amber-900'
                            }`}
                          >
                            {g.gate_passed ? 'GATE PASSED — ACTIVE' : 'GATE FAILED — NOT APPLIED'}
                          </span>
                        </div>
                        <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 font-mono-num text-[11px] text-slate-700">
                          <span>Newest-gen R²: {g.newgen_r2 != null ? g.newgen_r2.toFixed(4) : '—'}</span>
                          <span>MAE: {g.newgen_mae != null ? g.newgen_mae.toFixed(2) : '—'}</span>
                          <span>MAPE: {g.newgen_mape != null ? `${g.newgen_mape.toFixed(2)}%` : '—'}</span>
                          {g.conformal_q != null && <span>80% Conformal q: ±{g.conformal_q.toFixed(1)}</span>}
                        </div>
                        {g.gate_reasons.length > 0 && (
                          <div className="mt-1 text-[11px] text-amber-900">
                            Reason: {g.gate_reasons.join('; ')}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Model A — Fair Price Acceptance Gates (v3.6 Section 24.2) */}
              {meta.price_model_gates && meta.price_model_gates.length > 0 && (
                <div className="mt-6">
                  <h3 className="text-sm font-bold text-slate-900">
                    Model A — Fair Price Acceptance Gates (Per Slot)
                  </h3>
                  <p className="mt-1 text-xs text-slate-500">
                    {meta.fair_price_disclaimer ??
                      'Expected prices are estimated from these two shops’ own listings; they are not market prices.'}
                  </p>
                  <div className="mt-3 overflow-x-auto rounded-xl border border-slate-200">
                    <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                      <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                        <tr>
                          <th className="px-3 py-2">Slot</th>
                          <th className="px-2.5 py-2 text-right">n</th>
                          <th className="px-2.5 py-2">Model</th>
                          <th className="px-2.5 py-2 text-right">MAPE</th>
                          <th className="px-2.5 py-2 text-right">MAE Gain</th>
                          <th className="px-2.5 py-2 text-right">Log R²</th>
                          <th className="px-3 py-2">Gate</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 bg-white font-mono-num">
                        {meta.price_model_gates.map((g) => (
                          <tr key={g.slot} className="hover:bg-slate-50/80">
                            <td className="px-3 py-2 font-sans font-semibold uppercase text-slate-800">
                              {g.slot}
                            </td>
                            <td className="px-2.5 py-2 text-right text-slate-600">{g.n_train}</td>
                            <td className="px-2.5 py-2 font-sans text-slate-600">
                              {g.skipped ? '—' : (g.chosen_model ?? '—')}
                            </td>
                            <td className="px-2.5 py-2 text-right text-slate-700">
                              {g.mape_mean != null ? `${g.mape_mean.toFixed(1)}%` : '—'}
                            </td>
                            <td className="px-2.5 py-2 text-right text-slate-700">
                              {g.mae_gain_pct != null ? `+${g.mae_gain_pct.toFixed(1)}%` : '—'}
                            </td>
                            <td className="px-2.5 py-2 text-right text-slate-700">
                              {g.log_r2_mean != null ? g.log_r2_mean.toFixed(3) : '—'}
                            </td>
                            <td className="px-3 py-2 font-sans">
                              <span
                                className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                  g.gate_passed
                                    ? 'bg-emerald-100 text-emerald-800'
                                    : g.skipped
                                      ? 'bg-slate-100 text-slate-600'
                                      : 'bg-amber-100 text-amber-900'
                                }`}
                              >
                                {g.gate_passed ? 'PASS' : g.skipped ? 'SKIPPED' : 'FAIL'}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div>
              <h2 className="text-base font-bold text-slate-900">Beginner Hardware Guide</h2>
              <p className="mt-1 text-xs text-slate-500">
                Plain-language explanations of every PC component and key concepts used across SmartBuildLK.
              </p>

              <div className="mt-4 space-y-3">
                {helpEntries.map(([topic, description]) => (
                  <div
                    key={topic}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-4"
                  >
                    <h3 className="text-sm font-semibold text-slate-900">{topic}</h3>
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">{description}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
