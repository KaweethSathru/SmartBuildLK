import { Info } from 'lucide-react';
import type { HealthResponse, MetaOptionsResponse } from '../../types/api';

interface AcademicFooterProps {
  health: HealthResponse | null;
  meta: MetaOptionsResponse | null;
  onOpenAdmin?: () => void;
}

export function AcademicFooter({ health, meta, onOpenAdmin }: AcademicFooterProps) {
  const shopA = meta?.shop_display_names.shop_a ?? health?.shop_display_names.shop_a ?? 'Gamestreet';
  const shopB = meta?.shop_display_names.shop_b ?? health?.shop_display_names.shop_b ?? 'MSK Computers';
  const dates = meta?.price_dates ?? health?.price_dates ?? {};
  const uniqueDates = Array.from(new Set(Object.values(dates).filter(Boolean)));
  const dateLabel = uniqueDates.length > 0 ? uniqueDates.join(' / ') : '2026-11-14';
  const attributions = meta?.attributions ?? [];

  return (
    <footer className="mt-auto border-t border-slate-200 bg-white">
      <div className="mx-auto max-w-7xl px-4 py-5 sm:px-6 lg:px-8">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-slate-800">
          <div className="flex items-center gap-2">
            <Info className="h-4 w-4 text-blue-600 shrink-0" />
            <span>
              Prices as of <span className="font-mono-num">{dateLabel}</span>, from {shopA} &amp;{' '}
              {shopB}. Availability is not checked.
            </span>
          </div>
          <div className="flex items-center gap-3 text-[11px] font-normal text-slate-400">
            <span>SmartBuildLK Academic Decision-Support Prototype</span>
            {onOpenAdmin && (
              <a
                href="/admin"
                onClick={(e) => {
                  e.preventDefault();
                  onOpenAdmin();
                }}
                className="text-slate-400 underline-offset-2 transition hover:text-slate-700 hover:underline"
              >
                Admin
              </a>
            )}
          </div>
        </div>

        {attributions.length > 0 && (
          <ul className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-[11px] leading-relaxed text-slate-500">
            {attributions.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        )}
      </div>
    </footer>
  );
}
