import { useEffect, useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Award, Loader2, Play, Sparkles, TrendingUp } from 'lucide-react';
import {
  getAnalyticsPareto,
  getAnalyticsShopPrices,
  postAnalyticsBudgetSensitivity,
} from '../../api/client';
import type {
  AutoRequestPayload,
  BudgetSensitivityResponse,
  BuildDto,
  MetricKey,
  ParetoResponse,
  ParetoRowDto,
  ShopPricesResponse,
} from '../../types/api';
import { formatLkr, formatLkrShort } from '../../utils/format';

interface AutoChartsPanelProps {
  build: BuildDto;
  request: AutoRequestPayload;
}

const METRIC_OPTIONS: Array<{ key: MetricKey; label: string; group: 'CPU' | 'GPU' }> = [
  { key: 'cpu_gaming', label: 'CPU Gaming (FPSHQ)', group: 'CPU' },
  { key: 'cpu_mt', label: 'CPU Multi-Thread (Blender)', group: 'CPU' },
  { key: 'gpu_gaming', label: 'GPU Gaming (FPSHQ)', group: 'GPU' },
  { key: 'gpu_compute', label: 'GPU Compute (Blender)', group: 'GPU' },
];

interface ParetoChartDatum extends ParetoRowDto {
  frontier_score: number | null;
  gem_score: number | null;
  fair_score: number | null;
  outlier_score: number | null;
}

function ParetoTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: ParetoChartDatum }>;
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload;
  if (!row) return null;

  return (
    <div className="max-w-xs rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg">
      <div className="font-bold text-slate-900 leading-snug">{row.name}</div>
      <div className="mt-1 flex flex-wrap items-center gap-1.5">
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">
          {row.shop_display}
        </span>
        <span
          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
            row.value_label === 'Undervalued Gem'
              ? 'bg-emerald-100 text-emerald-800'
              : row.value_label === 'Overpriced Outlier'
                ? 'bg-rose-100 text-rose-800'
                : 'bg-blue-100 text-blue-800'
          }`}
        >
          {row.value_label}
        </span>
        {row.is_pareto && (
          <span className="rounded bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
            Pareto Optimal
          </span>
        )}
      </div>
      <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 font-mono-num text-[11px] text-slate-600">
        <span>Price:</span>
        <span className="text-right font-semibold text-slate-900">{formatLkr(row.price_lkr)}</span>
        <span>Score:</span>
        <span className="text-right font-semibold text-slate-900">{Math.round(row.score)}</span>
        <span>Percentile / Tier:</span>
        <span className="text-right">
          {row.percentile != null ? `P${Math.round(row.percentile)}` : '—'} ({row.tier_label})
        </span>
        <span>Value z-score:</span>
        <span className="text-right">{row.z_score != null ? `${row.z_score > 0 ? '+' : ''}${row.z_score.toFixed(2)}σ` : '—'}</span>
      </div>
    </div>
  );
}

export function AutoChartsPanel({ build, request }: AutoChartsPanelProps) {
  const [selectedMetric, setSelectedMetric] = useState<MetricKey>('gpu_gaming');
  const [paretoCache, setParetoCache] = useState<Partial<Record<MetricKey, ParetoResponse>>>({});
  const [paretoLoading, setParetoLoading] = useState(false);
  const [paretoError, setParetoError] = useState<string | null>(null);

  const [sensitivity, setSensitivity] = useState<BudgetSensitivityResponse | null>(null);
  const [sensitivitySig, setSensitivitySig] = useState<string>('');
  const [sensitivityLoading, setSensitivityLoading] = useState(false);
  const [sensitivityError, setSensitivityError] = useState<string | null>(null);

  const [shopPrices, setShopPrices] = useState<ShopPricesResponse | null>(null);
  const [shopPricesLoading, setShopPricesLoading] = useState(false);
  const [shopSlotFilter, setShopSlotFilter] = useState<string>('all');

  const reqSignature = JSON.stringify({
    uses: request.uses,
    resolution: request.resolution,
    storage_mode: request.storage_mode,
    cpu_brand: request.cpu_brand,
    gpu_brand: request.gpu_brand,
    ssd_size_gb: request.ssd_size_gb,
    hdd_size_gb: request.hdd_size_gb,
    style: request.style,
    budget_lkr: request.budget_lkr,
  });

  // Load Pareto data per selected metric (cached per metric)
  useEffect(() => {
    if (paretoCache[selectedMetric]) return;
    let cancelled = false;
    setParetoLoading(true);
    setParetoError(null);
    getAnalyticsPareto(selectedMetric)
      .then((res) => {
        if (!cancelled) {
          setParetoCache((prev) => ({ ...prev, [selectedMetric]: res }));
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setParetoError(err instanceof Error ? err.message : 'Failed to load Pareto data.');
      })
      .finally(() => {
        if (!cancelled) setParetoLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedMetric, paretoCache]);

  // Load paired shop prices once
  useEffect(() => {
    if (shopPrices) return;
    let cancelled = false;
    setShopPricesLoading(true);
    getAnalyticsShopPrices()
      .then((res) => {
        if (!cancelled) setShopPrices(res);
      })
      .catch(() => {
        // Handled gracefully in UI
      })
      .finally(() => {
        if (!cancelled) setShopPricesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [shopPrices]);

  const handleRunSensitivity = async () => {
    setSensitivityLoading(true);
    setSensitivityError(null);
    try {
      const res = await postAnalyticsBudgetSensitivity({ request, max_points: 9 });
      setSensitivity(res);
      setSensitivitySig(reqSignature);
    } catch (err) {
      setSensitivityError(err instanceof Error ? err.message : 'Budget sensitivity solve failed.');
    } finally {
      setSensitivityLoading(false);
    }
  };

  // 1. Budget Split data
  const budgetSplitData = useMemo(() => {
    const total = Math.max(1, build.total_price_lkr);
    return [...build.parts]
      .sort((a, b) => b.price_lkr - a.price_lkr)
      .map((p) => ({
        slot: p.slot_label,
        name: p.name,
        price_lkr: p.price_lkr,
        share_pct: Number(((100 * p.price_lkr) / total).toFixed(1)),
      }));
  }, [build]);

  // 2. Pareto chart data (strictly separate CPU or GPU metric, positive prices only)
  const activePareto = paretoCache[selectedMetric] ?? null;
  const paretoChartData: ParetoChartDatum[] = useMemo(() => {
    if (!activePareto) return [];
    return activePareto.rows
      .filter((r) => r.price_lkr > 0 && r.score != null)
      .sort((a, b) => a.price_lkr - b.price_lkr)
      .map((r) => ({
        ...r,
        frontier_score: r.is_pareto ? r.score : null,
        gem_score: r.value_label === 'Undervalued Gem' ? r.score : null,
        fair_score: r.value_label === 'Fair Value' ? r.score : null,
        outlier_score: r.value_label === 'Overpriced Outlier' ? r.score : null,
      }));
  }, [activePareto]);

  // 4. Shop Price Comparison stats & top-15 difference bars
  const shopPriceSummary = useMemo(() => {
    if (!shopPrices) return null;
    const filtered =
      shopSlotFilter === 'all'
        ? shopPrices.rows
        : shopPrices.rows.filter((r) => r.slot === shopSlotFilter);
    const identicalCount = filtered.filter((r) => r.cheaper_shop === 'identical').length;
    const shopACheaper = filtered.filter((r) => r.cheaper_shop === 'shop_a').length;
    const shopBCheaper = filtered.filter((r) => r.cheaper_shop === 'shop_b').length;
    const flaggedCount = filtered.filter((r) => r.price_flag).length;
    const topDiffs = [...filtered]
      .filter((r) => r.diff_lkr !== 0)
      .sort((a, b) => Math.abs(b.diff_lkr) - Math.abs(a.diff_lkr))
      .slice(0, 14)
      .map((r) => ({
        ...r,
        short_name: r.name.length > 34 ? `${r.name.slice(0, 32)}…` : r.name,
      }));
    const slots = Array.from(new Set(shopPrices.rows.map((r) => r.slot)));
    return {
      total: filtered.length,
      identicalCount,
      identicalPct: filtered.length ? ((100 * identicalCount) / filtered.length).toFixed(1) : '0.0',
      shopACheaper,
      shopBCheaper,
      flaggedCount,
      topDiffs,
      slots,
    };
  }, [shopPrices, shopSlotFilter]);

  const sensitivityStale = sensitivity !== null && sensitivitySig !== reqSignature;

  return (
    <div className="space-y-6">
      {/* Chart 1: Budget Split */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-slate-900">Build Budget Split</h3>
            <p className="text-xs text-slate-500">
              Cost allocation across the active build in {build.shop_display} (n = {budgetSplitData.length} parts, total {formatLkr(build.total_price_lkr)}).
            </p>
          </div>
          <span className="rounded-full bg-slate-100 px-2.5 py-1 font-mono-num text-[11px] font-semibold text-slate-600">
            n = {budgetSplitData.length}
          </span>
        </div>

        <div className="mt-4 h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={budgetSplitData}
              layout="vertical"
              margin={{ top: 4, right: 24, left: 16, bottom: 4 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" horizontal={false} />
              <XAxis
                type="number"
                tickFormatter={formatLkrShort}
                tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
              />
              <YAxis
                type="category"
                dataKey="slot"
                width={132}
                tick={{ fontSize: 11, fill: '#334155', fontWeight: 600 }}
              />
              <Tooltip
                content={({ active, payload }) => {
                  if (!active || !payload?.length) return null;
                  const d = payload[0]?.payload as (typeof budgetSplitData)[number];
                  return (
                    <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg">
                      <div className="font-bold text-slate-900">{d.slot}</div>
                      <div className="mt-0.5 text-slate-600">{d.name}</div>
                      <div className="mt-1.5 font-mono-num font-semibold text-blue-700">
                        {formatLkr(d.price_lkr)} ({d.share_pct}%)
                      </div>
                    </div>
                  );
                }}
              />
              <Bar dataKey="price_lkr" radius={[0, 6, 6, 0]} fill="#2563EB" barSize={20} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      {/* Chart 2: Pareto Efficiency Frontier & Value Outliers */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Award className="h-4 w-4 text-blue-600" />
              <h3 className="text-sm font-bold text-slate-900">
                Pareto Efficiency Frontier &amp; Value Outliers
              </h3>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Strictly separate CPU &amp; GPU scales (Section 6). Log-linear price–score trend with ±
              {activePareto?.z_threshold ?? 1.0}σ residual anomaly bands (price snapshot only — no market-trend claims).
            </p>
          </div>
          {activePareto && (
            <span className="rounded-full bg-slate-100 px-2.5 py-1 font-mono-num text-[11px] font-semibold text-slate-600">
              n = {activePareto.count} stocked {activePareto.category.toUpperCase()}s
            </span>
          )}
        </div>

        {/* Metric selector pills */}
        <div className="mt-3 flex flex-wrap gap-1.5">
          {METRIC_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              type="button"
              onClick={() => setSelectedMetric(opt.key)}
              className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                selectedMetric === opt.key
                  ? 'border-blue-600 bg-blue-600 text-white'
                  : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-blue-300 hover:bg-blue-50'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        {paretoLoading ? (
          <div className="mt-6 flex h-72 items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
            <span>Computing Pareto frontier &amp; log-linear value residuals…</span>
          </div>
        ) : paretoError ? (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
            {paretoError}
          </div>
        ) : (
          <>
            <div className="mt-4 h-80 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart
                  data={paretoChartData}
                  margin={{ top: 12, right: 20, left: 8, bottom: 16 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis
                    type="number"
                    dataKey="price_lkr"
                    domain={['dataMin', 'dataMax']}
                    tickFormatter={formatLkrShort}
                    tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
                    label={{
                      value: 'Lowest Shop Price (LKR)',
                      position: 'insideBottom',
                      offset: -8,
                      style: { fontSize: 11, fill: '#475569' },
                    }}
                  />
                  <YAxis
                    type="number"
                    tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
                    label={{
                      value: 'Benchmark Score',
                      angle: -90,
                      position: 'insideLeft',
                      style: { fontSize: 11, fill: '#475569' },
                    }}
                  />
                  <Tooltip content={<ParetoTooltip />} />
                  <Legend wrapperStyle={{ fontSize: '11px', paddingTop: '8px' }} />
                  <Line
                    name="Pareto Frontier"
                    type="monotone"
                    dataKey="frontier_score"
                    connectNulls
                    stroke="#2563EB"
                    strokeWidth={2.25}
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Line
                    name="Log-Linear Trend"
                    type="monotone"
                    dataKey="trend_score"
                    connectNulls
                    stroke="#64748B"
                    strokeWidth={1.5}
                    strokeDasharray="5 5"
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Scatter name="Undervalued Gem" dataKey="gem_score" fill="#059669" />
                  <Scatter name="Fair Value" dataKey="fair_score" fill="#3B82F6" />
                  <Scatter name="Overpriced Outlier" dataKey="outlier_score" fill="#DC2626" />
                </ComposedChart>
              </ResponsiveContainer>
            </div>

            {/* Compact Top Undervalued Gems Table */}
            {activePareto && activePareto.top_gems.length > 0 && (
              <div className="mt-4 rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-3.5">
                <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-900">
                  <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
                  <span>Top Undervalued Gems ({activePareto.top_gems.length})</span>
                </div>
                <div className="mt-2 overflow-x-auto">
                  <table className="min-w-full text-left text-xs">
                    <thead className="border-b border-emerald-200/70 text-[11px] text-emerald-900/70">
                      <tr>
                        <th className="py-1.5 pr-3">Product</th>
                        <th className="py-1.5 pr-3">Shop</th>
                        <th className="py-1.5 pr-3 text-right">Price</th>
                        <th className="py-1.5 pr-3 text-right">Score</th>
                        <th className="py-1.5 text-right">Residual z</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-emerald-100">
                      {activePareto.top_gems.slice(0, 6).map((g) => (
                        <tr key={`${g.name}-${g.shop}`}>
                          <td className="py-1.5 pr-3 font-medium text-slate-900">
                            {g.name}
                            {g.is_pareto && (
                              <span className="ml-1.5 rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800">
                                Pareto
                              </span>
                            )}
                          </td>
                          <td className="py-1.5 pr-3 text-slate-600">{g.shop_display}</td>
                          <td className="py-1.5 pr-3 text-right font-mono-num text-slate-800">
                            {formatLkr(g.price_lkr)}
                          </td>
                          <td className="py-1.5 pr-3 text-right font-mono-num font-semibold text-slate-900">
                            {Math.round(g.score)}
                          </td>
                          <td className="py-1.5 text-right font-mono-num font-semibold text-emerald-700">
                            +{g.z_score?.toFixed(2)}σ
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </>
        )}
      </section>

      {/* Chart 3: On-Demand Live Budget Sensitivity & Diminishing Returns ("Sweet Spot") */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-blue-600" />
              <h3 className="text-sm font-bold text-slate-900">
                Live Budget Sensitivity &amp; Diminishing Returns (&ldquo;Sweet Spot&rdquo;) Curve
              </h3>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Runs deterministic CP-SAT solves across up to 9 budgets for your active request and detects the Kneedle elbow point.
            </p>
          </div>
          <button
            type="button"
            disabled={sensitivityLoading}
            onClick={() => void handleRunSensitivity()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white shadow-2xs transition hover:bg-blue-700 disabled:opacity-50"
          >
            {sensitivityLoading ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>Solving Budget Steps…</span>
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" />
                <span>
                  {sensitivity && !sensitivityStale
                    ? 'Re-run Sensitivity'
                    : 'Run Budget Sensitivity Analysis'}
                </span>
              </>
            )}
          </button>
        </div>

        {sensitivityError && (
          <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
            {sensitivityError}
          </div>
        )}

        {sensitivityStale && (
          <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            Your sidebar request changed since this curve was computed. Click{' '}
            <strong>Run Budget Sensitivity Analysis</strong> to refresh.
          </div>
        )}

        {sensitivity && sensitivity.points.length > 0 ? (
          <div className="mt-4 space-y-4">
            {sensitivity.sweet_spot && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-xs">
                <div>
                  <span className="font-bold text-emerald-900">Detected Sweet Spot (Kneedle Elbow): </span>
                  <span className="font-mono-num font-bold text-emerald-700">
                    {formatLkr(sensitivity.sweet_spot.budget_lkr)}
                  </span>{' '}
                  <span className="text-emerald-800">
                    ({sensitivity.sweet_spot.suitability_pct.toFixed(1)}% suitability at{' '}
                    {sensitivity.sweet_spot.chosen_shop_display})
                  </span>
                </div>
                <span className="font-mono-num text-[11px] text-emerald-700">
                  n = {sensitivity.points.length} budget points
                </span>
              </div>
            )}

            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={sensitivity.points}
                  margin={{ top: 16, right: 24, left: 8, bottom: 16 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis
                    type="number"
                    dataKey="budget_lkr"
                    domain={['dataMin', 'dataMax']}
                    tickFormatter={formatLkrShort}
                    tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
                  />
                  <YAxis
                    domain={[0, 100]}
                    unit="%"
                    tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
                  />
                  <Tooltip
                    content={({ active, payload }) => {
                      if (!active || !payload?.length) return null;
                      const pt = payload[0]?.payload as (typeof sensitivity.points)[number];
                      return (
                        <div className="max-w-xs rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg">
                          <div className="font-mono-num font-bold text-slate-900">
                            Budget: {formatLkr(pt.budget_lkr)}
                          </div>
                          <div className="mt-1 space-y-0.5 text-[11px] text-slate-600">
                            <div>
                              Suitability:{' '}
                              <strong className="font-mono-num text-blue-700">
                                {pt.suitability_pct.toFixed(1)}%
                              </strong>{' '}
                              ({pt.chosen_shop_display})
                            </div>
                            <div>CPU: {pt.cpu_name}</div>
                            <div>GPU: {pt.gpu_name}</div>
                            <div>
                              RAM / SSD: <span className="font-mono-num">{pt.ram_gb} GB / {pt.ssd_gb} GB</span>
                            </div>
                            <div className="pt-1 text-emerald-700 font-medium">{pt.key_upgrade}</div>
                          </div>
                        </div>
                      );
                    }}
                  />
                  <ReferenceLine
                    x={sensitivity.current_budget_lkr}
                    stroke="#0F172A"
                    strokeDasharray="4 4"
                    label={{
                      value: 'Current',
                      position: 'top',
                      fill: '#0F172A',
                      fontSize: 11,
                      fontWeight: 600,
                    }}
                  />
                  <Line
                    type="monotone"
                    dataKey="suitability_pct"
                    name="Suitability (%)"
                    stroke="#2563EB"
                    strokeWidth={2.5}
                    dot={{ r: 4, fill: '#2563EB', strokeWidth: 0 }}
                    activeDot={{ r: 6 }}
                  />
                  {sensitivity.sweet_spot && (
                    <ReferenceDot
                      x={sensitivity.sweet_spot.budget_lkr}
                      y={sensitivity.sweet_spot.suitability_pct}
                      r={7}
                      fill="#059669"
                      stroke="#FFFFFF"
                      strokeWidth={2}
                    />
                  )}
                </LineChart>
              </ResponsiveContainer>
            </div>

            {/* Hardware Upgrade Transitions Table */}
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold text-slate-500">
                  <tr>
                    <th className="px-3 py-2">Budget</th>
                    <th className="px-3 py-2 text-right">Suitability</th>
                    <th className="px-3 py-2 text-right">Gain / 100k</th>
                    <th className="px-3 py-2">Shop</th>
                    <th className="px-3 py-2">Key Hardware Upgrade</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {sensitivity.points.map((pt) => {
                    const isSweet = sensitivity.sweet_spot?.budget_lkr === pt.budget_lkr;
                    return (
                      <tr key={pt.budget_lkr} className={isSweet ? 'bg-emerald-50/50' : ''}>
                        <td className="px-3 py-2 font-mono-num font-semibold text-slate-900 whitespace-nowrap">
                          {formatLkr(pt.budget_lkr)}
                          {isSweet && (
                            <span className="ml-1.5 rounded bg-emerald-100 px-1.5 py-0.5 font-sans text-[10px] font-bold text-emerald-800">
                              Sweet Spot
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right font-mono-num font-semibold text-blue-700">
                          {pt.suitability_pct.toFixed(1)}%
                        </td>
                        <td className="px-3 py-2 text-right font-mono-num text-slate-600">
                          {pt.marginal_gain_per_100k != null
                            ? `+${pt.marginal_gain_per_100k.toFixed(1)} pts`
                            : '—'}
                        </td>
                        <td className="px-3 py-2 text-slate-600 whitespace-nowrap">
                          {pt.chosen_shop_display}
                        </td>
                        <td className="px-3 py-2 text-slate-700">{pt.key_upgrade}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-6 text-center text-xs text-slate-500">
            Click <strong>Run Budget Sensitivity Analysis</strong> above to compute diminishing returns across budget tiers on demand (kept on-demand so initial Auto Build stays instant).
          </div>
        )}
      </section>

      {/* Chart 4: Paired Shop Price Comparison */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Shop Price Comparison ({shopPrices?.shop_a_display ?? 'Gamestreet'} vs.{' '}
              {shopPrices?.shop_b_display ?? 'MSK Computers'})
            </h3>
            <p className="mt-0.5 text-xs text-slate-500">
              Paired by normalised product name across identical stocked SKUs (positive bars = cheaper at{' '}
              {shopPrices?.shop_a_display ?? 'Gamestreet'}, negative = cheaper at{' '}
              {shopPrices?.shop_b_display ?? 'MSK Computers'}).
            </p>
          </div>
          {shopPriceSummary && (
            <span className="rounded-full bg-slate-100 px-2.5 py-1 font-mono-num text-[11px] font-semibold text-slate-600">
              n = {shopPriceSummary.total} paired SKUs
            </span>
          )}
        </div>

        {shopPricesLoading || !shopPriceSummary ? (
          <div className="mt-6 flex h-56 items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
            <span>Loading paired shop prices…</span>
          </div>
        ) : (
          <>
            {/* Summary chips (Section 6: report identical-price share & sample count) */}
            <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                <div className="text-[11px] text-slate-500">Identical Price</div>
                <div className="mt-0.5 font-mono-num font-bold text-slate-900">
                  {shopPriceSummary.identicalCount} ({shopPriceSummary.identicalPct}%)
                </div>
              </div>
              <div className="rounded-lg border border-emerald-200/80 bg-emerald-50/40 p-2.5">
                <div className="text-[11px] text-emerald-800">
                  Cheaper at {shopPrices?.shop_a_display}
                </div>
                <div className="mt-0.5 font-mono-num font-bold text-emerald-700">
                  {shopPriceSummary.shopACheaper} SKUs
                </div>
              </div>
              <div className="rounded-lg border border-blue-200/80 bg-blue-50/40 p-2.5">
                <div className="text-[11px] text-blue-800">
                  Cheaper at {shopPrices?.shop_b_display}
                </div>
                <div className="mt-0.5 font-mono-num font-bold text-blue-700">
                  {shopPriceSummary.shopBCheaper} SKUs
                </div>
              </div>
              <div className="rounded-lg border border-amber-200/80 bg-amber-50/40 p-2.5">
                <div className="text-[11px] text-amber-800">
                  Flagged (&gt;{shopPrices?.flag_pct_threshold ?? 8}% gap)
                </div>
                <div className="mt-0.5 font-mono-num font-bold text-amber-700">
                  {shopPriceSummary.flaggedCount} SKUs
                </div>
              </div>
            </div>

            {/* Category filter pills */}
            <div className="mt-3 flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => setShopSlotFilter('all')}
                className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold transition ${
                  shopSlotFilter === 'all'
                    ? 'border-blue-600 bg-blue-600 text-white'
                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                }`}
              >
                All ({shopPrices?.count})
              </button>
              {shopPriceSummary.slots.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => setShopSlotFilter(s)}
                  className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold uppercase transition ${
                    shopSlotFilter === s
                      ? 'border-blue-600 bg-blue-600 text-white'
                      : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  {s}
                </button>
              ))}
            </div>

            {shopPriceSummary.topDiffs.length > 0 ? (
              <div className="mt-4 h-80 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={shopPriceSummary.topDiffs}
                    layout="vertical"
                    margin={{ top: 4, right: 24, left: 16, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" horizontal={false} />
                    <XAxis
                      type="number"
                      tickFormatter={(v: number) => `${v > 0 ? '+' : ''}${formatLkrShort(v)}`}
                      tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
                    />
                    <YAxis
                      type="category"
                      dataKey="short_name"
                      width={195}
                      tick={{ fontSize: 10, fill: '#334155' }}
                    />
                    <ReferenceLine x={0} stroke="#94A3B8" />
                    <Tooltip
                      content={({ active, payload }) => {
                        if (!active || !payload?.length) return null;
                        const r = payload[0]?.payload as (typeof shopPriceSummary.topDiffs)[number];
                        return (
                          <div className="max-w-xs rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg">
                            <div className="font-bold text-slate-900">{r.name}</div>
                            <div className="mt-1.5 space-y-0.5 font-mono-num text-[11px]">
                              <div>
                                {shopPrices?.shop_a_display}: <strong>{formatLkr(r.price_a_lkr)}</strong>
                              </div>
                              <div>
                                {shopPrices?.shop_b_display}: <strong>{formatLkr(r.price_b_lkr)}</strong>
                              </div>
                              <div className="pt-1 font-semibold text-blue-700">
                                Cheaper: {r.cheaper_shop_display} ({r.abs_pct_diff.toFixed(1)}%)
                              </div>
                            </div>
                          </div>
                        );
                      }}
                    />
                    <Bar dataKey="diff_lkr" radius={[4, 4, 4, 4]} barSize={16}>
                      {shopPriceSummary.topDiffs.map((entry) => (
                        <Cell
                          key={entry.name}
                          fill={entry.diff_lkr > 0 ? '#059669' : '#2563EB'}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500">
                All paired items in this slot have identical prices across both shops.
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
