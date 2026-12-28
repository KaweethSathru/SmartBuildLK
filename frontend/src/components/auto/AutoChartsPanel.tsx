import { useEffect, useMemo, useState } from 'react';
import {
  CartesianGrid,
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
  getAnalyticsFairPrices,
  getAnalyticsPareto,
  postAnalyticsBudgetSensitivity,
} from '../../api/client';
import type {
  AutoRequestPayload,
  BudgetSensitivityResponse,
  FairPricePointDto,
  FairPricesResponse,
  MetricKey,
  ParetoResponse,
  ParetoRowDto,
  Slot,
} from '../../types/api';
import { formatLkr, formatLkrShort } from '../../utils/format';

interface AutoChartsPanelProps {
  request: AutoRequestPayload;
}

const METRIC_OPTIONS: Array<{ key: MetricKey; label: string; slot: 'cpu' | 'gpu' }> = [
  { key: 'cpu_gaming', label: 'CPU Gaming (FPSHQ)', slot: 'cpu' },
  { key: 'cpu_mt', label: 'CPU Multi-Thread (Blender)', slot: 'cpu' },
  { key: 'gpu_gaming', label: 'GPU Gaming (FPSHQ)', slot: 'gpu' },
  { key: 'gpu_compute', label: 'GPU Compute (Blender)', slot: 'gpu' },
];

type NonPassingSlot = 'motherboard' | 'psu' | 'ssd' | 'cooler' | 'case' | 'hdd';
type ValueViewKey = MetricKey | 'ram' | NonPassingSlot;

const GATE_INSPECT_SLOTS: Array<{ key: NonPassingSlot; label: string }> = [
  { key: 'motherboard', label: 'Motherboard' },
  { key: 'psu', label: 'PSU' },
  { key: 'ssd', label: 'SSD' },
  { key: 'cooler', label: 'Cooler' },
  { key: 'case', label: 'Case' },
  { key: 'hdd', label: 'HDD' },
];

function isMetricView(view: ValueViewKey): view is MetricKey {
  return (
    view === 'cpu_gaming' ||
    view === 'cpu_mt' ||
    view === 'gpu_gaming' ||
    view === 'gpu_compute'
  );
}

function slotForView(view: ValueViewKey): Slot {
  if (view === 'cpu_gaming' || view === 'cpu_mt') return 'cpu';
  if (view === 'gpu_gaming' || view === 'gpu_compute') return 'gpu';
  return view;
}

function normalizeName(name: string): string {
  return name.trim().replace(/\s+/g, ' ').toLowerCase();
}

interface FairPriceChartDatum extends FairPricePointDto {
  diag_lkr: number;
  deal_price: number | null;
  fair_point_price: number | null;
  over_price: number | null;
}

function FairPriceTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: FairPriceChartDatum }>;
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload;
  if (!row) return null;

  const badgeText =
    row.price_label === 'good_deal'
      ? 'Good deal'
      : row.price_label === 'overpriced'
        ? 'Above expected'
        : 'Fair price';
  const badgeCls =
    row.price_label === 'good_deal'
      ? 'bg-emerald-100 text-emerald-800'
      : row.price_label === 'overpriced'
        ? 'bg-amber-100 text-amber-900'
        : 'bg-blue-100 text-blue-800';

  return (
    <div className="max-w-xs rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg">
      <div className="font-bold text-slate-900 leading-snug">{row.name}</div>
      <div className="mt-1 flex flex-wrap items-center gap-1.5">
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">
          {row.shop_display}
        </span>
        <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${badgeCls}`}>
          {badgeText}
        </span>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 font-mono-num text-[11px] text-slate-600">
        <span>Listed price:</span>
        <span className="text-right font-semibold text-slate-900">{formatLkr(row.price_lkr)}</span>
        <span>Expected price:</span>
        <span className="text-right font-semibold text-blue-700">{formatLkr(row.fair_price_lkr)}</span>
        <span>Model A 80% range:</span>
        <span className="text-right">
          {formatLkr(row.fair_price_low_lkr)}–{formatLkr(row.fair_price_high_lkr)}
        </span>
        <span>Gap:</span>
        <span className="text-right">
          {row.price_gap_pct > 0 ? '+' : ''}
          {row.price_gap_pct.toFixed(1)}%
        </span>
      </div>
    </div>
  );
}

interface UnifiedValueDatum extends ParetoRowDto {
  frontier_score: number | null;
  deal_score: number | null;
  fair_score: number | null;
  over_score: number | null;
  neutral_score: number | null;
  fair_price_lkr: number | null;
  fair_price_low_lkr: number | null;
  fair_price_high_lkr: number | null;
  price_gap_pct: number | null;
  price_label: FairPricePointDto['price_label'] | null;
}

function UnifiedValueTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: UnifiedValueDatum }>;
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload;
  if (!row) return null;

  const fpBadgeText =
    row.price_label === 'good_deal'
      ? 'Good deal'
      : row.price_label === 'overpriced'
        ? 'Above expected'
        : row.price_label === 'fair'
          ? 'Fair price'
          : null;
  const fpBadgeCls =
    row.price_label === 'good_deal'
      ? 'bg-emerald-100 text-emerald-800'
      : row.price_label === 'overpriced'
        ? 'bg-amber-100 text-amber-900'
        : 'bg-blue-100 text-blue-800';

  return (
    <div className="max-w-xs rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg">
      <div className="font-bold text-slate-900 leading-snug">{row.name}</div>
      <div className="mt-1 flex flex-wrap items-center gap-1.5">
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">
          {row.shop_display}
        </span>
        {row.is_pareto && (
          <span className="rounded bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
            Pareto Optimal
          </span>
        )}
        {fpBadgeText && (
          <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${fpBadgeCls}`}>
            {fpBadgeText}
          </span>
        )}
      </div>
      <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 font-mono-num text-[11px] text-slate-600">
        <span>Listed price:</span>
        <span className="text-right font-semibold text-slate-900">{formatLkr(row.price_lkr)}</span>
        {row.fair_price_low_lkr != null && row.fair_price_high_lkr != null && (
          <>
            <span>Expected range:</span>
            <span className="text-right font-semibold text-blue-700">
              {formatLkr(row.fair_price_low_lkr)}–{formatLkr(row.fair_price_high_lkr)}
            </span>
          </>
        )}
        {row.price_gap_pct != null && (
          <>
            <span>Fair-price gap:</span>
            <span
              className={`text-right font-semibold ${
                row.price_label === 'good_deal'
                  ? 'text-emerald-700'
                  : row.price_label === 'overpriced'
                    ? 'text-amber-700'
                    : 'text-slate-700'
              }`}
            >
              {row.price_gap_pct > 0 ? '+' : ''}
              {row.price_gap_pct.toFixed(1)}%
            </span>
          </>
        )}
        <span>Benchmark score:</span>
        <span className="text-right font-semibold text-slate-900">{Math.round(row.score)}</span>
        <span>Percentile / Tier:</span>
        <span className="text-right">
          {row.percentile != null ? `P${Math.round(row.percentile)}` : '—'} ({row.tier_label})
        </span>
      </div>
    </div>
  );
}

export function AutoChartsPanel({ request }: AutoChartsPanelProps) {
  const [selectedView, setSelectedView] = useState<ValueViewKey>('gpu_gaming');
  const [paretoCache, setParetoCache] = useState<Partial<Record<MetricKey, ParetoResponse>>>({});
  const [paretoLoading, setParetoLoading] = useState(false);
  const [paretoError, setParetoError] = useState<string | null>(null);

  const [sensitivity, setSensitivity] = useState<BudgetSensitivityResponse | null>(null);
  const [sensitivitySig, setSensitivitySig] = useState<string>('');
  const [sensitivityLoading, setSensitivityLoading] = useState(false);
  const [sensitivityError, setSensitivityError] = useState<string | null>(null);

  const [fairCache, setFairCache] = useState<Partial<Record<Slot, FairPricesResponse>>>({});
  const [fairLoading, setFairLoading] = useState(false);
  const [fairError, setFairError] = useState<string | null>(null);

  const activeMetric: MetricKey | null = isMetricView(selectedView) ? selectedView : null;
  const activeFairSlot: Slot = slotForView(selectedView);
  const isGateInspectView = GATE_INSPECT_SLOTS.some((s) => s.key === selectedView);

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

  // Load Pareto data when a CPU/GPU performance view is active (cached per metric)
  useEffect(() => {
    if (!activeMetric || paretoCache[activeMetric]) return;
    let cancelled = false;
    setParetoLoading(true);
    setParetoError(null);
    getAnalyticsPareto(activeMetric)
      .then((res) => {
        if (!cancelled) {
          setParetoCache((prev) => ({ ...prev, [activeMetric]: res }));
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setParetoError(err instanceof Error ? err.message : 'Failed to load Pareto data.');
        }
      })
      .finally(() => {
        if (!cancelled) setParetoLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeMetric, paretoCache]);

  // Load Model A Fair Price data for the active view's slot (cached per slot)
  useEffect(() => {
    if (fairCache[activeFairSlot]) return;
    let cancelled = false;
    setFairLoading(true);
    setFairError(null);
    getAnalyticsFairPrices(activeFairSlot)
      .then((res) => {
        if (!cancelled) {
          setFairCache((prev) => ({ ...prev, [activeFairSlot]: res }));
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setFairError(err instanceof Error ? err.message : 'Failed to load fair-price data.');
        }
      })
      .finally(() => {
        if (!cancelled) setFairLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeFairSlot, fairCache]);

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

  // 1. Unified CPU/GPU Pareto + Model A Fair Price join (strictly separate CPU/GPU scales, positive prices)
  const activePareto = activeMetric ? (paretoCache[activeMetric] ?? null) : null;
  const activeFairPrices = fairCache[activeFairSlot] ?? null;

  const { unifiedChartData, hasModelALabels, bestValueDeals } = useMemo(() => {
    if (!activePareto) {
      return {
        unifiedChartData: [] as UnifiedValueDatum[],
        hasModelALabels: false,
        bestValueDeals: [] as UnifiedValueDatum[],
      };
    }

    const byNameShop = new Map<string, FairPricePointDto>();
    const byNameCheapest = new Map<string, FairPricePointDto>();

    if (activeFairPrices && activeFairPrices.gate_passed) {
      for (const fp of activeFairPrices.rows) {
        const norm = normalizeName(fp.name);
        byNameShop.set(`${norm}::${fp.shop}`, fp);
        const existing = byNameCheapest.get(norm);
        if (!existing || fp.price_lkr < existing.price_lkr) {
          byNameCheapest.set(norm, fp);
        }
      }
    }

    let matchedAny = false;
    const rows: UnifiedValueDatum[] = activePareto.rows
      .filter((r) => r.price_lkr > 0 && r.score != null)
      .sort((a, b) => a.price_lkr - b.price_lkr)
      .map((r) => {
        const norm = normalizeName(r.name);
        const fp = byNameShop.get(`${norm}::${r.shop}`) ?? byNameCheapest.get(norm) ?? null;
        if (fp) matchedAny = true;
        const lbl = fp?.price_label ?? null;
        return {
          ...r,
          frontier_score: r.is_pareto ? r.score : null,
          deal_score: lbl === 'good_deal' ? r.score : null,
          fair_score: lbl === 'fair' ? r.score : null,
          over_score: lbl === 'overpriced' ? r.score : null,
          neutral_score: lbl === null ? r.score : null,
          fair_price_lkr: fp?.fair_price_lkr ?? null,
          fair_price_low_lkr: fp?.fair_price_low_lkr ?? null,
          fair_price_high_lkr: fp?.fair_price_high_lkr ?? null,
          price_gap_pct: fp?.price_gap_pct ?? null,
          price_label: lbl,
        };
      });

    const goodDeals = rows
      .filter((r) => r.price_label === 'good_deal')
      .sort((a, b) => (a.price_gap_pct ?? 0) - (b.price_gap_pct ?? 0));

    return {
      unifiedChartData: rows,
      hasModelALabels: matchedAny,
      bestValueDeals: goodDeals,
    };
  }, [activePareto, activeFairPrices]);

  // RAM (and specs-only) fair-price scatter data
  const ramFairChartData: FairPriceChartDatum[] = useMemo(() => {
    if (selectedView !== 'ram' || !activeFairPrices || !activeFairPrices.gate_passed) return [];
    return activeFairPrices.rows
      .filter((r) => r.price_lkr > 0 && r.fair_price_lkr > 0)
      .sort((a, b) => a.fair_price_lkr - b.fair_price_lkr)
      .map((r) => ({
        ...r,
        diag_lkr: r.fair_price_lkr,
        deal_price: r.price_label === 'good_deal' ? r.price_lkr : null,
        fair_point_price: r.price_label === 'fair' ? r.price_lkr : null,
        over_price: r.price_label === 'overpriced' ? r.price_lkr : null,
      }));
  }, [selectedView, activeFairPrices]);

  const ramGoodDeals = useMemo(() => {
    if (selectedView !== 'ram' || !activeFairPrices || !activeFairPrices.gate_passed) return [];
    return [...activeFairPrices.rows]
      .filter((r) => r.price_label === 'good_deal')
      .sort((a, b) => a.price_gap_pct - b.price_gap_pct);
  }, [selectedView, activeFairPrices]);

  const sensitivityStale = sensitivity !== null && sensitivitySig !== reqSignature;

  const valueCountBadge = (() => {
    if (activeMetric && activePareto) {
      return `n = ${activePareto.count} stocked ${activePareto.category.toUpperCase()}s`;
    }
    if (selectedView === 'ram' && activeFairPrices) {
      return activeFairPrices.gate_passed
        ? `n = ${activeFairPrices.count} RAM listings`
        : 'Gate not met';
    }
    if (isGateInspectView && activeFairPrices) {
      return activeFairPrices.gate_passed
        ? `n = ${activeFairPrices.count} listings`
        : 'Gate not met';
    }
    return null;
  })();

  const mandatoryDisclaimer =
    activeFairPrices?.disclaimer ??
    "Expected prices are estimated from these two shops' own listings; they are not market prices.";

  return (
    <div className="grid grid-cols-1 gap-6">
      {/* Chart 1: Value Frontier (Pareto Efficiency Frontier & Model A Fair Price Outliers) */}
      <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Award className="h-4 w-4 text-blue-600" />
              <h3 className="text-sm font-bold text-slate-900">
                Market Value &amp; Fair Price Analysis
              </h3>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              {activeMetric
                ? 'Strictly separate CPU & GPU scales (Section 6). Pareto performance-per-rupee frontier coloured by Model A out-of-fold fair-price labels (matching build-card chips).'
                : selectedView === 'ram'
                  ? 'Model A hedonic fair-price model for RAM: out-of-fold expected LKR price from specifications vs listed shop price with y = x reference line and 80% conformal band.'
                  : 'Model A fair-price acceptance gate status for non-passing / small-sample component slots.'}
            </p>
          </div>
          {valueCountBadge && (
            <span className="rounded-full bg-slate-100 px-2.5 py-1 font-mono-num text-[11px] font-semibold text-slate-600">
              {valueCountBadge}
            </span>
          )}
        </div>

        {/* Unified view selector pills + compact gate-transparency dropdown */}
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          {METRIC_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              type="button"
              onClick={() => setSelectedView(opt.key)}
              className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                selectedView === opt.key
                  ? 'border-blue-600 bg-blue-600 text-white'
                  : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-blue-300 hover:bg-blue-50'
              }`}
            >
              {opt.label}
            </button>
          ))}

          <span className="mx-0.5 hidden h-5 w-px bg-slate-200 sm:inline-block" aria-hidden="true" />

          <button
            type="button"
            onClick={() => setSelectedView('ram')}
            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
              selectedView === 'ram'
                ? 'border-blue-600 bg-blue-600 text-white'
                : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-blue-300 hover:bg-blue-50'
            }`}
          >
            RAM (Fair Price)
          </button>

          <label className="ml-auto flex items-center gap-1.5 text-[11px] text-slate-500">
            <span className="sr-only">Inspect non-passing fair-price slots</span>
            <select
              value={isGateInspectView ? selectedView : ''}
              onChange={(e) => {
                const val = e.target.value as NonPassingSlot | '';
                if (val) setSelectedView(val);
              }}
              aria-label="Inspect other component slots gate status"
              className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition focus:border-blue-500 focus:outline-none ${
                isGateInspectView
                  ? 'border-amber-400 bg-amber-50 text-amber-900 font-semibold'
                  : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300'
              }`}
            >
              <option value="">Other slots (gate status)…</option>
              {GATE_INSPECT_SLOTS.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.label} — Fair Price Gate
                </option>
              ))}
            </select>
          </label>
        </div>

        {/* View A: CPU & GPU Unified Pareto Frontier + Model A Fair Price */}
        {activeMetric ? (
          (paretoLoading && !activePareto) || (fairLoading && !activeFairPrices) ? (
            <div className="mt-6 flex h-72 items-center justify-center gap-2 text-xs text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
              <span>Loading Pareto frontier &amp; Model A fair-price evaluations…</span>
            </div>
          ) : paretoError ? (
            <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
              {paretoError}
            </div>
          ) : (
            <>
              <div className="mt-4 overflow-x-auto">
                <div className="h-80 min-w-[340px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart
                    data={unifiedChartData}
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
                    <Tooltip content={<UnifiedValueTooltip />} />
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
                    {hasModelALabels ? (
                      <>
                        <Scatter name="Good deal" dataKey="deal_score" fill="#059669" />
                        <Scatter name="Fair price" dataKey="fair_score" fill="#3B82F6" />
                        <Scatter name="Above expected" dataKey="over_score" fill="#D97706" />
                      </>
                    ) : (
                      <Scatter name="Stocked part" dataKey="neutral_score" fill="#3B82F6" />
                    )}
                  </ComposedChart>
                </ResponsiveContainer>
                </div>
              </div>

              {/* Compact Best Value Deals Table (Model A Good Deals & Pareto Optimal) */}
              {bestValueDeals.length > 0 && (
                <div className="mt-4 rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-3.5">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-900">
                    <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
                    <span>
                      Best Value Deals (Model A Good Deals &amp; Pareto Optimal — {bestValueDeals.length})
                    </span>
                  </div>
                  <div className="mt-2 overflow-x-auto">
                    <table className="min-w-full text-left text-xs">
                      <thead className="border-b border-emerald-200/70 text-[11px] text-emerald-900/70">
                        <tr>
                          <th className="py-1.5 pr-3">Product</th>
                          <th className="py-1.5 pr-3">Shop</th>
                          <th className="py-1.5 pr-3 text-right">Listed Price</th>
                          <th className="py-1.5 pr-3 text-right">Expected Range</th>
                          <th className="py-1.5 pr-3 text-right">Gap %</th>
                          <th className="py-1.5 text-right">Score</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-emerald-100">
                        {bestValueDeals.slice(0, 8).map((g) => (
                          <tr key={`${g.name}-${g.shop}`}>
                            <td className="py-1.5 pr-3 font-medium text-slate-900">
                              {g.name}
                              {g.is_pareto && (
                                <span className="ml-1.5 rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800">
                                  Pareto Optimal
                                </span>
                              )}
                            </td>
                            <td className="py-1.5 pr-3 text-slate-600 whitespace-nowrap">
                              {g.shop_display}
                            </td>
                            <td className="py-1.5 pr-3 text-right font-mono-num text-slate-900 whitespace-nowrap">
                              {formatLkr(g.price_lkr)}
                            </td>
                            <td className="py-1.5 pr-3 text-right font-mono-num text-slate-600 whitespace-nowrap">
                              {g.fair_price_low_lkr != null && g.fair_price_high_lkr != null
                                ? `${formatLkr(g.fair_price_low_lkr)}–${formatLkr(g.fair_price_high_lkr)}`
                                : '—'}
                            </td>
                            <td className="py-1.5 pr-3 text-right font-mono-num font-semibold text-emerald-700 whitespace-nowrap">
                              {g.price_gap_pct != null
                                ? `${g.price_gap_pct > 0 ? '+' : ''}${g.price_gap_pct.toFixed(1)}%`
                                : '—'}
                            </td>
                            <td className="py-1.5 text-right font-mono-num font-semibold text-slate-900">
                              {Math.round(g.score)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <p className="mt-3 text-[11px] text-slate-500">{mandatoryDisclaimer}</p>
            </>
          )
        ) : selectedView === 'ram' ? (
          /* View B: RAM Specs-Only Model A Fair Price Scatter */
          fairLoading && !activeFairPrices ? (
            <div className="mt-6 flex h-72 items-center justify-center gap-2 text-xs text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
              <span>Loading RAM fair-price model…</span>
            </div>
          ) : fairError ? (
            <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-800">
              {fairError}
            </div>
          ) : activeFairPrices && (!activeFairPrices.gate_passed || ramFairChartData.length === 0) ? (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-5 text-xs text-amber-950">
              <div className="font-bold">
                {activeFairPrices.message ??
                  'Not enough data to estimate a fair price for this part type.'}
              </div>
              <p className="mt-2 text-[11px] text-amber-900/90">{mandatoryDisclaimer}</p>
            </div>
          ) : (
            <>
              <div className="mt-4 overflow-x-auto">
                <div className="h-80 min-w-[340px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart
                    data={ramFairChartData}
                    margin={{ top: 12, right: 24, left: 10, bottom: 20 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    <XAxis
                      type="number"
                      dataKey="fair_price_lkr"
                      name="Expected Price"
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => formatLkrShort(v)}
                      tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
                      label={{
                        value: 'Expected Price for Specs (LKR)',
                        position: 'insideBottom',
                        offset: -10,
                        style: { fontSize: 11, fill: '#64748B' },
                      }}
                    />
                    <YAxis
                      type="number"
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => formatLkrShort(v)}
                      tick={{ fontSize: 11, fill: '#64748B', fontFamily: 'JetBrains Mono' }}
                      width={76}
                    />
                    <Tooltip content={<FairPriceTooltip />} />
                    <Legend wrapperStyle={{ fontSize: 11, paddingTop: 10 }} />
                    <Line
                      type="monotone"
                      dataKey="fair_price_high_lkr"
                      name="80% Expected Band (Upper)"
                      stroke="#94A3B8"
                      strokeDasharray="4 4"
                      strokeWidth={1.3}
                      dot={false}
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="fair_price_low_lkr"
                      name="80% Expected Band (Lower)"
                      stroke="#94A3B8"
                      strokeDasharray="4 4"
                      strokeWidth={1.3}
                      dot={false}
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="diag_lkr"
                      name="y = x (Listed = Expected)"
                      stroke="#2563EB"
                      strokeWidth={1.8}
                      dot={false}
                      isAnimationActive={false}
                    />
                    <Scatter name="Good deal" dataKey="deal_price" fill="#059669" />
                    <Scatter name="Fair price" dataKey="fair_point_price" fill="#3B82F6" />
                    <Scatter name="Above expected" dataKey="over_price" fill="#D97706" />
                  </ComposedChart>
                </ResponsiveContainer>
                </div>
              </div>

              {ramGoodDeals.length > 0 && (
                <div className="mt-4 rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-3.5">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-900">
                    <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
                    <span>Best Value RAM Deals (Model A Good Deals — {ramGoodDeals.length})</span>
                  </div>
                  <div className="mt-2 overflow-x-auto">
                    <table className="min-w-full text-left text-xs">
                      <thead className="border-b border-emerald-200/70 text-[11px] text-emerald-900/70">
                        <tr>
                          <th className="py-1.5 pr-3">RAM Kit</th>
                          <th className="py-1.5 pr-3">Shop</th>
                          <th className="py-1.5 pr-3 text-right">Listed Price</th>
                          <th className="py-1.5 pr-3 text-right">Expected Range</th>
                          <th className="py-1.5 text-right">Gap %</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-emerald-100">
                        {ramGoodDeals.slice(0, 6).map((g) => (
                          <tr key={g.part_id}>
                            <td className="py-1.5 pr-3 font-medium text-slate-900">{g.name}</td>
                            <td className="py-1.5 pr-3 text-slate-600 whitespace-nowrap">
                              {g.shop_display}
                            </td>
                            <td className="py-1.5 pr-3 text-right font-mono-num text-slate-900 whitespace-nowrap">
                              {formatLkr(g.price_lkr)}
                            </td>
                            <td className="py-1.5 pr-3 text-right font-mono-num text-slate-600 whitespace-nowrap">
                              {formatLkr(g.fair_price_low_lkr)}–{formatLkr(g.fair_price_high_lkr)}
                            </td>
                            <td className="py-1.5 text-right font-mono-num font-semibold text-emerald-700 whitespace-nowrap">
                              {g.price_gap_pct > 0 ? '+' : ''}
                              {g.price_gap_pct.toFixed(1)}%
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <p className="mt-3 text-[11px] text-slate-500">{mandatoryDisclaimer}</p>
            </>
          )
        ) : (
          /* View C: Compact Gate-Transparency Notice for Non-Passing / Skipped Slots */
          fairLoading && !activeFairPrices ? (
            <div className="mt-6 flex h-44 items-center justify-center gap-2 text-xs text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
              <span>Checking Model A gate status…</span>
            </div>
          ) : fairError ? (
            <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-800">
              {fairError}
            </div>
          ) : (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-5 text-xs text-amber-950">
              <div className="font-bold">
                {activeFairPrices?.message ??
                  'Not enough data to estimate a fair price for this part type.'}
              </div>
              {activeFairPrices?.gate && (
                <p className="mt-1.5 font-mono-num text-[11px] text-amber-900">
                  {activeFairPrices.gate.skipped
                    ? `Skipped: ${activeFairPrices.gate.skip_reason} (n = ${activeFairPrices.gate.n_train} unified products).`
                    : `Gate not met: ${activeFairPrices.gate.chosen_model ?? 'model'} CV MAPE ${
                        activeFairPrices.gate.mape_mean?.toFixed(1) ?? '—'
                      }% (required ≤ 15.0%), MAE gain +${
                        activeFairPrices.gate.mae_gain_pct?.toFixed(1) ?? '—'
                      }%, Log R² ${
                        activeFairPrices.gate.log_r2_mean != null
                          ? activeFairPrices.gate.log_r2_mean.toFixed(3)
                          : '—'
                      }, n = ${activeFairPrices.gate.n_train} unified products.`}
                </p>
              )}
              <p className="mt-2.5 text-[11px] text-amber-900/80">{mandatoryDisclaimer}</p>
            </div>
          )
        )}
      </section>

      {/* Chart 2: On-Demand Live Budget Sensitivity & Diminishing Returns ("Sweet Spot") */}
      <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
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

            <div className="overflow-x-auto">
              <div className="h-72 min-w-[320px] w-full">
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
    </div>
  );
}
