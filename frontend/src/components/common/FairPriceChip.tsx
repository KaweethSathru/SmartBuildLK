import type { PriceLabel } from '../../types/api';
import { formatLkr } from '../../utils/format';

interface FairPriceChipProps {
  label?: PriceLabel | null;
  lowLkr?: number | null;
  highLkr?: number | null;
  gapPct?: number | null;
  compact?: boolean;
}

const CHIP_META: Record<PriceLabel, { text: string; classes: string }> = {
  good_deal: {
    text: 'Good deal',
    classes: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  },
  fair: {
    text: 'Fair price',
    classes: 'border-slate-200 bg-slate-100 text-slate-700',
  },
  overpriced: {
    text: 'Above expected',
    classes: 'border-amber-200 bg-amber-50 text-amber-800',
  },
};

export function FairPriceChip({
  label,
  lowLkr,
  highLkr,
  gapPct,
  compact = false,
}: FairPriceChipProps) {
  if (!label || !(label in CHIP_META)) return null;
  const meta = CHIP_META[label];
  const hasRange = lowLkr != null && highLkr != null;
  const tooltip = hasRange
    ? `Expected price for these specs at these two shops: ${formatLkr(lowLkr)}–${formatLkr(highLkr)}.`
    : 'Expected price estimated from these two shops’ own listings.';
  const gapSuffix =
    !compact && gapPct != null && Math.abs(gapPct) >= 0.5
      ? ` (${gapPct > 0 ? '+' : ''}${gapPct.toFixed(0)}%)`
      : '';

  return (
    <span
      title={tooltip}
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap ${meta.classes}`}
    >
      {meta.text}
      {gapSuffix}
    </span>
  );
}
