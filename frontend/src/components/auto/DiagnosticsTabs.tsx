import { lazy, Suspense, useState } from 'react';
import {
  Activity,
  BarChart3,
  CheckCircle2,
  FileText,
  Scale,
  ShieldCheck,
  Store,
  Zap,
} from 'lucide-react';
import type {
  RecommendationResponse,
  ShopId,
  ShopRecommendationDto,
} from '../../types/api';
import {
  balanceLabelMeta,
  formatLkr,
  formatWatts,
  psuBandClasses,
  ruleStatusClasses,
} from '../../utils/format';

const AutoChartsPanel = lazy(() =>
  import('./AutoChartsPanel').then((m) => ({ default: m.AutoChartsPanel })),
);

type DiagnosticTab = 'compatibility' | 'power' | 'balance' | 'shops' | 'charts' | 'explanations';

interface DiagnosticsTabsProps {
  recommendation: RecommendationResponse;
  activeShop: ShopId;
  activeResult: ShopRecommendationDto;
  powerDisclaimer: string;
  onSelectShop: (shop: ShopId) => void;
}

const TABS: Array<{ key: DiagnosticTab; label: string; icon: typeof ShieldCheck }> = [
  { key: 'charts', label: 'Charts', icon: BarChart3 },
  { key: 'power', label: 'Power & Thermal', icon: Zap },
  { key: 'balance', label: 'Balance', icon: Scale },
  { key: 'shops', label: 'Shops', icon: Store },
  { key: 'compatibility', label: 'Compatibility', icon: ShieldCheck },
  { key: 'explanations', label: 'Explanations', icon: FileText },
];

export function DiagnosticsTabs({
  recommendation,
  activeShop,
  activeResult,
  powerDisclaimer,
  onSelectShop,
}: DiagnosticsTabsProps) {
  const [tab, setTab] = useState<DiagnosticTab>('charts');

  const rules = activeResult.rules;
  const passCount = rules.filter((r) => r.status === 'pass').length;
  const warnCount = rules.filter((r) => r.status === 'warning').length;
  const failCount = rules.filter((r) => r.status === 'fail' || r.status === 'unverified').length;

  const build = activeResult.build;
  const psuPart = build?.parts_by_slot.psu;
  const psuRatedW =
    typeof psuPart?.specs.rated_wattage_w === 'number' ? psuPart.specs.rated_wattage_w : null;
  const psuLoad = activeResult.psu_load;
  const psuStyle = psuLoad ? psuBandClasses(psuLoad.band) : null;

  // CPU & GPU balance metrics for Balance tab display (Section 8.4)
  const cpuPart = build?.parts_by_slot.cpu;
  const gpuPart = build?.parts_by_slot.gpu;
  const isGaming = recommendation.request.uses.includes('gaming');
  const cpuMetricKey = isGaming ? 'cpu_gaming' : 'cpu_mt';
  const gpuMetricKey = isGaming ? 'gpu_gaming' : 'gpu_compute';
  const cpuMetric = cpuPart?.metrics[cpuMetricKey];
  const gpuMetric = gpuPart?.metrics[gpuMetricKey];

  return (
    <section className="rounded-2xl border border-slate-200 bg-white shadow-2xs overflow-hidden">
      {/* Tab bar */}
      <div
        role="tablist"
        aria-label="Build diagnostics"
        className="flex overflow-x-auto border-b border-slate-200 bg-slate-50/70 px-3 pt-2.5 gap-1"
      >
        {TABS.map((t) => {
          const Icon = t.icon;
          const active = tab === t.key;
          return (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(t.key)}
              className={`inline-flex min-h-[36px] items-center gap-1.5 whitespace-nowrap rounded-t-xl border-x border-t px-3.5 py-2 text-xs font-semibold transition ${
                active
                  ? 'border-slate-200 bg-white text-blue-700 -mb-px'
                  : 'border-transparent text-slate-600 hover:bg-slate-100/70 hover:text-slate-900'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{t.label}</span>
              {t.key === 'compatibility' && (
                <span
                  className={`ml-1 rounded-full px-1.5 py-0.2 font-mono-num text-[10px] ${
                    failCount > 0
                      ? 'bg-rose-100 text-rose-700'
                      : warnCount > 0
                        ? 'bg-amber-100 text-amber-800'
                        : 'bg-emerald-100 text-emerald-700'
                  }`}
                >
                  {passCount}/{rules.length}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Tab content */}
      <div role="tabpanel" className="min-w-0 p-4 sm:p-5">
        {/* 1. Compatibility (R1-R13) */}
        {tab === 'compatibility' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Compatibility Verification (R1–R13)
                </h3>
                <p className="text-xs text-slate-500">
                  Evaluated strictly against verified physical specs in {activeResult.shop_display}.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs font-mono-num">
                <span className="rounded-full bg-emerald-50 px-2.5 py-1 font-semibold text-emerald-700 border border-emerald-200">
                  {passCount} Pass
                </span>
                {warnCount > 0 && (
                  <span className="rounded-full bg-amber-50 px-2.5 py-1 font-semibold text-amber-800 border border-amber-200">
                    {warnCount} Warning
                  </span>
                )}
                {failCount > 0 && (
                  <span className="rounded-full bg-rose-50 px-2.5 py-1 font-semibold text-rose-700 border border-rose-200">
                    {failCount} Fail / Unverified
                  </span>
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
              {rules.map((r) => {
                const st = ruleStatusClasses(r.status);
                return (
                  <div
                    key={r.rule_id}
                    className={`flex items-start gap-3 rounded-xl border p-3 ${st.card}`}
                  >
                    <span
                      className={`mt-0.5 shrink-0 rounded-md border px-2 py-0.5 font-mono-num text-[11px] font-bold ${st.badge}`}
                    >
                      {r.rule_id}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-bold tracking-wide text-slate-700">
                          {st.label}
                        </span>
                      </div>
                      <p className="mt-0.5 text-xs leading-relaxed text-slate-700">{r.reason}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 2. Power & Thermal */}
        {tab === 'power' && (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="text-xs font-medium text-slate-500">Estimated Peak Draw</div>
                <div className="mt-1 font-mono-num text-2xl font-bold text-slate-900">
                  {formatWatts(activeResult.peak_w)}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  CPU + GPU + 50 W base{build?.storage_mode === 'ssd_hdd' ? ' + 10 W HDD' : ''}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="text-xs font-medium text-slate-500">Selected PSU Capacity</div>
                <div className="mt-1 font-mono-num text-2xl font-bold text-slate-900">
                  {formatWatts(psuRatedW)}
                </div>
                <div className="mt-0.5 truncate text-[11px] text-slate-500">
                  {psuPart?.name ?? '—'}
                </div>
              </div>
              <div className="rounded-xl border border-blue-200 bg-blue-50/50 p-4">
                <div className="text-xs font-medium text-blue-800">Recommended PSU (1.3×)</div>
                <div className="mt-1 font-mono-num text-2xl font-bold text-blue-700">
                  {formatWatts(activeResult.recommended_psu_w)}
                </div>
                <div className="mt-0.5 text-[11px] text-blue-700/80">
                  Standard size with 30% headroom
                </div>
              </div>
            </div>

            {psuLoad && psuStyle && (
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
                    <Activity className="h-4 w-4 text-blue-600" />
                    <span>PSU Load Meter</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono-num text-sm font-bold text-slate-900">
                      {psuLoad.load_pct.toFixed(1)}%
                    </span>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${psuStyle.pill}`}
                    >
                      {psuStyle.label}
                    </span>
                  </div>
                </div>
                <div className="mt-3 h-3 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${psuStyle.bar}`}
                    style={{ width: `${Math.min(100, Math.max(3, psuLoad.load_pct))}%` }}
                  />
                </div>
                <div className="mt-1.5 flex justify-between font-mono-num text-[10px] text-slate-400">
                  <span>0%</span>
                  <span>60% (Green)</span>
                  <span>80% (Amber)</span>
                  <span>100% (Max)</span>
                </div>
              </div>
            )}

            {activeResult.thermal_balance_note && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="text-xs font-bold text-slate-900">Air Cooler &amp; Thermal Balance (R7 / R12)</div>
                <p className="mt-1 text-xs leading-relaxed text-slate-700">
                  {activeResult.thermal_balance_note}
                </p>
              </div>
            )}

            <p className="text-[11px] italic text-slate-500">{powerDisclaimer}</p>
          </div>
        )}

        {/* 3. Balance (CPU-GPU, Platform R11, Thermal R12, Chassis R13) */}
        {tab === 'balance' && (
          <div className="space-y-4">
            {activeResult.balance ? (
              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">
                      CPU–GPU Performance Balance (Relative to Two-Shop Stock)
                    </h3>
                    <p className="text-xs text-slate-500">
                      Transparent percentile-gap heuristic (±30 pts) — not a measured FPS bottleneck percentage.
                    </p>
                  </div>
                  <span
                    className={`rounded-full border px-3 py-1 text-xs font-bold ${
                      balanceLabelMeta(activeResult.balance.label).pill
                    }`}
                  >
                    {balanceLabelMeta(activeResult.balance.label).title} (
                    {activeResult.balance.gap_pct_pts > 0 ? '+' : ''}
                    {activeResult.balance.gap_pct_pts} pts)
                  </span>
                </div>

                <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="rounded-lg border border-slate-200 bg-white p-3">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-slate-700">CPU ({cpuMetricKey})</span>
                      <span className="font-mono-num font-bold text-blue-700">
                        {cpuMetric?.percentile != null ? `P${Math.round(cpuMetric.percentile)}` : '—'}
                      </span>
                    </div>
                    <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-blue-600"
                        style={{ width: `${Math.min(100, Math.max(0, cpuMetric?.percentile ?? 0))}%` }}
                      />
                    </div>
                    <div className="mt-1.5 break-words text-[11px] text-slate-500">
                      {cpuPart?.name} &bull; Raw score:{' '}
                      <span className="font-mono-num font-semibold text-slate-700">
                        {cpuMetric?.score != null ? Number(cpuMetric.score).toFixed(1) : '—'}
                      </span>{' '}
                      {cpuMetric?.type === 'estimated' && (
                        <span
                          title="This processor has no published render benchmark. The score was estimated by a regression model; 80% of similar estimates fall inside this range."
                          className="mr-1 inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900"
                        >
                          Estimated by ML
                          {cpuMetric.est_low != null && cpuMetric.est_high != null && (
                            <span className="font-mono-num">
                              ({Number(cpuMetric.est_low).toFixed(1)}–{Number(cpuMetric.est_high).toFixed(1)})
                            </span>
                          )}
                        </span>
                      )}
                      ({cpuMetric?.tier_label ?? 'n/a'} tier, percentile bands)
                    </div>
                  </div>

                  <div className="rounded-lg border border-slate-200 bg-white p-3">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-slate-700">GPU ({gpuMetricKey})</span>
                      <span className="font-mono-num font-bold text-blue-700">
                        {gpuMetric?.percentile != null ? `P${Math.round(gpuMetric.percentile)}` : '—'}
                      </span>
                    </div>
                    <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-indigo-600"
                        style={{ width: `${Math.min(100, Math.max(0, gpuMetric?.percentile ?? 0))}%` }}
                      />
                    </div>
                    <div className="mt-1.5 break-words text-[11px] text-slate-500">
                      {gpuPart?.name} &bull; Raw score:{' '}
                      <span className="font-mono-num font-semibold text-slate-700">
                        {gpuMetric?.score != null ? Math.round(gpuMetric.score) : '—'}
                      </span>{' '}
                      ({gpuMetric?.tier_label ?? 'n/a'} tier, percentile bands)
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600">
                CPU–GPU balance indicator applies to Gaming and Video Editing builds with a dedicated GPU.
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs font-bold text-slate-900">Platform Balance (R11)</div>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                  {activeResult.platform_balance_note || 'No platform note available.'}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs font-bold text-slate-900">Thermal Balance (R12)</div>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                  {activeResult.thermal_balance_note || 'No thermal note available.'}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs font-bold text-slate-900">Chassis Balance (R13)</div>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                  {activeResult.chassis_balance_note || 'No chassis note available.'}
                </p>
              </div>
            </div>
          </div>
        )}

        {/* 4. Shops Comparison */}
        {tab === 'shops' && (
          <div className="space-y-4">
            <div className="rounded-xl border border-blue-200 bg-blue-50/60 p-4 text-xs text-blue-950">
              <span className="font-bold">Two-Shop Rule Decision: </span>
              {recommendation.choice_reason}
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {(['shop_a', 'shop_b'] as ShopId[]).map((sid) => {
                const res = recommendation.results_by_shop[sid];
                if (!res) return null;
                const isViewing = activeShop === sid;
                const isWinner = recommendation.chosen_shop === sid;
                return (
                  <div
                    key={sid}
                    className={`rounded-xl border p-4 transition ${
                      isViewing
                        ? 'border-blue-500 bg-blue-50/30 ring-1 ring-blue-200'
                        : 'border-slate-200 bg-white'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <h4 className="text-sm font-bold text-slate-900">{res.shop_display}</h4>
                        {isWinner && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                            <CheckCircle2 className="h-3 w-3" />
                            Recommended
                          </span>
                        )}
                      </div>
                      <span className="font-mono-num text-[11px] text-slate-500">
                        {res.price_date}
                      </span>
                    </div>

                    {res.build ? (
                      <div className="mt-3 space-y-2 text-xs">
                        <div className="flex items-baseline justify-between">
                          <span className="text-slate-500">Total Price</span>
                          <span className="font-mono-num text-lg font-bold text-slate-900">
                            {formatLkr(res.build.total_price_lkr)}
                          </span>
                        </div>
                        <div className="flex items-center justify-between">
                          <span className="text-slate-500">Suitability Score</span>
                          <span className="font-mono-num font-semibold text-blue-700">
                            {res.suitability_pct != null ? `${res.suitability_pct.toFixed(1)}%` : '—'}
                          </span>
                        </div>
                        <div className="flex items-center justify-between gap-2 min-w-0">
                          <span className="shrink-0 text-slate-500">CPU</span>
                          <span className="min-w-0 truncate pl-2 text-right font-medium text-slate-800">
                            {res.build.parts_by_slot.cpu?.name ?? '—'}
                          </span>
                        </div>
                        <div className="flex items-center justify-between gap-2 min-w-0">
                          <span className="shrink-0 text-slate-500">GPU</span>
                          <span className="min-w-0 truncate pl-2 text-right font-medium text-slate-800">
                            {res.build.parts_by_slot.gpu?.name ?? 'Integrated Graphics'}
                          </span>
                        </div>

                        <button
                          type="button"
                          disabled={isViewing}
                          onClick={() => onSelectShop(sid)}
                          className={`mt-3 w-full rounded-lg px-3 py-2 text-xs font-semibold transition ${
                            isViewing
                              ? 'bg-blue-600/10 text-blue-700 cursor-default'
                              : 'bg-slate-900 text-white hover:bg-slate-800'
                          }`}
                        >
                          {isViewing ? 'Currently Viewing This Build' : `View ${res.shop_display} Build`}
                        </button>
                      </div>
                    ) : (
                      <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                        Could not form a feasible build: {res.blocking.join('; ') || 'No valid build.'}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 5. Charts (Recharts Data Science Analytics — lazy-loaded) */}
        {tab === 'charts' && build && (
          <Suspense
            fallback={
              <div className="space-y-4 animate-pulse" aria-busy="true">
                <div className="h-64 rounded-xl border border-slate-200 bg-slate-50" />
                <div className="h-80 rounded-xl border border-slate-200 bg-slate-50" />
              </div>
            }
          >
            <AutoChartsPanel request={recommendation.request} />
          </Suspense>
        )}

        {/* 6. Plain-Language Explanations */}
        {tab === 'explanations' && (
          <div className="space-y-4">
            {activeResult.dropped_preferences.length > 0 && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
                <div className="font-bold">Relaxed Preferences</div>
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  {activeResult.dropped_preferences.map((dp) => (
                    <li key={dp}>{dp}</li>
                  ))}
                </ul>
              </div>
            )}

            {activeResult.changes.length > 0 && (
              <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4 text-xs text-blue-950">
                <div className="font-bold">Recent Auto-Fix / Fallback Notes</div>
                <ul className="mt-1 list-disc space-y-1 pl-4">
                  {activeResult.changes.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              </div>
            )}

            <div className="space-y-2.5">
              {recommendation.explanations.map((line, i) => (
                <div
                  key={`${i}-${line.slice(0, 24)}`}
                  className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5 text-xs leading-relaxed text-slate-700"
                >
                  {line}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
