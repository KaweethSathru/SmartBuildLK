import { RotateCcw, ShieldCheck, ShieldOff } from 'lucide-react';

interface ManualBuildSidebarProps {
  smartFilter: boolean;
  onSmartFilterChange: (enabled: boolean) => void;
  selectedCount: number;
  onReset: () => void;
}

export function ManualBuildSidebar({
  smartFilter,
  onSmartFilterChange,
  selectedCount,
  onReset,
}: ManualBuildSidebarProps) {
  return (
    <div className="space-y-4 text-slate-100">
      {/* Smart Compatibility Filter toggle */}
      <div className="rounded-xl border border-slate-800 bg-slate-800/50 p-3.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {smartFilter ? (
              <ShieldCheck className="h-4 w-4 text-emerald-400 shrink-0" />
            ) : (
              <ShieldOff className="h-4 w-4 text-amber-400 shrink-0" />
            )}
            <span className="text-xs font-bold text-slate-100">Smart Compatibility Filter</span>
          </div>
          <button
            type="button"
            role="switch"
            aria-label="Toggle Smart Compatibility Filter"
            aria-checked={smartFilter}
            onClick={() => onSmartFilterChange(!smartFilter)}
            className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full transition-colors ${
              smartFilter ? 'bg-blue-600' : 'bg-slate-700'
            }`}
          >
            <span
              className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white transition-transform ${
                smartFilter ? 'translate-x-4.5' : 'translate-x-1'
              }`}
            />
          </button>
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-slate-400">
          {smartFilter ? (
            <>
              <strong className="text-emerald-300">ON:</strong> Part pickers hide options that break
              R1–R13 rules with your already-selected components.
            </>
          ) : (
            <>
              <strong className="text-amber-300">OFF (Free Mode):</strong> Every verified unified
              part is selectable; live R1–R13 checks flag any conflict immediately.
            </>
          )}
        </p>
      </div>

      {/* Storage Freedom Note */}
      <div className="rounded-xl border border-slate-800 bg-slate-800/35 p-3 text-[11px] leading-relaxed text-slate-400">
        <div className="font-semibold text-slate-200">Storage Freedom</div>
        <p className="mt-1">
          No Storage Mode lock — pick <strong className="text-slate-200">SSD only</strong>,{' '}
          <strong className="text-slate-200">HDD only</strong>, or{' '}
          <strong className="text-slate-200">SSD + HDD</strong>. At least one drive is required.
        </p>
      </div>

      {/* Reset Manual Build */}
      <button
        type="button"
        disabled={selectedCount === 0}
        onClick={onReset}
        className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-xs font-semibold text-slate-200 transition hover:border-rose-500/60 hover:bg-rose-950/40 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-45"
      >
        <RotateCcw className="h-3.5 w-3.5" />
        <span>Reset Manual Build</span>
      </button>
    </div>
  );
}
