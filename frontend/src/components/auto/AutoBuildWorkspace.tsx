import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeftRight,
  ArrowUpRight,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  Sparkles,
  Wrench,
  X,
  Zap,
} from 'lucide-react';
import {
  downloadExportBlob,
  postAutoCompatibleParts,
  postAutoEditBuild,
  postAutoFixBuild,
  postAutoWhatIf,
} from '../../api/client';
import type {
  PartDto,
  RecommendationResponse,
  ShopId,
  Slot,
} from '../../types/api';
import { formatLkr, formatWatts, psuBandClasses } from '../../utils/format';
import { BuildPartCard } from './BuildPartCard';
import { DiagnosticsTabs } from './DiagnosticsTabs';

interface AutoBuildWorkspaceProps {
  recommendation: RecommendationResponse | null;
  solving: boolean;
  solveError: string | null;
  powerDisclaimer: string;
  onRecommendationChange: (next: RecommendationResponse) => void;
  onAcceptSsdOnlyFallback: () => void;
  onApplyWhatIfBudget: (nextBudgetLkr: number) => void;
}

export function AutoBuildWorkspace({
  recommendation,
  solving,
  solveError,
  powerDisclaimer,
  onRecommendationChange,
  onAcceptSsdOnlyFallback,
  onApplyWhatIfBudget,
}: AutoBuildWorkspaceProps) {
  const [activeShop, setActiveShop] = useState<ShopId>('shop_a');
  const [lockedSlots, setLockedSlots] = useState<Slot[]>([]);
  const [editedPartIds, setEditedPartIds] = useState<Partial<Record<Slot, string>>>({});
  const [compatCache, setCompatCache] = useState<Partial<Record<Slot, PartDto[]>>>({});
  const [compatLoadingSlot, setCompatLoadingSlot] = useState<Slot | null>(null);
  const [actionBusy, setActionBusy] = useState<'swap' | 'fix' | 'whatif' | 'csv' | 'pdf' | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [fixNotes, setFixNotes] = useState<string[]>([]);
  const [whatIfRec, setWhatIfRec] = useState<RecommendationResponse | null>(null);

  // Reset shop/locks/caches whenever a fresh recommendation arrives from Auto Build
  const recKey = recommendation
    ? `${recommendation.chosen_shop}-${recommendation.request.budget_lkr}-${recommendation.request.storage_mode}-${recommendation.request.style}-${recommendation.request.uses.join(',')}`
    : '';

  useEffect(() => {
    if (!recommendation) return;
    if (recommendation.chosen_shop) {
      setActiveShop(recommendation.chosen_shop);
    } else if (recommendation.results_by_shop.shop_a?.build) {
      setActiveShop('shop_a');
    } else if (recommendation.results_by_shop.shop_b?.build) {
      setActiveShop('shop_b');
    }
    setLockedSlots([]);
    setEditedPartIds({});
    setCompatCache({});
    setFixNotes([]);
    setWhatIfRec(null);
    setActionError(null);
  }, [recKey]);

  if (solving && !recommendation) {
    return (
      <div className="flex flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white py-20 text-center shadow-2xs">
        <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
        <h2 className="mt-4 text-base font-bold text-slate-900">
          Optimising across Gamestreet &amp; MSK Computers…
        </h2>
        <p className="mt-1 text-xs text-slate-500">
          Running deterministic CP-SAT solver with compatibility rules R1–R13.
        </p>
      </div>
    );
  }

  if (solveError && !recommendation) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        <div className="font-bold">Could not generate recommendation</div>
        <p className="mt-1 text-xs">{solveError}</p>
      </div>
    );
  }

  if (!recommendation) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-2xs">
        <Sparkles className="mx-auto h-8 w-8 text-blue-600" />
        <h2 className="mt-3 text-base font-bold text-slate-900">Ready to Build</h2>
        <p className="mt-1 text-xs text-slate-500">
          Select your use case, storage mode, and budget in the sidebar, then click{' '}
          <strong>Auto Build</strong>.
        </p>
      </div>
    );
  }

  const activeResult = recommendation.results_by_shop[activeShop];
  const otherShop: ShopId = activeShop === 'shop_a' ? 'shop_b' : 'shop_a';
  const otherResult = recommendation.results_by_shop[otherShop];
  const activeBuild = activeResult?.build ?? null;

  // Infeasible state (neither shop could form a valid build)
  if (!activeResult || !activeBuild) {
    const fallback = recommendation.fallback_offer;
    return (
      <div className="space-y-4">
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-rose-900">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
            <div>
              <h2 className="text-sm font-bold">No feasible build for this configuration</h2>
              <p className="mt-1 text-xs leading-relaxed text-rose-800">
                {recommendation.choice_reason}
              </p>
            </div>
          </div>
        </div>

        {/* Explicit SSD-Only Fallback Offer (Section 11.7 — never silently relabelled) */}
        {fallback?.build && (
          <div className="rounded-2xl border border-amber-300 bg-amber-50 p-5 text-amber-950 shadow-2xs">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="max-w-2xl">
                <div className="inline-flex items-center gap-1.5 rounded-full bg-amber-200/80 px-2.5 py-0.5 text-[11px] font-bold text-amber-900">
                  SSD-Only Fallback Available (Does Not Match SSD + HDD Mode)
                </div>
                <h3 className="mt-2 text-sm font-bold">
                  {fallback.build.shop_display} can build an SSD-only PC for{' '}
                  <span className="font-mono-num">{formatLkr(fallback.build.total_price_lkr)}</span>
                </h3>
                {fallback.changes.length > 0 && (
                  <p className="mt-1 text-xs leading-relaxed text-amber-900/90">
                    {fallback.changes[0]}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={onAcceptSsdOnlyFallback}
                className="rounded-xl bg-amber-600 px-4 py-2 text-xs font-bold text-white shadow-2xs transition hover:bg-amber-700"
              >
                Accept SSD-Only Fallback
              </button>
            </div>
          </div>
        )}
      </div>
    );
  }

  // Required-slot counter (Section 22.7: N = 8 with GPU, 7 without; excluding conditional HDD)
  const gpuRequired =
    recommendation.request.uses.some((u) => u === 'gaming' || u === 'video_editing') ||
    recommendation.request.gpu_brand !== 'any' ||
    Boolean(activeBuild.parts_by_slot.gpu);
  const requiredSlotsTotal = gpuRequired ? 8 : 7;
  const requiredSlotsSelected = activeBuild.parts.filter((p) => p.slot !== 'hdd').length;

  const partIdsMap = Object.fromEntries(
    activeBuild.parts.map((p) => [p.slot, p.part_id]),
  ) as Partial<Record<Slot, string>>;
  const otherPartIdsMap = otherResult?.build
    ? (Object.fromEntries(
        otherResult.build.parts.map((p) => [p.slot, p.part_id]),
      ) as Partial<Record<Slot, string>>)
    : null;

  const hasRuleFailure = activeResult.rules.some(
    (r) => r.status === 'fail' || r.status === 'unverified',
  );
  const isOverBudget =
    activeBuild.money_left_lkr != null && activeBuild.money_left_lkr < 0;

  const handleToggleLock = (slot: Slot) => {
    setLockedSlots((prev) =>
      prev.includes(slot) ? prev.filter((s) => s !== slot) : [...prev, slot],
    );
  };

  const handleRequestCompatible = async (slot: Slot) => {
    setCompatLoadingSlot(slot);
    setActionError(null);
    try {
      const res = await postAutoCompatibleParts({
        shop: activeShop,
        storage_mode: activeBuild.storage_mode,
        slot,
        part_ids_by_slot: partIdsMap,
      });
      setCompatCache((prev) => ({ ...prev, [slot]: res.parts }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to fetch compatible parts.');
    } finally {
      setCompatLoadingSlot(null);
    }
  };

  const handleSwapPart = async (slot: Slot, newPartId: string) => {
    setActionBusy('swap');
    setActionError(null);
    try {
      const nextPartIds: Partial<Record<Slot, string>> = { ...partIdsMap, [slot]: newPartId };
      const updated = await postAutoEditBuild({
        request: recommendation.request,
        shop: activeShop,
        storage_mode: activeBuild.storage_mode,
        part_ids_by_slot: nextPartIds,
        locked_slots: lockedSlots,
        other_shop_part_ids: otherPartIdsMap,
        choice_reason: recommendation.choice_reason,
      });
      onRecommendationChange(updated);
      setEditedPartIds((prev) => ({ ...prev, [slot]: newPartId }));
      setCompatCache({}); // Re-evaluate compatible lists against updated build
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to apply part swap.');
    } finally {
      setActionBusy(null);
    }
  };

  const handleFixBuild = async () => {
    setActionBusy('fix');
    setActionError(null);
    setFixNotes([]);
    try {
      const res = await postAutoFixBuild({
        request: recommendation.request,
        shop: activeShop,
        storage_mode: activeBuild.storage_mode,
        part_ids_by_slot: partIdsMap,
        edited_part_ids: editedPartIds,
        locked_slots: lockedSlots,
      });
      if (res.recommendation) {
        // Preserve the other shop's existing result cleanly when updating
        const merged: RecommendationResponse = {
          ...res.recommendation,
          results_by_shop: {
            ...recommendation.results_by_shop,
            ...res.recommendation.results_by_shop,
          },
        };
        onRecommendationChange(merged);
        setFixNotes(
          res.solve_result.changes.length > 0
            ? res.solve_result.changes
            : ['Build verified — no part replacements were needed.'],
        );
        setCompatCache({});
      } else {
        setActionError(
          res.solve_result.blocking.join('; ') || 'Auto-Fix could not find a feasible repair.',
        );
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Auto-Fix failed.');
    } finally {
      setActionBusy(null);
    }
  };

  const handleWhatIf = async () => {
    setActionBusy('whatif');
    setActionError(null);
    try {
      const nextRec = await postAutoWhatIf(recommendation.request);
      setWhatIfRec(nextRec);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'What-If calculation failed.');
    } finally {
      setActionBusy(null);
    }
  };

  const handleExport = async (fmt: 'csv' | 'pdf') => {
    setActionBusy(fmt);
    setActionError(null);
    try {
      await downloadExportBlob(fmt, {
        mode: 'auto',
        shop: activeShop,
        auto_state: {
          request: recommendation.request,
          shop: activeShop,
          storage_mode: activeBuild.storage_mode,
          part_ids_by_slot: partIdsMap,
          locked_slots: lockedSlots,
          other_shop_part_ids: otherPartIdsMap,
          choice_reason: recommendation.choice_reason,
        },
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : `Failed to export ${fmt.toUpperCase()}.`);
    } finally {
      setActionBusy(null);
    }
  };

  const psuStyle = activeResult.psu_load ? psuBandClasses(activeResult.psu_load.band) : null;

  // Compute What-If upgrades summary when open
  const whatIfShop = whatIfRec?.chosen_shop;
  const whatIfRes = whatIfShop ? whatIfRec?.results_by_shop[whatIfShop] : null;
  const whatIfUpgrades: string[] = [];
  if (whatIfRes?.build) {
    for (const p of whatIfRes.build.parts) {
      const prev = activeBuild.parts_by_slot[p.slot];
      if (!prev || prev.name !== p.name) {
        whatIfUpgrades.push(`${p.slot_label}: ${prev ? `${prev.name} → ` : ''}${p.name}`);
      }
    }
  }

  return (
    <div className="space-y-5">
      {/* KPI Summary Strip */}
      <section className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Active Retailer
          </div>
          <div className="mt-1.5 flex items-center gap-2">
            <span className="text-base font-bold text-slate-900">{activeResult.shop_display}</span>
            {recommendation.chosen_shop === activeShop && (
              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                Best
              </span>
            )}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">{activeBuild.storage_mode_label}</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Total Price
          </div>
          <div className="mt-1.5 font-mono-num text-lg font-bold text-slate-900">
            {formatLkr(activeBuild.total_price_lkr)}
          </div>
          <div
            className={`mt-1 font-mono-num text-[11px] font-medium ${
              isOverBudget ? 'text-rose-600' : 'text-emerald-700'
            }`}
          >
            {activeBuild.money_left_lkr != null
              ? isOverBudget
                ? `Over by ${formatLkr(Math.abs(activeBuild.money_left_lkr))}`
                : `${formatLkr(activeBuild.money_left_lkr)} left`
              : '—'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Suitability Score
          </div>
          <div className="mt-1.5 font-mono-num text-lg font-bold text-blue-700">
            {activeResult.suitability_pct != null
              ? `${activeResult.suitability_pct.toFixed(1)}%`
              : '—'}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">Decision score (not FPS)</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <span>Power &amp; PSU</span>
            <Zap className="h-3.5 w-3.5 text-blue-600" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="font-mono-num text-lg font-bold text-slate-900">
              {formatWatts(activeResult.peak_w)}
            </span>
            {activeResult.psu_load && psuStyle && (
              <span
                className={`rounded-full border px-2 py-0.5 font-mono-num text-[10px] font-bold ${psuStyle.pill}`}
              >
                {activeResult.psu_load.load_pct.toFixed(0)}% load
              </span>
            )}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            Rec. PSU: <span className="font-mono-num">{formatWatts(activeResult.recommended_psu_w)}</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Build Status
          </div>
          <div className="mt-1.5 font-mono-num text-lg font-bold text-slate-900">
            {requiredSlotsSelected} / {requiredSlotsTotal}
          </div>
          <div className="mt-1 flex items-center gap-1.5 text-[11px]">
            {hasRuleFailure ? (
              <span className="font-semibold text-rose-600">Rule conflict — click Fix</span>
            ) : (
              <span className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                <CheckCircle2 className="h-3 w-3" />
                required selected
              </span>
            )}
          </div>
        </div>
      </section>

      {/* Action Toolbar */}
      <section className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-2xs">
        <div className="flex flex-wrap items-center gap-2">
          {otherResult?.build && (
            <button
              type="button"
              onClick={() => {
                setActiveShop(otherShop);
                setCompatCache({});
                setLockedSlots([]);
                setEditedPartIds({});
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700"
            >
              <ArrowLeftRight className="h-3.5 w-3.5" />
              <span>
                Show {otherResult.shop_display} ({formatLkr(otherResult.build.total_price_lkr)})
              </span>
            </button>
          )}

          <button
            type="button"
            disabled={actionBusy !== null}
            onClick={() => void handleFixBuild()}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
              hasRuleFailure || isOverBudget
                ? 'bg-amber-600 text-white hover:bg-amber-700'
                : 'border border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700'
            }`}
          >
            {actionBusy === 'fix' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Wrench className="h-3.5 w-3.5" />
            )}
            <span>Fix My Build</span>
          </button>

          <button
            type="button"
            disabled={actionBusy !== null}
            onClick={() => void handleWhatIf()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100 disabled:opacity-50"
          >
            {actionBusy === 'whatif' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ArrowUpRight className="h-3.5 w-3.5" />
            )}
            <span>What-If Next Budget</span>
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={actionBusy !== null}
            onClick={() => void handleExport('csv')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
          >
            {actionBusy === 'csv' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
            )}
            <span>Export CSV</span>
          </button>
          <button
            type="button"
            disabled={actionBusy !== null}
            onClick={() => void handleExport('pdf')}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50"
          >
            {actionBusy === 'pdf' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Download className="h-3.5 w-3.5" />
            )}
            <span>Export PDF</span>
          </button>
        </div>
      </section>

      {/* Action feedback alerts */}
      {actionError && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError(null)} aria-label="Dismiss error">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {fixNotes.length > 0 && (
        <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4 text-xs text-blue-950">
          <div className="flex items-center justify-between">
            <span className="font-bold">Auto-Fix Results ({activeResult.shop_display})</span>
            <button type="button" onClick={() => setFixNotes([])} aria-label="Dismiss Auto-Fix notes">
              <X className="h-4 w-4 text-blue-700" />
            </button>
          </div>
          <ul className="mt-1.5 list-disc space-y-1 pl-4">
            {fixNotes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </div>
      )}

      {/* What-If Next Budget Step Panel */}
      {whatIfRec && whatIfRes?.build && (
        <div className="rounded-xl border border-blue-200 bg-blue-50/60 p-4 text-xs">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="font-bold text-blue-950">
                What-If at Next Budget Step:{' '}
                <span className="font-mono-num text-blue-700">
                  {formatLkr(whatIfRec.request.budget_lkr)}
                </span>{' '}
                ({whatIfRes.shop_display})
              </div>
              <p className="mt-1 text-blue-900/90">
                Total{' '}
                <span className="font-mono-num font-semibold">
                  {formatLkr(whatIfRes.build.total_price_lkr)}
                </span>{' '}
                &bull; Suitability{' '}
                <span className="font-mono-num font-semibold">
                  {whatIfRes.suitability_pct != null ? `${whatIfRes.suitability_pct.toFixed(1)}%` : '—'}
                </span>
                {activeResult.suitability_pct != null && whatIfRes.suitability_pct != null && (
                  <span className="ml-1 font-mono-num font-bold text-emerald-700">
                    (
                    {whatIfRes.suitability_pct - activeResult.suitability_pct >= 0 ? '+' : ''}
                    {(whatIfRes.suitability_pct - activeResult.suitability_pct).toFixed(1)} pts)
                  </span>
                )}
              </p>
              {whatIfUpgrades.length > 0 ? (
                <ul className="mt-2 list-disc space-y-0.5 pl-4 text-slate-700">
                  {whatIfUpgrades.map((u) => (
                    <li key={u}>{u}</li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1.5 text-slate-600">
                  Same core components — your current budget already captures this performance tier.
                </p>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  onApplyWhatIfBudget(whatIfRec.request.budget_lkr);
                  setWhatIfRec(null);
                }}
                className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-blue-700"
              >
                Use {formatLkr(whatIfRec.request.budget_lkr)}
              </button>
              <button
                type="button"
                onClick={() => setWhatIfRec(null)}
                className="rounded-lg p-1 text-slate-500 hover:bg-blue-100"
                aria-label="Close What-If"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Component Build List */}
      <section className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold text-slate-900">
            Recommended Components ({activeResult.shop_display})
          </h2>
          <span className="text-[11px] text-slate-500">
            Lock preferred parts or swap any slot with verified same-shop compatible options
          </span>
        </div>

        <div className="space-y-2.5">
          {activeBuild.parts.map((part) => (
            <BuildPartCard
              key={`${part.slot}-${part.part_id}`}
              part={part}
              isLocked={lockedSlots.includes(part.slot)}
              onToggleLock={handleToggleLock}
              compatibleOptions={compatCache[part.slot] ?? null}
              loadingCompatible={compatLoadingSlot === part.slot}
              onRequestCompatible={(slot) => void handleRequestCompatible(slot)}
              onSwapPart={(slot, pid) => void handleSwapPart(slot, pid)}
              swapping={actionBusy === 'swap'}
            />
          ))}
        </div>

        <div className="space-y-1 text-right text-[11px] text-slate-500">
          {activeBuild.parts.some((p) => p.price_label != null) && (
            <div>
              Expected prices are estimated from these two shops&apos; own listings on{' '}
              {activeResult.price_date}; they are not market prices.
            </div>
          )}
          <div>{activeResult.mandatory_footer}</div>
        </div>
      </section>

      {/* 6-Tab Diagnostics & Analytics Panel */}
      <DiagnosticsTabs
        recommendation={recommendation}
        activeShop={activeShop}
        activeResult={activeResult}
        powerDisclaimer={powerDisclaimer}
        onSelectShop={(s) => {
          setActiveShop(s);
          setCompatCache({});
          setLockedSlots([]);
          setEditedPartIds({});
        }}
      />
    </div>
  );
}
