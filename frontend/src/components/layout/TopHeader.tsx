import { AlertTriangle, BookOpen, Database, Menu, RefreshCw } from 'lucide-react';
import type { BuildMode, HealthResponse } from '../../types/api';

interface TopHeaderProps {
  mode: BuildMode;
  health: HealthResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onOpenDrawer: (tab: 'coverage' | 'guide') => void;
  onOpenMobileMenu: () => void;
}

export function TopHeader({
  mode,
  health,
  loading,
  error,
  onRetry,
  onOpenDrawer,
  onOpenMobileMenu,
}: TopHeaderProps) {
  const title = mode === 'auto' ? 'Auto Build Recommender' : 'Manual Build — Custom PC Builder';
  const subtitle =
    mode === 'auto'
      ? 'Constraint-optimised single-shop desktop PC recommendations across Sri Lankan retailers'
      : 'Pick freely from the unified two-shop catalogue and compare totals with compatible substitutes';

  const shopA = health?.shop_display_names.shop_a ?? 'Gamestreet';
  const shopB = health?.shop_display_names.shop_b ?? 'MSK Computers';

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-sm">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6 lg:px-8">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={onOpenMobileMenu}
            className="inline-flex items-center justify-center rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </button>
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <h1 className="truncate text-lg font-bold tracking-tight text-slate-900 sm:text-xl">
                {title}
              </h1>
              {health?.data_source === 'sample' && (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  SYNTHETIC DATA
                </span>
              )}
            </div>
            <p className="hidden truncate text-xs text-slate-500 sm:block">{subtitle}</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Live FastAPI Health Badge */}
          {loading ? (
            <span className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-600">
              <span className="h-2 w-2 animate-pulse rounded-full bg-blue-500" />
              Connecting to API…
            </span>
          ) : error || !health ? (
            <div className="inline-flex items-center gap-2 rounded-full border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-700">
              <span className="h-2 w-2 rounded-full bg-rose-600" />
              <span>API Offline</span>
              <button
                type="button"
                onClick={onRetry}
                className="ml-1 inline-flex items-center gap-1 rounded-md bg-rose-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-rose-700"
              >
                <RefreshCw className="h-3 w-3" />
                Retry
              </button>
            </div>
          ) : (
            <span className="inline-flex max-w-full items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-800">
              <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
              <span className="truncate">
                Online <span className="hidden sm:inline">&bull; {shopA} &amp; {shopB}</span>
              </span>
            </span>
          )}

          {/* Drawer triggers */}
          <button
            type="button"
            onClick={() => onOpenDrawer('coverage')}
            className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-2xs transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700"
          >
            <Database className="h-3.5 w-3.5 shrink-0" />
            <span>Data Coverage</span>
          </button>
          <button
            type="button"
            onClick={() => onOpenDrawer('guide')}
            className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-2xs transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700"
          >
            <BookOpen className="h-3.5 w-3.5 shrink-0" />
            <span>Beginner Guide</span>
          </button>
        </div>
      </div>
    </header>
  );
}
