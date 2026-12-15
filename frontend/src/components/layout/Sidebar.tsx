import type { ReactNode } from 'react';
import { Cpu, Sparkles, Store, Wrench, X } from 'lucide-react';
import type { BuildMode, HealthResponse } from '../../types/api';

interface SidebarProps {
  mode: BuildMode;
  onModeChange: (mode: BuildMode) => void;
  health: HealthResponse | null;
  sidebarSlot?: ReactNode;
  mobileOpen?: boolean;
  onMobileClose?: () => void;
}

export function Sidebar({
  mode,
  onModeChange,
  health,
  sidebarSlot,
  mobileOpen = false,
  onMobileClose,
}: SidebarProps) {
  const shopA = health?.shop_display_names.shop_a ?? 'Gamestreet';
  const shopB = health?.shop_display_names.shop_b ?? 'MSK Computers';

  const content = (
    <aside className="flex h-full w-72 flex-col bg-slate-900 text-slate-50 border-r border-slate-800">
      {/* Brand header */}
      <div className="flex items-center justify-between px-5 py-5 border-b border-slate-800">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-blue-600 text-white shadow-sm shadow-blue-600/30">
            <Cpu className="h-5 w-5" />
          </div>
          <div>
            <div className="text-base font-bold tracking-tight text-slate-50 leading-tight">
              SmartBuildLK
            </div>
            <div className="text-xs text-slate-400">Sri Lanka PC Builder</div>
          </div>
        </div>
        {onMobileClose && (
          <button
            type="button"
            onClick={onMobileClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 lg:hidden"
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        )}
      </div>

      {/* Mode switcher */}
      <div className="px-4 pt-5 pb-4 border-b border-slate-800">
        <div className="mb-2.5 px-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Build Mode
        </div>
        <nav className="grid grid-cols-1 gap-1.5" aria-label="Build mode">
          <button
            type="button"
            onClick={() => {
              onModeChange('auto');
              onMobileClose?.();
            }}
            className={`flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-left text-sm font-semibold transition-all ${
              mode === 'auto'
                ? 'bg-blue-600 text-white shadow-sm shadow-blue-600/30'
                : 'text-slate-300 hover:bg-slate-800 hover:text-white'
            }`}
          >
            <Sparkles className="h-4 w-4 shrink-0" />
            <div className="min-w-0">
              <div className="leading-tight">Auto Build</div>
              <div
                className={`text-[11px] font-normal ${
                  mode === 'auto' ? 'text-blue-100' : 'text-slate-400'
                }`}
              >
                CP-SAT optimised recommender
              </div>
            </div>
          </button>

          <button
            type="button"
            onClick={() => {
              onModeChange('manual');
              onMobileClose?.();
            }}
            className={`flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-left text-sm font-semibold transition-all ${
              mode === 'manual'
                ? 'bg-blue-600 text-white shadow-sm shadow-blue-600/30'
                : 'text-slate-300 hover:bg-slate-800 hover:text-white'
            }`}
          >
            <Wrench className="h-4 w-4 shrink-0" />
            <div className="min-w-0">
              <div className="leading-tight">Manual Build</div>
              <div
                className={`text-[11px] font-normal ${
                  mode === 'manual' ? 'text-blue-100' : 'text-slate-400'
                }`}
              >
                Custom picker & shop compare
              </div>
            </div>
          </button>
        </nav>
      </div>

      {/* Scrollable phase-specific controls mount */}
      <div className="flex-1 overflow-y-auto px-4 py-4">
        {sidebarSlot ?? (
          <div className="rounded-xl border border-slate-800 bg-slate-800/40 p-3.5">
            <div className="text-xs font-semibold text-slate-200">
              {mode === 'auto' ? 'Auto Build Controls' : 'Manual Build Settings'}
            </div>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              {mode === 'auto'
                ? 'Phase 3 mounts Use Case, Resolution, Storage Mode, Budget, Brand Filters, and Build Style controls here.'
                : 'Phase 4 mounts Smart Compatibility Filter, Optional Use Case, and Reset controls here.'}
            </p>
          </div>
        )}
      </div>

      {/* Retailer snapshot footer */}
      <div className="border-t border-slate-800 p-4">
        <div className="rounded-xl border border-slate-800 bg-slate-800/60 p-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
            <Store className="h-3.5 w-3.5 text-blue-400" />
            <span>Active Retailers</span>
          </div>
          <div className="mt-2 space-y-1.5 text-xs">
            <div className="flex items-center justify-between text-slate-300">
              <span className="truncate">{shopA}</span>
              <span className="font-mono-num text-slate-400">
                {health ? `${health.catalogue_counts.shop_a} SKUs` : '—'}
              </span>
            </div>
            <div className="flex items-center justify-between text-slate-300">
              <span className="truncate">{shopB}</span>
              <span className="font-mono-num text-slate-400">
                {health ? `${health.catalogue_counts.shop_b} SKUs` : '—'}
              </span>
            </div>
          </div>
          {health && (
            <div className="mt-2.5 flex items-center justify-between border-t border-slate-700/70 pt-2 text-[11px] text-slate-400">
              <span>Unified catalog</span>
              <span className="font-mono-num font-medium text-blue-300">
                {health.catalogue_counts.unified_unique} unique
              </span>
            </div>
          )}
        </div>
      </div>
    </aside>
  );

  return (
    <>
      {/* Desktop persistent sidebar */}
      <div className="hidden lg:block lg:h-screen lg:sticky lg:top-0">{content}</div>

      {/* Mobile slide-over sidebar */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs"
            onClick={onMobileClose}
            aria-hidden="true"
          />
          <div className="relative z-10 flex h-full">{content}</div>
        </div>
      )}
    </>
  );
}
