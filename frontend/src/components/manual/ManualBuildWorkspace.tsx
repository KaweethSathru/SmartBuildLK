import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  HardDrive,
  Info,
  Loader2,
  ShieldAlert,
} from 'lucide-react';
import {
  getManualCatalogue,
  postManualCompare,
  postManualEvaluate,
} from '../../api/client';
import type {
  ManualCatalogueResponse,
  ManualComparePayload,
  ManualComparisonResponse,
  ManualEvaluateResponse,
  PartialBuildSummaryDto,
  ShopId,
  Slot,
  UnifiedPartOptionDto,
} from '../../types/api';
import { ruleStatusClasses } from '../../utils/format';
import { ManualComparisonView } from './ManualComparisonView';
import { ManualSlotRow } from './ManualSlotRow';
import { ManualSummaryBar } from './ManualSummaryBar';
import { PartPickerDrawer } from './PartPickerDrawer';

interface ManualBuildWorkspaceProps {
  smartFilter: boolean;
  selections: Partial<Record<Slot, string | null>>;
  onSelectionsChange: (next: Partial<Record<Slot, string | null>>) => void;
  overridesByShop: Record<ShopId, Partial<Record<Slot, string>>>;
  onOverridesChange: (next: Record<ShopId, Partial<Record<Slot, string>>>) => void;
  comparison: ManualComparisonResponse | null;
  onComparisonChange: (next: ManualComparisonResponse | null) => void;
  powerDisclaimer: string;
}

const EMPTY_SUMMARY: PartialBuildSummaryDto = {
  parts_chosen_count: 0,
  estimated_total_min_lkr: 0,
  estimated_total_max_lkr: 0,
  estimated_power_w: 0,
  suggested_psu_w: 0,
};

export function ManualBuildWorkspace({
  smartFilter,
  selections,
  onSelectionsChange,
  overridesByShop,
  onOverridesChange,
  comparison,
  onComparisonChange,
  powerDisclaimer,
}: ManualBuildWorkspaceProps) {
  const [catalogue, setCatalogue] = useState<ManualCatalogueResponse | null>(null);
  const [catLoading, setCatLoading] = useState(true);
  const [catError, setCatError] = useState<string | null>(null);

  const [evaluation, setEvaluation] = useState<ManualEvaluateResponse | null>(null);
  const [pickerSlot, setPickerSlot] = useState<Slot | null>(null);

  const [comparing, setComparing] = useState(false);
  const [updatingShop, setUpdatingShop] = useState<ShopId | null>(null);
  const [compareError, setCompareError] = useState<string | null>(null);
  const comparisonRef = useRef<HTMLDivElement | null>(null);

  // Load 307-SKU unified catalogue once
  useEffect(() => {
    let cancelled = false;
    setCatLoading(true);
    setCatError(null);
    getManualCatalogue()
      .then((res) => {
        if (!cancelled) setCatalogue(res);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setCatError(err instanceof Error ? err.message : 'Failed to load unified catalogue.');
        }
      })
      .finally(() => {
        if (!cancelled) setCatLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Index unified options by key for instant display lookup
  const optionsByKey = useMemo(() => {
    const map = new Map<string, UnifiedPartOptionDto>();
    if (!catalogue) return map;
    for (const slot of catalogue.slot_order) {
      for (const opt of catalogue.by_slot[slot] ?? []) {
        map.set(opt.key, opt);
      }
    }
    return map;
  }, [catalogue]);

  const selSig = JSON.stringify(selections);

  // Live partial-build evaluation (summary, readiness, live R1-R13, per-slot compatible counts)
  useEffect(() => {
    if (!catalogue) return;
    let cancelled = false;
    postManualEvaluate({
      selections,
      smart_filter: smartFilter,
    })
      .then((res) => {
        if (!cancelled) setEvaluation(res);
      })
      .catch(() => {
        // Handled cleanly via top-level offline banner if API is down
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalogue, selSig, smartFilter]);

  const buildComparePayload = useCallback(
    (ov: Record<ShopId, Partial<Record<Slot, string>>>): ManualComparePayload => {
      const hasAnyOverride =
        Object.keys(ov.shop_a).length > 0 || Object.keys(ov.shop_b).length > 0;
      return {
        selections,
        overrides_by_shop: hasAnyOverride ? ov : null,
        use_case: null,
        resolution: null,
      };
    },
    [selections],
  );

  const handleSelectPart = (slot: Slot, option: UnifiedPartOptionDto) => {
    const nextSel: Partial<Record<Slot, string | null>> = { ...selections, [slot]: option.key };
    onSelectionsChange(nextSel);
    // Clear stale comparison & overrides for changed slot
    onOverridesChange({ shop_a: {}, shop_b: {} });
    onComparisonChange(null);
    setCompareError(null);
  };

  const handleClearSlot = (slot: Slot) => {
    const nextSel: Partial<Record<Slot, string | null>> = { ...selections };
    delete nextSel[slot];
    onSelectionsChange(nextSel);
    onOverridesChange({ shop_a: {}, shop_b: {} });
    onComparisonChange(null);
    setCompareError(null);
  };

  const handleCompare = async () => {
    setComparing(true);
    setCompareError(null);
    try {
      const res = await postManualCompare(buildComparePayload(overridesByShop));
      onComparisonChange(res);
      window.setTimeout(() => {
        comparisonRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 60);
    } catch (err) {
      setCompareError(err instanceof Error ? err.message : 'Failed to compare shops.');
    } finally {
      setComparing(false);
    }
  };

  const handleOverrideSubstitute = async (shop: ShopId, slot: Slot, partId: string) => {
    const nextOverrides: Record<ShopId, Partial<Record<Slot, string>>> = {
      shop_a: { ...overridesByShop.shop_a },
      shop_b: { ...overridesByShop.shop_b },
    };
    nextOverrides[shop][slot] = partId;
    onOverridesChange(nextOverrides);

    setUpdatingShop(shop);
    setCompareError(null);
    try {
      const res = await postManualCompare(buildComparePayload(nextOverrides));
      onComparisonChange(res);
    } catch (err) {
      setCompareError(err instanceof Error ? err.message : 'Failed to apply substitute swap.');
    } finally {
      setUpdatingShop(null);
    }
  };

  if (catLoading) {
    return (
      <div className="flex flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white py-20 text-center shadow-2xs">
        <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
        <h2 className="mt-4 text-base font-bold text-slate-900">
          Loading Unified Two-Shop Catalogue…
        </h2>
        <p className="mt-1 text-xs text-slate-500">
          Deduplicating Gamestreet &amp; MSK Computers inventory across all 9 slots.
        </p>
      </div>
    );
  }

  if (catError || !catalogue) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        <div className="font-bold">Unable to load Manual Build catalogue</div>
        <p className="mt-1 text-xs">{catError ?? 'No catalogue data received.'}</p>
      </div>
    );
  }

  const summary = evaluation?.summary ?? EMPTY_SUMMARY;
  const isReady = evaluation?.is_ready ?? false;
  const missingMessages = evaluation?.missing_messages ?? [];
  const liveRules = evaluation?.live_rules ?? [];

  const hasAnySelection = Object.values(selections).some(Boolean);
  const hasStorage = Boolean(selections.ssd || selections.hdd);
  const selectedCpu = selections.cpu ? optionsByKey.get(selections.cpu) ?? null : null;
  const cpuNeedsDedicatedGpu =
    selectedCpu !== null && selectedCpu.specs.integrated_graphics === false;

  // Free Mode safety fallback ONLY: surface genuine hardware mismatch `fail` rules
  // between already-selected parts (never shown when Smart Filter is ON; never shows
  // missing-part / unverified noise).
  const freeModeConflicts = !smartFilter
    ? liveRules.filter((r) => {
        if (r.status !== 'fail') return false;
        if (r.rule_id === 'R10' && !hasStorage) return false;
        if (r.rule_id === 'R8' && !selections.gpu) return false;
        if (/\bmissing\b/i.test(r.reason)) return false;
        return true;
      })
    : [];

  const activePickerLabel = pickerSlot ? catalogue.slot_labels[pickerSlot] ?? pickerSlot : '';

  return (
    <div className="space-y-5">
      {/* Sticky Live Partial-Build Summary Bar */}
      <ManualSummaryBar
        summary={summary}
        powerDisclaimer={evaluation?.power_disclaimer ?? powerDisclaimer}
        isReady={isReady}
        missingMessages={missingMessages}
        comparing={comparing}
        onCompare={() => void handleCompare()}
      />

      {/* Free Mode ONLY: compact conflict banner for genuine hardware mismatches */}
      {freeModeConflicts.length > 0 && (
        <section className="rounded-xl border border-rose-200 bg-rose-50/80 p-3.5 shadow-2xs space-y-2">
          <div className="flex items-center gap-2 text-xs font-bold text-rose-800">
            <ShieldAlert className="h-4 w-4 shrink-0 text-rose-600" />
            <span>
              Free Mode Compatibility Conflict{freeModeConflicts.length > 1 ? 's' : ''} (
              {freeModeConflicts.length})
            </span>
          </div>
          <div className="space-y-1.5">
            {freeModeConflicts.map((r) => {
              const st = ruleStatusClasses(r.status);
              return (
                <div
                  key={`conflict-${r.rule_id}`}
                  className="flex items-start gap-2 rounded-lg border border-rose-200 bg-white/80 px-2.5 py-1.5 text-xs"
                >
                  <span
                    className={`mt-0.5 shrink-0 rounded border px-1.5 py-0.5 font-mono-num text-[10px] font-bold ${st.badge}`}
                  >
                    {r.rule_id}
                  </span>
                  <span className="text-slate-700 leading-relaxed">{r.reason}</span>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Guided 9-Slot Component Builder */}
      <section className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold text-slate-900">
            Component Picker (Guided Build Order)
          </h2>
          <div className="flex flex-wrap items-center gap-2 font-mono-num text-[11px] text-slate-500">
            <span>{catalogue.total_unique_skus} unique SKUs</span>
            <span>&bull;</span>
            <span className="text-emerald-700">{catalogue.availability_counts.both} both shops</span>
            <span>&bull;</span>
            <span className="text-blue-700">
              {catalogue.availability_counts.shop_a} {catalogue.shop_display_names.shop_a} only
            </span>
            <span>&bull;</span>
            <span className="text-indigo-700">
              {catalogue.availability_counts.shop_b} {catalogue.shop_display_names.shop_b} only
            </span>
          </div>
        </div>

        <div className="space-y-2.5">
          {catalogue.slot_order.map((slot) => {
            const selectedKey = selections[slot] ?? null;
            const selectedOpt = selectedKey ? optionsByKey.get(selectedKey) ?? null : null;
            const compatCount =
              evaluation?.slots[slot]?.compatible_count ?? catalogue.by_slot[slot]?.length ?? 0;

            let isMissingRequired = false;
            let missingHint: string | undefined;
            if (hasAnySelection && !selectedOpt) {
              if (
                slot === 'cpu' ||
                slot === 'motherboard' ||
                slot === 'ram' ||
                slot === 'cooler' ||
                slot === 'psu' ||
                slot === 'case'
              ) {
                isMissingRequired = true;
              } else if ((slot === 'ssd' || slot === 'hdd') && !hasStorage) {
                isMissingRequired = true;
                missingHint = 'Select at least one SSD or HDD';
              } else if (slot === 'gpu' && cpuNeedsDedicatedGpu) {
                isMissingRequired = true;
                missingHint = 'Required — selected CPU has no iGPU';
              }
            }

            return (
              <div key={slot} className="space-y-2.5">
                {slot === 'ssd' && (
                  <div className="flex items-center gap-2 pt-2 text-xs font-semibold text-slate-600">
                    <HardDrive className="h-4 w-4 text-blue-600" />
                    <span>Storage — Choose SSD only, HDD only, or SSD + HDD (at least one drive)</span>
                  </div>
                )}

                <ManualSlotRow
                  slot={slot}
                  slotLabel={catalogue.slot_labels[slot] ?? slot}
                  selected={selectedOpt}
                  compatibleCount={compatCount}
                  smartFilter={smartFilter}
                  isMissingRequired={isMissingRequired}
                  missingHint={missingHint}
                  onOpenPicker={(s) => setPickerSlot(s)}
                  onClearSlot={handleClearSlot}
                />
              </div>
            );
          })}
        </div>
        {Object.values(selections).some((k) => {
          const opt = k ? optionsByKey.get(k) : undefined;
          return opt?.price_label != null;
        }) && (
          <p className="text-right text-[11px] text-slate-500">
            Expected prices are estimated from these two shops&apos; own listings on{' '}
            {comparison?.by_shop.shop_a?.price_date ?? '2026-11-14'}; they are not market prices.
          </p>
        )}
      </section>

      {/* Comparison error */}
      {compareError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
          <div className="font-bold">Shop Comparison Error</div>
          <p className="mt-0.5">{compareError}</p>
        </div>
      )}

      {/* Two-Shop Side-by-Side Comparison View */}
      <div ref={comparisonRef}>
        {comparison ? (
          <ManualComparisonView
            comparison={comparison}
            comparePayload={buildComparePayload(overridesByShop)}
            powerDisclaimer={evaluation?.power_disclaimer ?? powerDisclaimer}
            updatingShop={updatingShop}
            onOverrideSubstitute={(shop, slot, pid) => void handleOverrideSubstitute(shop, slot, pid)}
          />
        ) : (
          <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4 text-xs text-slate-600">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" />
            <div>
              Once your required components and at least one storage drive (SSD or HDD) are chosen,
              click <strong className="text-slate-900">Build &amp; Compare Shops</strong> in the top
              summary bar to resolve exact prices and automatic compatible substitutes independently
              for <strong className="text-slate-900">{catalogue.shop_display_names.shop_a}</strong>{' '}
              and <strong className="text-slate-900">{catalogue.shop_display_names.shop_b}</strong>.
            </div>
          </div>
        )}
      </div>

      {/* Visual Slide-Over Part Picker Drawer */}
      <PartPickerDrawer
        slot={pickerSlot}
        slotLabel={activePickerLabel}
        selections={selections}
        smartFilter={smartFilter}
        onClose={() => setPickerSlot(null)}
        onSelectPart={handleSelectPart}
        onClearSlot={handleClearSlot}
      />
    </div>
  );
}
