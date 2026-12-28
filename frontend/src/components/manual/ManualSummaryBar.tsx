import { CheckCircle2, Layers, Loader2, Scale, Zap } from 'lucide-react';
import type { PartialBuildSummaryDto } from '../../types/api';
import { formatLkr, formatWatts } from '../../utils/format';

interface ManualSummaryBarProps {
  summary: PartialBuildSummaryDto;
  powerDisclaimer: string;
  isReady: boolean;
  missingMessages: string[];
  comparing: boolean;
  onCompare: () => void;
}

export function ManualSummaryBar({
  summary,
  powerDisclaimer,
  isReady,
  missingMessages,
  comparing,
  onCompare,
}: ManualSummaryBarProps) {
  const samePrice = summary.estimated_total_min_lkr === summary.estimated_total_max_lkr;
  const priceLabel =
    summary.parts_chosen_count === 0
      ? 'LKR 0'
      : samePrice
        ? formatLkr(summary.estimated_total_min_lkr)
        : `${formatLkr(summary.estimated_total_min_lkr)} – ${formatLkr(summary.estimated_total_max_lkr)}`;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white/95 p-4 shadow-sm backdrop-blur-sm lg:sticky lg:top-[65px] lg:z-20">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* 3 Live Telemetry Metrics */}
        <div className="grid flex-1 grid-cols-1 gap-3 sm:grid-cols-3">
          {/* Estimated Total (LKR) */}
          <div className="rounded-xl border border-slate-200/90 bg-slate-50/70 px-3.5 py-2.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Estimated Total (LKR)
            </div>
            <div className="mt-1 font-mono-num text-base font-bold text-slate-900">
              {priceLabel}
            </div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              Across Gamestreet &amp; MSK Computers
            </div>
          </div>

          {/* Draws About (W) + Suggested PSU (W) */}
          <div className="rounded-xl border border-slate-200/90 bg-slate-50/70 px-3.5 py-2.5">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <span>Draws About &amp; PSU</span>
              <Zap className="h-3.5 w-3.5 text-blue-600" />
            </div>
            <div className="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
              <span className="font-mono-num text-base font-bold text-slate-900">
                {summary.parts_chosen_count === 0 ? '0 W' : formatWatts(summary.estimated_power_w)}
              </span>
              <span className="text-xs text-slate-400">&bull;</span>
              <span className="font-mono-num text-xs font-semibold text-blue-700">
                Suggested PSU:{' '}
                {summary.suggested_psu_w > 0 ? formatWatts(summary.suggested_psu_w) : '—'}
              </span>
            </div>
            <div className="mt-0.5 truncate text-[10px] text-slate-500" title={powerDisclaimer}>
              {powerDisclaimer}
            </div>
          </div>

          {/* Parts Chosen & Readiness */}
          <div className="rounded-xl border border-slate-200/90 bg-slate-50/70 px-3.5 py-2.5">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <span>Parts Chosen</span>
              <Layers className="h-3.5 w-3.5 text-blue-600" />
            </div>
            <div className="mt-1 flex items-center gap-2">
              <span className="font-mono-num text-base font-bold text-slate-900">
                {summary.parts_chosen_count} / 9
              </span>
              {isReady ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                  <CheckCircle2 className="h-3 w-3" />
                  Ready
                </span>
              ) : (
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                  Incomplete
                </span>
              )}
            </div>
            <div className="mt-0.5 truncate text-[11px] text-slate-500" title={missingMessages.join(' · ')}>
              {isReady
                ? 'All required slots + storage selected'
                : missingMessages[0] ?? 'Select required parts + at least 1 drive'}
            </div>
          </div>
        </div>

        {/* Primary Compare CTA */}
        <div className="flex shrink-0 flex-col items-stretch sm:items-end">
          <button
            type="button"
            disabled={!isReady || comparing}
            onClick={onCompare}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-5 py-3 text-sm font-bold text-white shadow-sm shadow-blue-600/25 transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-500 disabled:shadow-none"
          >
            {comparing ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Comparing Shops…</span>
              </>
            ) : (
              <>
                <Scale className="h-4 w-4" />
                <span>Build &amp; Compare Shops</span>
              </>
            )}
          </button>
          {!isReady && missingMessages.length > 0 && (
            <span className="mt-1 text-left text-[10px] text-slate-500 sm:max-w-[230px] sm:text-right">
              {missingMessages[0]}
            </span>
          )}
        </div>
      </div>
    </section>
  );
}
