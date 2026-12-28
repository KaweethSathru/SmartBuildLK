import { useState } from 'react';
import { ArrowLeftRight, ChevronDown, Loader2, Lock, Unlock } from 'lucide-react';
import { resolveAssetUrl } from '../../api/client';
import type { PartDto, Slot } from '../../types/api';
import { formatLkr, formatPartSpecBadges } from '../../utils/format';
import { FairPriceChip } from '../common/FairPriceChip';

interface BuildPartCardProps {
  part: PartDto;
  isLocked: boolean;
  onToggleLock: (slot: Slot) => void;
  compatibleOptions: PartDto[] | null;
  loadingCompatible: boolean;
  onRequestCompatible: (slot: Slot) => void;
  onSwapPart: (slot: Slot, newPartId: string) => void;
  swapping: boolean;
}

function fallbackPlaceholderForSlot(slot: Slot): string {
  const name = slot === 'cooler' ? 'air_cooler' : slot;
  return resolveAssetUrl(`/assets/images/placeholders/${name}.svg`);
}

export function BuildPartCard({
  part,
  isLocked,
  onToggleLock,
  compatibleOptions,
  loadingCompatible,
  onRequestCompatible,
  onSwapPart,
  swapping,
}: BuildPartCardProps) {
  const [swapOpen, setSwapOpen] = useState(false);
  const [imgSrc, setImgSrc] = useState(() => resolveAssetUrl(part.image_url));

  // Keep image synced if part changes
  const expectedUrl = resolveAssetUrl(part.image_url);
  if (imgSrc !== expectedUrl && !imgSrc.includes('/placeholders/')) {
    setImgSrc(expectedUrl);
  }

  const specBadges = formatPartSpecBadges(part);
  const metricEntries = Object.entries(part.metrics).filter(
    ([, m]) => m.score != null && m.percentile != null,
  );
  const sharePct = part.budget_share_pct ?? 0;

  const handleToggleSwap = () => {
    const next = !swapOpen;
    setSwapOpen(next);
    if (next && compatibleOptions === null && !loadingCompatible) {
      onRequestCompatible(part.slot);
    }
  };

  return (
    <div
      className={`rounded-xl border bg-white p-4 shadow-2xs transition ${
        isLocked ? 'border-blue-300 ring-1 ring-blue-100' : 'border-slate-200 hover:border-slate-300'
      }`}
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        {/* Left: Thumbnail + Slot + Name + Specs + Metrics */}
        <div className="flex items-start gap-3.5 min-w-0 flex-1">
          <div className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-50 p-1.5">
            <img
              src={imgSrc}
              alt={part.name}
              onError={() => setImgSrc(fallbackPlaceholderForSlot(part.slot))}
              className="h-full w-full object-contain"
            />
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide text-slate-700">
                {part.slot_label}
              </span>
              {part.brand && (
                <span className="text-[11px] font-medium text-slate-400">{part.brand}</span>
              )}
              {isLocked && (
                <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-semibold text-blue-700">
                  <Lock className="h-2.5 w-2.5" />
                  Soft-locked
                </span>
              )}
            </div>

            <h3 className="mt-1 break-words text-sm font-bold text-slate-900 leading-snug">{part.name}</h3>

            {/* Specs */}
            {specBadges.length > 0 && (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {specBadges.map((b) => (
                  <span
                    key={b}
                    className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono-num text-[11px] text-slate-600"
                  >
                    {b}
                  </span>
                ))}
              </div>
            )}

            {/* Benchmark tier + percentile + raw score + ML-3 estimate badge (Sections 7.1, 8.1, 24.1.10) */}
            {metricEntries.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {metricEntries.map(([key, m]) => {
                  const isEstimated = m.type === 'estimated';
                  const hasInterval = isEstimated && m.est_low != null && m.est_high != null;
                  const estTooltip = isEstimated
                    ? `This ${part.slot === 'cpu' ? 'processor' : 'graphics card'} has no published render benchmark. The score was estimated by a ${m.est_model ?? 'regression'} model trained on audited benchmarked ${part.slot === 'cpu' ? 'processors' : 'graphics cards'}; 80% of similar estimates fall inside this range.`
                    : undefined;
                  return (
                    <span
                      key={key}
                      title={estTooltip}
                      className={`inline-flex flex-wrap items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] ${
                        isEstimated
                          ? 'border-amber-200 bg-amber-50/80 text-amber-950'
                          : 'border-blue-100 bg-blue-50/70 text-blue-900'
                      }`}
                    >
                      <span className="font-semibold">{key}</span>
                      <span className="font-mono-num text-blue-700">
                        {m.tier_label} &bull; P{Math.round(m.percentile ?? 0)}
                      </span>
                      <span className="font-mono-num text-[10px] text-slate-600">
                        (score {Number(m.score ?? 0).toFixed(1)}
                        {hasInterval
                          ? `, est. ${Number(m.est_low).toFixed(1)}–${Number(m.est_high).toFixed(1)}`
                          : m.type !== 'measured'
                            ? `, ${m.type}`
                            : ''}
                        )
                      </span>
                      {isEstimated && (
                        <span className="rounded bg-amber-200/80 px-1.5 py-0.2 text-[10px] font-bold text-amber-900">
                          Estimated by ML
                        </span>
                      )}
                    </span>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right: Price + Budget Share + Actions */}
        <div className="flex flex-row flex-wrap items-center justify-between gap-2.5 border-t border-slate-100 pt-3 sm:flex-col sm:flex-nowrap sm:items-end sm:justify-center sm:border-t-0 sm:pt-0 sm:min-w-[180px]">
          <div className="text-left sm:text-right">
            <div className="flex flex-wrap items-center gap-1.5 sm:justify-end">
              <span className="font-mono-num text-base font-bold text-slate-900">
                {formatLkr(part.price_lkr)}
              </span>
              <FairPriceChip
                label={part.price_label}
                lowLkr={part.fair_price_low_lkr}
                highLkr={part.fair_price_high_lkr}
                gapPct={part.price_gap_pct}
              />
            </div>
            {part.budget_share_pct != null && (
              <div className="mt-1 flex items-center gap-2 sm:justify-end">
                <div className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-blue-600"
                    style={{ width: `${Math.min(100, Math.max(2, sharePct))}%` }}
                  />
                </div>
                <span className="font-mono-num text-[11px] text-slate-500">
                  {sharePct.toFixed(1)}%
                </span>
              </div>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => onToggleLock(part.slot)}
              title={isLocked ? 'Unlock slot' : 'Soft-lock this part during Auto-Fix'}
              className={`inline-flex min-h-[36px] items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
                isLocked
                  ? 'border-blue-300 bg-blue-50 text-blue-700 hover:bg-blue-100'
                  : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
              }`}
            >
              {isLocked ? <Lock className="h-3.5 w-3.5" /> : <Unlock className="h-3.5 w-3.5" />}
              <span>{isLocked ? 'Locked' : 'Lock'}</span>
            </button>

            <button
              type="button"
              onClick={handleToggleSwap}
              className={`inline-flex min-h-[36px] items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
                swapOpen
                  ? 'border-blue-500 bg-blue-600 text-white'
                  : 'border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700'
              }`}
            >
              <ArrowLeftRight className="h-3.5 w-3.5" />
              <span>Swap</span>
              <ChevronDown
                className={`h-3.5 w-3.5 transition-transform ${swapOpen ? 'rotate-180' : ''}`}
              />
            </button>
          </div>
        </div>
      </div>

      {/* Inline Compatible Same-Shop Replacement Drawer */}
      {swapOpen && (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50/90 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold text-slate-700">
              Compatible {part.slot_label} options in {part.shop_display}
            </span>
            {compatibleOptions && (
              <span className="font-mono-num text-[11px] text-slate-500">
                {compatibleOptions.length} compatible
              </span>
            )}
          </div>

          {loadingCompatible ? (
            <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-600" />
              <span>Checking R1–R13 compatibility in {part.shop_display}…</span>
            </div>
          ) : compatibleOptions && compatibleOptions.length > 0 ? (
            <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-center">
              <select
                value={part.part_id}
                disabled={swapping}
                onChange={(e) => {
                  const nextId = e.target.value;
                  if (nextId && nextId !== part.part_id) {
                    onSwapPart(part.slot, nextId);
                    setSwapOpen(false);
                  }
                }}
                aria-label={`Swap ${part.slot_label}`}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
              >
                {!compatibleOptions.some((o) => o.part_id === part.part_id) && (
                  <option value={part.part_id}>
                    {part.name} — {formatLkr(part.price_lkr)} (Current)
                  </option>
                )}
                {compatibleOptions.map((opt) => {
                  const delta = opt.price_lkr - part.price_lkr;
                  const deltaStr =
                    opt.part_id === part.part_id
                      ? 'Current'
                      : delta === 0
                        ? 'Same price'
                        : delta > 0
                          ? `+${formatLkr(delta)}`
                          : `-${formatLkr(Math.abs(delta))}`;
                  return (
                    <option key={opt.part_id} value={opt.part_id}>
                      {opt.name} — {formatLkr(opt.price_lkr)} ({deltaStr})
                    </option>
                  );
                })}
              </select>
            </div>
          ) : (
            <div className="mt-2 text-xs text-slate-500">
              No alternative compatible parts found in {part.shop_display} for the current selections.
            </div>
          )}
        </div>
      )}
    </div>
  );
}
