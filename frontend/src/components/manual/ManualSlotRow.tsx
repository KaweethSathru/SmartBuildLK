import { useEffect, useState } from 'react';
import { ArrowLeftRight, Plus, Trash2 } from 'lucide-react';
import { resolveAssetUrl } from '../../api/client';
import type { AvailabilityCode, Slot, UnifiedPartOptionDto } from '../../types/api';
import { formatLkr } from '../../utils/format';
import { FairPriceChip } from '../common/FairPriceChip';

interface ManualSlotRowProps {
  slot: Slot;
  slotLabel: string;
  selected: UnifiedPartOptionDto | null;
  compatibleCount: number;
  smartFilter: boolean;
  isMissingRequired: boolean;
  missingHint?: string;
  onOpenPicker: (slot: Slot) => void;
  onClearSlot: (slot: Slot) => void;
}

function placeholderForSlot(slot: Slot): string {
  return resolveAssetUrl(`/assets/images/placeholders/${slot === 'cooler' ? 'air_cooler' : slot}.svg`);
}

function availabilityBadgeStyle(avail: AvailabilityCode): string {
  if (avail === 'both') return 'border-emerald-200 bg-emerald-50 text-emerald-700';
  if (avail === 'shop_a') return 'border-blue-200 bg-blue-50 text-blue-700';
  return 'border-indigo-200 bg-indigo-50 text-indigo-700';
}

export function ManualSlotRow({
  slot,
  slotLabel,
  selected,
  compatibleCount,
  smartFilter,
  isMissingRequired,
  missingHint,
  onOpenPicker,
  onClearSlot,
}: ManualSlotRowProps) {
  const fallbackImg = placeholderForSlot(slot);
  const [imgSrc, setImgSrc] = useState<string>(
    selected ? resolveAssetUrl(selected.image_url) : fallbackImg,
  );

  useEffect(() => {
    setImgSrc(selected ? resolveAssetUrl(selected.image_url) : fallbackImg);
  }, [selected, fallbackImg]);

  const requirementTag = isMissingRequired
    ? slot === 'ssd' || slot === 'hdd'
      ? 'Required (≥1 drive)'
      : 'Required'
    : slot === 'gpu'
      ? 'Optional (iGPU OK)'
      : slot === 'ssd' || slot === 'hdd'
        ? 'Optional (≥1 drive)'
        : 'Required';

  const cardSurfaceClasses = selected
    ? 'border-slate-200 bg-white hover:border-blue-300'
    : isMissingRequired
      ? 'border-rose-300 bg-rose-50/40 hover:border-rose-400 hover:bg-rose-50/60'
      : 'border-slate-200 bg-white hover:border-blue-300';

  const badgeClasses = isMissingRequired
    ? 'border border-rose-200 bg-rose-100 text-rose-800'
    : 'bg-slate-100 text-slate-600';

  return (
    <div className={`rounded-xl border p-4 shadow-2xs transition ${cardSurfaceClasses}`}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        {/* Left: Thumbnail + Slot Header + Selected Details */}
        <div className="flex items-start gap-3.5 min-w-0 flex-1">
          <div
            className={`flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-xl border p-1.5 ${
              isMissingRequired && !selected
                ? 'border-rose-200 bg-white'
                : 'border-slate-200 bg-slate-50'
            }`}
          >
            <img
              src={imgSrc}
              alt={selected ? selected.name : `${slotLabel} placeholder`}
              onError={() => setImgSrc(fallbackImg)}
              className={`h-full w-full object-contain ${selected ? '' : 'opacity-70'}`}
            />
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center rounded-md bg-slate-900 px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white">
                {slotLabel}
              </span>
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${badgeClasses}`}>
                {requirementTag}
              </span>
              <span className="font-mono-num text-[11px] text-slate-400">
                {compatibleCount} {smartFilter ? 'compatible' : 'listed'}
              </span>
            </div>

            {selected ? (
              <>
                <h3 className="mt-1 break-words text-sm font-bold text-slate-900 leading-snug">
                  {selected.name}
                </h3>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                  {selected.spec_summary && (
                    <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono-num text-[11px] text-slate-600">
                      {selected.spec_summary}
                    </span>
                  )}
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${availabilityBadgeStyle(
                      selected.availability,
                    )}`}
                  >
                    {selected.availability_label}
                  </span>
                </div>
              </>
            ) : (
              <p
                className={`mt-1.5 text-xs ${
                  isMissingRequired && missingHint ? 'font-medium text-rose-700' : 'text-slate-500'
                }`}
              >
                {missingHint ??
                  (slot === 'gpu'
                    ? 'No dedicated GPU selected — leave empty to use CPU integrated graphics, or pick a GPU.'
                    : slot === 'ssd'
                      ? 'No SSD selected — choose an M.2 NVMe / SATA SSD, or use an HDD below.'
                      : slot === 'hdd'
                        ? 'No bulk HDD selected — optional extra storage alongside or instead of an SSD.'
                        : `Select a ${slotLabel.toLowerCase()} to complete this required slot.`)}
              </p>
            )}
          </div>
        </div>

        {/* Right: Price / Range + Select / Change / Clear Actions */}
        <div className="flex flex-row flex-wrap items-center justify-between gap-2.5 border-t border-slate-100 pt-3 sm:flex-col sm:flex-nowrap sm:items-end sm:justify-center sm:border-t-0 sm:pt-0 sm:min-w-[185px]">
          {selected ? (
            <>
              <div className="text-left sm:text-right">
                <div className="flex flex-wrap items-center gap-1.5 sm:justify-end">
                  <span className="font-mono-num text-sm font-bold text-slate-900">
                    {selected.price_min_lkr === selected.price_max_lkr
                      ? formatLkr(selected.price_min_lkr)
                      : `${formatLkr(selected.price_min_lkr)} – ${formatLkr(selected.price_max_lkr)}`}
                  </span>
                  <FairPriceChip
                    label={selected.price_label}
                    lowLkr={selected.fair_price_low_lkr}
                    highLkr={selected.fair_price_high_lkr}
                    gapPct={selected.price_gap_pct}
                    compact
                  />
                </div>
                <div className="mt-0.5 text-[11px] text-slate-400">
                  {selected.availability === 'both' ? 'Range across both shops' : selected.availability_label}
                </div>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => onOpenPicker(slot)}
                  className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700"
                >
                  <ArrowLeftRight className="h-3.5 w-3.5" />
                  <span>Change</span>
                </button>
                <button
                  type="button"
                  onClick={() => onClearSlot(slot)}
                  className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-500 transition hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
                  title={`Remove ${slotLabel}`}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  <span>Clear</span>
                </button>
              </div>
            </>
          ) : (
            <button
              type="button"
              onClick={() => onOpenPicker(slot)}
              className="inline-flex min-h-[36px] w-full items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-bold text-white shadow-2xs transition hover:bg-blue-700 sm:w-auto"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Select {slotLabel}</span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
