import { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  Download,
  FileSpreadsheet,
  Loader2,
  Scale,
  ShieldCheck,
  Sparkles,
  Store,
} from 'lucide-react';
import { downloadExportBlob, resolveAssetUrl } from '../../api/client';
import type {
  ManualComparePayload,
  ManualComparisonResponse,
  ManualShopComparisonDto,
  ShopId,
  ShopSlotResolutionDto,
  Slot,
} from '../../types/api';
import {
  balanceLabelMeta,
  formatLkr,
  formatWatts,
  psuBandClasses,
  ruleStatusClasses,
} from '../../utils/format';
import { FairPriceChip } from '../common/FairPriceChip';

interface ManualComparisonViewProps {
  comparison: ManualComparisonResponse;
  comparePayload: ManualComparePayload;
  powerDisclaimer: string;
  updatingShop: ShopId | null;
  onOverrideSubstitute: (shop: ShopId, slot: Slot, partId: string) => void;
}

function placeholderForSlot(slot: Slot): string {
  return resolveAssetUrl(`/assets/images/placeholders/${slot === 'cooler' ? 'air_cooler' : slot}.svg`);
}

function ResolutionRow({
  sr,
  shop,
  shopDisplay,
  disabled,
  onOverride,
}: {
  sr: ShopSlotResolutionDto;
  shop: ShopId;
  shopDisplay: string;
  disabled: boolean;
  onOverride: (shop: ShopId, slot: Slot, partId: string) => void;
}) {
  const fallback = placeholderForSlot(sr.slot);
  const initialImg = sr.selected_part ? resolveAssetUrl(sr.selected_part.image_url) : fallback;
  const [imgSrc, setImgSrc] = useState(initialImg);

  if (sr.selected_part && imgSrc !== resolveAssetUrl(sr.selected_part.image_url) && !imgSrc.includes('/placeholders/')) {
    setImgSrc(resolveAssetUrl(sr.selected_part.image_url));
  }

  const isExact = sr.status === 'exact';
  const isSub = sr.status === 'substituted';
  const autoSubPrice = sr.auto_substitute?.price_lkr ?? sr.selected_part?.price_lkr ?? 0;

  return (
    <div
      className={`rounded-xl border p-3 ${
        isExact
          ? 'border-slate-200 bg-white'
          : isSub
            ? 'border-amber-200/90 bg-amber-50/40'
            : 'border-rose-200 bg-rose-50/50'
      }`}
    >
      <div className="flex items-start gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50 p-1">
          <img
            src={imgSrc}
            alt={sr.selected_part?.name ?? sr.requested_name}
            onError={() => setImgSrc(fallback)}
            className="h-full w-full object-contain"
          />
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold uppercase text-slate-700">
                {sr.slot_label}
              </span>
              {isExact && (
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
                  Exact Match
                </span>
              )}
              {isSub && (
                <span className="rounded-full border border-amber-200 bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                  Not available in {shopDisplay} &bull; Substituted
                </span>
              )}
              {!isExact && !isSub && (
                <span className="rounded-full border border-rose-200 bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-800">
                  Not available in {shopDisplay}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5 justify-end">
              <span className="font-mono-num text-xs font-bold text-slate-900 whitespace-nowrap">
                {sr.selected_part ? formatLkr(sr.selected_part.price_lkr) : '—'}
              </span>
              {sr.selected_part && (
                <FairPriceChip
                  label={sr.selected_part.price_label}
                  lowLkr={sr.selected_part.fair_price_low_lkr}
                  highLkr={sr.selected_part.fair_price_high_lkr}
                  gapPct={sr.selected_part.price_gap_pct}
                  compact
                />
              )}
            </div>
          </div>

          <div className="mt-1 break-words text-xs font-bold text-slate-900 leading-snug">
            {sr.selected_part ? sr.selected_part.name : `Missing: ${sr.requested_name}`}
          </div>

          {!isExact && (
            <div className="mt-0.5 text-[11px] text-slate-600">
              Requested: <span className="font-medium text-slate-800">{sr.requested_name}</span>
              {sr.reason ? ` — ${sr.reason}` : ''}
            </div>
          )}

          {/* Inline compatible substitute selector */}
          {isSub && sr.alternatives.length > 0 && sr.selected_part && (
            <div className="mt-2">
              <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-amber-900/80">
                Swap compatible substitute in {shopDisplay} ({sr.alternatives.length} options)
              </label>
              <select
                value={sr.selected_part.part_id}
                disabled={disabled}
                onChange={(e) => {
                  const nextId = e.target.value;
                  if (nextId && nextId !== sr.selected_part?.part_id) {
                    onOverride(shop, sr.slot, nextId);
                  }
                }}
                aria-label={`Substitute ${sr.slot_label} in ${shopDisplay}`}
                className="w-full rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-500 focus:outline-none disabled:opacity-60"
              >
                {sr.alternatives.map((alt) => {
                  const delta = alt.price_lkr - autoSubPrice;
                  const isAuto = alt.part_id === sr.auto_substitute?.part_id;
                  const tag = isAuto
                    ? 'Recommended sub'
                    : delta === 0
                      ? 'Same price'
                      : delta > 0
                        ? `+${formatLkr(delta)}`
                        : `-${formatLkr(Math.abs(delta))}`;
                  return (
                    <option key={alt.part_id} value={alt.part_id}>
                      {alt.name} — {formatLkr(alt.price_lkr)} ({tag})
                    </option>
                  );
                })}
              </select>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function ShopColumnCard({
  shop,
  sc,
  isCheaper,
  comparePayload,
  powerDisclaimer,
  updating,
  onOverride,
}: {
  shop: ShopId;
  sc: ManualShopComparisonDto;
  isCheaper: boolean;
  comparePayload: ManualComparePayload;
  powerDisclaimer: string;
  updating: boolean;
  onOverride: (shop: ShopId, slot: Slot, partId: string) => void;
}) {
  const [rulesOpen, setRulesOpen] = useState(false);
  const [exportBusy, setExportBusy] = useState<'csv' | 'pdf' | null>(null);
  const [exportErr, setExportErr] = useState<string | null>(null);

  const passCount = sc.rules.filter((r) => r.status === 'pass').length;
  const warnCount = sc.rules.filter((r) => r.status === 'warning').length;
  const failCount = sc.rules.filter((r) => r.status === 'fail' || r.status === 'unverified').length;

  const psuStyle = sc.psu_load ? psuBandClasses(sc.psu_load.band) : null;
  const psuResolution = sc.slot_resolutions.find((r) => r.slot === 'psu');
  const psuRatedW =
    typeof psuResolution?.selected_part?.specs.rated_wattage_w === 'number'
      ? psuResolution.selected_part.specs.rated_wattage_w
      : null;

  const handleExport = async (fmt: 'csv' | 'pdf') => {
    setExportBusy(fmt);
    setExportErr(null);
    try {
      await downloadExportBlob(fmt, {
        mode: 'manual',
        shop,
        manual_state: comparePayload,
      });
    } catch (err) {
      setExportErr(err instanceof Error ? err.message : `Failed to export ${fmt.toUpperCase()}.`);
    } finally {
      setExportBusy(null);
    }
  };

  return (
    <div
      className={`flex flex-col rounded-2xl border bg-white shadow-2xs overflow-hidden ${
        isCheaper ? 'border-emerald-300 ring-1 ring-emerald-200' : 'border-slate-200'
      }`}
    >
      {/* Shop Column Header */}
      <div
        className={`border-b px-5 py-4 ${
          isCheaper ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-slate-50/70'
        }`}
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <Store className="h-4 w-4 text-blue-600" />
              <h3 className="text-base font-bold text-slate-900">{sc.shop_display}</h3>
              {isCheaper && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2.5 py-0.5 text-[10px] font-bold text-white">
                  <CheckCircle2 className="h-3 w-3" />
                  Cheaper Build
                </span>
              )}
              {!sc.is_complete && (
                <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-700">
                  Incomplete ({sc.missing_count} missing)
                </span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
              <span className="font-mono-num">{sc.exact_count} exact</span>
              <span>&bull;</span>
              <span className="font-mono-num text-amber-800">{sc.substituted_count} substituted</span>
              <span>&bull;</span>
              <span className="font-mono-num">Snapshot {sc.price_date}</span>
            </div>
          </div>

          <div className="text-right">
            <div className="font-mono-num text-xl font-bold text-slate-900">
              {formatLkr(sc.total_price_lkr)}
            </div>
            {sc.suitability_pct != null && (
              <div className="font-mono-num text-xs font-semibold text-blue-700">
                Suitability {sc.suitability_pct.toFixed(1)}%
              </div>
            )}
          </div>
        </div>

        {/* Per-Shop Export Buttons */}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={!sc.is_complete || exportBusy !== null}
            onClick={() => void handleExport('csv')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
          >
            {exportBusy === 'csv' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
            )}
            <span>Export CSV</span>
          </button>
          <button
            type="button"
            disabled={!sc.is_complete || exportBusy !== null}
            onClick={() => void handleExport('pdf')}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-45"
          >
            {exportBusy === 'pdf' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Download className="h-3.5 w-3.5" />
            )}
            <span>Export PDF</span>
          </button>
          {updating && (
            <span className="ml-auto inline-flex items-center gap-1 text-[11px] font-medium text-blue-700">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Recalculating…
            </span>
          )}
        </div>

        {exportErr && (
          <div className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-700">
            {exportErr}
          </div>
        )}
      </div>

      {/* Body */}
      <div className="flex-1 space-y-4 p-4">
        {/* Per-slot resolutions + inline substitute dropdowns */}
        <div className="space-y-2">
          {sc.slot_resolutions.map((sr) => (
            <ResolutionRow
              key={`${shop}-${sr.slot}`}
              sr={sr}
              shop={shop}
              shopDisplay={sc.shop_display}
              disabled={updating}
              onOverride={onOverride}
            />
          ))}
        </div>

        {/* Power & PSU Load Meter */}
        {sc.peak_w != null && (
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-1.5 font-bold text-slate-900">
                <Activity className="h-3.5 w-3.5 text-blue-600" />
                <span>Power &amp; PSU Load</span>
              </div>
              {sc.psu_load && psuStyle && (
                <span
                  className={`rounded-full border px-2 py-0.5 font-mono-num text-[10px] font-bold ${psuStyle.pill}`}
                >
                  {sc.psu_load.load_pct.toFixed(1)}% &bull; {psuStyle.label}
                </span>
              )}
            </div>
            <div className="mt-2 grid grid-cols-3 gap-2 font-mono-num text-[11px]">
              <div>
                <div className="font-sans text-[10px] text-slate-500">Peak Draw</div>
                <div className="font-bold text-slate-900">{formatWatts(sc.peak_w)}</div>
              </div>
              <div>
                <div className="font-sans text-[10px] text-slate-500">Selected PSU</div>
                <div className="font-bold text-slate-900">{formatWatts(psuRatedW)}</div>
              </div>
              <div>
                <div className="font-sans text-[10px] text-slate-500">Rec. (1.3×)</div>
                <div className="font-bold text-blue-700">{formatWatts(sc.recommended_psu_w)}</div>
              </div>
            </div>
            {sc.psu_load && psuStyle && (
              <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-200">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${psuStyle.bar}`}
                  style={{ width: `${Math.min(100, Math.max(3, sc.psu_load.load_pct))}%` }}
                />
              </div>
            )}
            <p className="mt-1.5 text-[10px] italic text-slate-500">{powerDisclaimer}</p>
          </div>
        )}

        {/* Optional Balance & Build Notes */}
        {(sc.balance || sc.notes.length > 0) && (
          <div className="rounded-xl border border-slate-200 bg-white p-3.5 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs font-bold text-slate-900">
                <Sparkles className="h-3.5 w-3.5 text-blue-600" />
                <span>Balance &amp; Engineering Notes</span>
              </div>
              {sc.balance && (
                <span
                  className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${
                    balanceLabelMeta(sc.balance.label).pill
                  }`}
                >
                  {balanceLabelMeta(sc.balance.label).title} (
                  {sc.balance.gap_pct_pts > 0 ? '+' : ''}
                  {sc.balance.gap_pct_pts} pts)
                </span>
              )}
            </div>
            {sc.notes.length > 0 && (
              <ul className="space-y-1.5 text-[11px] leading-relaxed text-slate-600">
                {sc.notes.map((n, idx) => (
                  <li key={`${shop}-note-${idx}`} className="rounded-lg bg-slate-50 px-2.5 py-1.5">
                    {n}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* R1-R13 Compatibility Checklist */}
        {sc.rules.length > 0 && (
          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
            <button
              type="button"
              onClick={() => setRulesOpen((v) => !v)}
              className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-xs font-bold text-slate-900 hover:bg-slate-50"
            >
              <div className="flex items-center gap-1.5">
                <ShieldCheck className="h-3.5 w-3.5 text-blue-600" />
                <span>Compatibility Checks (R1–R13)</span>
              </div>
              <div className="flex items-center gap-1.5 font-mono-num text-[10px]">
                <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-emerald-800">
                  {passCount} pass
                </span>
                {warnCount > 0 && (
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-900">
                    {warnCount} warn
                  </span>
                )}
                {failCount > 0 && (
                  <span className="rounded bg-rose-100 px-1.5 py-0.5 text-rose-800">
                    {failCount} fail
                  </span>
                )}
                <ChevronDown
                  className={`h-4 w-4 text-slate-400 transition-transform ${
                    rulesOpen ? 'rotate-180' : ''
                  }`}
                />
              </div>
            </button>

            {/* Always surface warnings/fails inline even when collapsed */}
            {!rulesOpen && (warnCount > 0 || failCount > 0) && (
              <div className="space-y-1.5 border-t border-slate-100 px-3.5 py-2.5">
                {sc.rules
                  .filter((r) => r.status !== 'pass')
                  .map((r) => {
                    const st = ruleStatusClasses(r.status);
                    return (
                      <div
                        key={r.rule_id}
                        className={`flex items-start gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] ${st.card}`}
                      >
                        <span
                          className={`shrink-0 rounded border px-1.5 py-0.5 font-mono-num text-[10px] font-bold ${st.badge}`}
                        >
                          {r.rule_id}
                        </span>
                        <span className="text-slate-700">{r.reason}</span>
                      </div>
                    );
                  })}
              </div>
            )}

            {rulesOpen && (
              <div className="space-y-1.5 border-t border-slate-100 px-3.5 py-3">
                {sc.rules.map((r) => {
                  const st = ruleStatusClasses(r.status);
                  return (
                    <div
                      key={r.rule_id}
                      className={`flex items-start gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] ${st.card}`}
                    >
                      <span
                        className={`shrink-0 rounded border px-1.5 py-0.5 font-mono-num text-[10px] font-bold ${st.badge}`}
                      >
                        {r.rule_id}
                      </span>
                      <span className="text-slate-700">{r.reason}</span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Mandatory Shop Footer */}
      <div className="border-t border-slate-100 bg-slate-50/60 px-4 py-2.5 text-[11px] text-slate-500">
        {sc.mandatory_footer}
      </div>
    </div>
  );
}

export function ManualComparisonView({
  comparison,
  comparePayload,
  powerDisclaimer,
  updatingShop,
  onOverrideSubstitute,
}: ManualComparisonViewProps) {
  const [mobileShopTab, setMobileShopTab] = useState<ShopId>(
    comparison.cheaper_shop ?? 'shop_a',
  );
  const shopA = comparison.by_shop.shop_a;
  const shopB = comparison.by_shop.shop_b;

  return (
    <section className="space-y-5">
      {/* Comparison Summary Banner */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-bold text-blue-700">
                <Scale className="h-3.5 w-3.5" />
                Single-Shop Comparison Result
              </span>
              {comparison.cheaper_shop_display && comparison.savings_lkr > 0 && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-3 py-1 font-mono-num text-xs font-bold text-emerald-800">
                  Save {formatLkr(comparison.savings_lkr)} at {comparison.cheaper_shop_display}
                </span>
              )}
              {comparison.cheaper_shop === null && (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-900">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Check missing items below
                </span>
              )}
            </div>
            <h2 className="text-base font-bold text-slate-900">
              {shopA.shop_display} vs. {shopB.shop_display}
            </h2>
            <p className="text-xs leading-relaxed text-slate-600">{comparison.summary_reason}</p>
          </div>

          <div className="grid w-full grid-cols-2 gap-3 text-right sm:w-auto">
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2">
              <div className="text-[11px] font-semibold text-slate-500">{shopA.shop_display}</div>
              <div className="font-mono-num text-sm font-bold text-slate-900">
                {formatLkr(shopA.total_price_lkr)}
              </div>
              <div className="text-[10px] text-slate-400">
                {shopA.exact_count} exact · {shopA.substituted_count} sub
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2">
              <div className="text-[11px] font-semibold text-slate-500">{shopB.shop_display}</div>
              <div className="font-mono-num text-sm font-bold text-slate-900">
                {formatLkr(shopB.total_price_lkr)}
              </div>
              <div className="text-[10px] text-slate-400">
                {shopB.exact_count} exact · {shopB.substituted_count} sub
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Mobile / Tablet (< xl) Shop Switcher Tabs (Section 27.3) */}
      <div
        role="tablist"
        aria-label="Choose shop comparison view"
        className="grid grid-cols-2 gap-2 rounded-xl border border-slate-200 bg-white p-1.5 shadow-2xs xl:hidden"
      >
        {(
          [
            { id: 'shop_a' as const, sc: shopA },
            { id: 'shop_b' as const, sc: shopB },
          ] as const
        ).map(({ id, sc }) => {
          const active = mobileShopTab === id;
          return (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setMobileShopTab(id)}
              className={`flex min-h-[40px] flex-col items-center justify-center rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                active
                  ? 'bg-blue-600 text-white shadow-2xs'
                  : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
              }`}
            >
              <span className="truncate">{sc.shop_display}</span>
              <span
                className={`font-mono-num text-[11px] font-semibold ${
                  active ? 'text-blue-100' : 'text-slate-500'
                }`}
              >
                {formatLkr(sc.total_price_lkr)}
              </span>
            </button>
          );
        })}
      </div>

      {/* Strictly Single-Shop Side-by-Side Columns (tabbed on < xl, side-by-side on xl+) */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        <div className={mobileShopTab === 'shop_a' ? 'block' : 'hidden xl:block'}>
          <ShopColumnCard
            shop="shop_a"
            sc={shopA}
            isCheaper={comparison.cheaper_shop === 'shop_a'}
            comparePayload={comparePayload}
            powerDisclaimer={powerDisclaimer}
            updating={updatingShop === 'shop_a'}
            onOverride={onOverrideSubstitute}
          />
        </div>
        <div className={mobileShopTab === 'shop_b' ? 'block' : 'hidden xl:block'}>
          <ShopColumnCard
            shop="shop_b"
            sc={shopB}
            isCheaper={comparison.cheaper_shop === 'shop_b'}
            comparePayload={comparePayload}
            powerDisclaimer={powerDisclaimer}
            updating={updatingShop === 'shop_b'}
            onOverride={onOverrideSubstitute}
          />
        </div>
      </div>

      {[...shopA.slot_resolutions, ...shopB.slot_resolutions].some(
        (r) => r.selected_part?.price_label != null,
      ) && (
        <p className="text-right text-[11px] text-slate-500">
          Expected prices are estimated from these two shops&apos; own listings on{' '}
          {shopA.price_date || shopB.price_date || 'unknown date'}; they are not market prices.
        </p>
      )}
    </section>
  );
}
