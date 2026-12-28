import { Check, HardDrive, Info, Loader2, Sparkles } from 'lucide-react';
import type {
  AutoRequestPayload,
  BudgetListResponse,
  BuildStyle,
  MetaOptionsResponse,
  ResolutionOption,
  StorageMode,
} from '../../types/api';
import { formatLkr, formatLkrShort } from '../../utils/format';

interface AutoBuildSidebarProps {
  meta: MetaOptionsResponse | null;
  form: AutoRequestPayload;
  onFormChange: (next: AutoRequestPayload) => void;
  budgetData: BudgetListResponse | null;
  budgetLoading: boolean;
  solving: boolean;
  onRunAutoBuild: () => void;
}

function formatStorageGb(gb: number): string {
  if (gb >= 1000 && gb % 1000 === 0) return `${gb / 1000} TB`;
  if (gb === 1024) return '1 TB (1024 GB)';
  if (gb === 2048) return '2 TB (2048 GB)';
  return `${gb} GB`;
}

function capitalizeBrand(brand: string): string {
  if (brand === 'amd') return 'AMD';
  if (brand === 'intel') return 'Intel';
  if (brand === 'nvidia') return 'Nvidia';
  return brand.charAt(0).toUpperCase() + brand.slice(1);
}

export function AutoBuildSidebar({
  meta,
  form,
  onFormChange,
  budgetData,
  budgetLoading,
  solving,
  onRunAutoBuild,
}: AutoBuildSidebarProps) {
  const uses = meta?.uses ?? [];
  const hasGaming = form.uses.includes('gaming');
  const hasVideoEditing = form.uses.includes('video_editing');
  const storageMode: StorageMode = form.storage_mode ?? 'ssd_only';
  const style: BuildStyle = form.style ?? 'best_performance';

  const budgets = budgetData?.budget_list ?? [];
  const budgetIdx = Math.max(
    0,
    budgets.indexOf(form.budget_lkr) !== -1
      ? budgets.indexOf(form.budget_lkr)
      : budgets.findIndex((b) => b >= form.budget_lkr),
  );
  const safeBudgetIdx = budgets.length > 0 ? Math.min(Math.max(0, budgetIdx), budgets.length - 1) : 0;

  const toggleUse = (useKey: string) => {
    const exists = form.uses.includes(useKey);
    if (exists && form.uses.length === 1) return; // At least one use required (Section 3.1)
    const nextUses = exists ? form.uses.filter((u) => u !== useKey) : [...form.uses, useKey];
    const nextRes: ResolutionOption | null = nextUses.includes('gaming')
      ? (form.resolution ?? '1080p')
      : null;
    onFormChange({
      ...form,
      uses: nextUses,
      resolution: nextRes,
    });
  };

  const cpuBrands = meta?.catalogue_options.cpu_brands ?? ['amd', 'intel'];
  const gpuBrands = meta?.catalogue_options.gpu_brands ?? ['nvidia'];
  const ssdSizes = meta?.catalogue_options.ssd_sizes ?? [];
  const hddSizes = meta?.catalogue_options.hdd_sizes ?? [];

  return (
    <div className="space-y-4 text-slate-100">
      {/* 1. Uses (multi-select toggles) */}
      <div>
        <div className="mb-2 flex items-center justify-between">
          <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            1. Use Cases
          </label>
          <span className="text-[10px] text-slate-500">Pick 1 or more</span>
        </div>
        <div className="space-y-1.5">
          {uses.map((u) => {
            const active = form.uses.includes(u.key);
            return (
              <button
                key={u.key}
                type="button"
                aria-pressed={active}
                onClick={() => toggleUse(u.key)}
                className={`flex w-full items-center justify-between rounded-lg border px-2.5 py-2 text-left text-xs font-medium transition ${
                  active
                    ? 'border-blue-500/80 bg-blue-600/20 text-white'
                    : 'border-slate-800 bg-slate-800/40 text-slate-300 hover:border-slate-700 hover:bg-slate-800'
                }`}
              >
                <span className="truncate pr-2">{u.label}</span>
                <span
                  className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                    active
                      ? 'border-blue-400 bg-blue-600 text-white'
                      : 'border-slate-600 bg-slate-900'
                  }`}
                >
                  {active && <Check className="h-3 w-3" />}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* 2. Gaming Resolution (only if Gaming selected) */}
      {hasGaming && (
        <div>
          <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            2. Gaming Resolution
          </label>
          <div className="grid grid-cols-3 gap-1.5">
            {(meta?.resolutions ?? (['1080p', '1440p', '4K'] as ResolutionOption[])).map((res) => {
              const active = (form.resolution ?? '1080p') === res;
              return (
                <button
                  key={res}
                  type="button"
                  aria-pressed={active}
                  onClick={() => onFormChange({ ...form, resolution: res })}
                  className={`rounded-lg border py-1.5 font-mono-num text-xs font-semibold transition ${
                    active
                      ? 'border-blue-500 bg-blue-600 text-white'
                      : 'border-slate-700 bg-slate-800/60 text-slate-300 hover:bg-slate-800'
                  }`}
                >
                  {res}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* 3. Storage Mode */}
      <div>
        <label className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <HardDrive className="h-3.5 w-3.5 text-blue-400" />
          Storage Mode
        </label>
        <div className="grid grid-cols-2 gap-1.5">
          {([
            { key: 'ssd_only', label: 'SSD only' },
            { key: 'ssd_hdd', label: 'SSD + HDD' },
          ] as const).map((opt) => {
            const active = storageMode === opt.key;
            return (
              <button
                key={opt.key}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onFormChange({
                    ...form,
                    storage_mode: opt.key,
                    hdd_size_gb: opt.key === 'ssd_hdd' ? form.hdd_size_gb ?? null : null,
                  })
                }
                className={`rounded-lg border px-2.5 py-2 text-xs font-semibold transition ${
                  active
                    ? 'border-blue-500 bg-blue-600 text-white'
                    : 'border-slate-700 bg-slate-800/60 text-slate-300 hover:bg-slate-800'
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        {/* Non-intrusive Video Editing hint (Section 3.1 — never auto-switches) */}
        {hasVideoEditing && storageMode === 'ssd_only' && (
          <div className="mt-2 flex items-start gap-2 rounded-lg border border-blue-500/30 bg-blue-950/50 p-2 text-[11px] leading-snug text-blue-200">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-400" />
            <span>
              Video editing often needs a lot of storage; <strong className="text-white">SSD + HDD</strong> adds cheap extra space.
            </span>
          </div>
        )}
      </div>

      {/* 4. Budget (LKR) — selection/slider only, never free-text */}
      <div className="rounded-xl border border-slate-800 bg-slate-800/50 p-3">
        <div className="flex items-center justify-between gap-2">
          <label
            htmlFor="auto-budget-select"
            className="text-[11px] font-semibold uppercase tracking-wider text-slate-400"
          >
            Budget (LKR)
          </label>
          <span className="font-mono-num text-xs font-bold text-blue-300">
            {budgetLoading ? 'Updating…' : formatLkr(form.budget_lkr)}
          </span>
        </div>

        {budgets.length > 0 ? (
          <>
            <input
              type="range"
              min={0}
              max={budgets.length - 1}
              step={1}
              value={safeBudgetIdx}
              onChange={(e) => {
                const idx = Number(e.target.value);
                if (budgets[idx] != null) {
                  onFormChange({ ...form, budget_lkr: budgets[idx] });
                }
              }}
              aria-label="Budget slider"
              className="mt-2.5 h-1.5 w-full cursor-pointer accent-blue-500"
            />
            <div className="mt-1 flex justify-between font-mono-num text-[10px] text-slate-400">
              <span>{formatLkrShort(budgets[0])}</span>
              <span>{formatLkrShort(budgets[budgets.length - 1])}</span>
            </div>
            <select
              id="auto-budget-select"
              value={budgets[safeBudgetIdx]}
              onChange={(e) => onFormChange({ ...form, budget_lkr: Number(e.target.value) })}
              className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono-num text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
            >
              {budgets.map((b) => (
                <option key={b} value={b}>
                  {formatLkr(b)}
                </option>
              ))}
            </select>
          </>
        ) : (
          <div className="mt-2 text-xs text-amber-300">
            {budgetLoading ? 'Calculating feasible budgets…' : 'No feasible budget for current filters.'}
          </div>
        )}

        {/* Both storage-mode minimums so HDD premium is transparent (Section 11.7) */}
        {budgetData && (
          <div className="mt-2.5 grid grid-cols-2 gap-1.5 border-t border-slate-700/70 pt-2 text-[10px]">
            <div className="rounded bg-slate-900/70 px-2 py-1">
              <div className="text-slate-400">Min SSD only</div>
              <div className="font-mono-num font-semibold text-slate-200">
                {budgetData.storage_mode_minimums.ssd_only
                  ? formatLkr(budgetData.storage_mode_minimums.ssd_only)
                  : 'N/A'}
              </div>
            </div>
            <div className="rounded bg-slate-900/70 px-2 py-1">
              <div className="text-slate-400">Min SSD + HDD</div>
              <div className="font-mono-num font-semibold text-slate-200">
                {budgetData.storage_mode_minimums.ssd_hdd
                  ? formatLkr(budgetData.storage_mode_minimums.ssd_hdd)
                  : 'N/A'}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 5. Brand & Storage Preferences (strictly from eligible catalogue options) */}
      <div className="grid grid-cols-2 gap-2">
        <div>
          <label
            htmlFor="auto-cpu-brand"
            className="mb-1 block text-[11px] font-semibold text-slate-400"
          >
            CPU Brand
          </label>
          <select
            id="auto-cpu-brand"
            value={form.cpu_brand ?? 'any'}
            onChange={(e) =>
              onFormChange({
                ...form,
                cpu_brand: e.target.value as 'any' | 'intel' | 'amd',
              })
            }
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
          >
            <option value="any">Any</option>
            {cpuBrands.map((b) => (
              <option key={b} value={b}>
                {capitalizeBrand(b)}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label
            htmlFor="auto-gpu-brand"
            className="mb-1 block text-[11px] font-semibold text-slate-400"
          >
            GPU Brand
          </label>
          <select
            id="auto-gpu-brand"
            value={form.gpu_brand ?? 'any'}
            onChange={(e) =>
              onFormChange({
                ...form,
                gpu_brand: e.target.value as 'any' | 'nvidia' | 'amd',
              })
            }
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
          >
            <option value="any">Any</option>
            {gpuBrands.map((b) => (
              <option key={b} value={b}>
                {capitalizeBrand(b)}
              </option>
            ))}
          </select>
        </div>

        <div className={storageMode === 'ssd_hdd' ? '' : 'col-span-2'}>
          <label
            htmlFor="auto-ssd-size"
            className="mb-1 block text-[11px] font-semibold text-slate-400"
          >
            Primary SSD Size
          </label>
          <select
            id="auto-ssd-size"
            value={form.ssd_size_gb ?? ''}
            onChange={(e) =>
              onFormChange({
                ...form,
                ssd_size_gb: e.target.value ? Number(e.target.value) : null,
              })
            }
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
          >
            <option value="">Auto (Budget-scaled)</option>
            {ssdSizes.map((sz) => (
              <option key={sz} value={sz}>
                {formatStorageGb(sz)}
              </option>
            ))}
          </select>
        </div>

        {storageMode === 'ssd_hdd' && (
          <div>
            <label
              htmlFor="auto-hdd-size"
              className="mb-1 block text-[11px] font-semibold text-slate-400"
            >
              HDD Size
            </label>
            <select
              id="auto-hdd-size"
              value={form.hdd_size_gb ?? ''}
              onChange={(e) =>
                onFormChange({
                  ...form,
                  hdd_size_gb: e.target.value ? Number(e.target.value) : null,
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
            >
              <option value="">Auto</option>
              {hddSizes.map((sz) => (
                <option key={sz} value={sz}>
                  {formatStorageGb(sz)}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* 6. Build Style (2 styles: Best Performance | Best Value) */}
      <div>
        <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Build Style
        </label>
        <div className="grid grid-cols-2 gap-1.5">
          {([
            { key: 'best_performance', label: 'Best Performance' },
            { key: 'best_value', label: 'Best Value' },
          ] as const).map((opt) => {
            const active = style === opt.key;
            return (
              <button
                key={opt.key}
                type="button"
                aria-pressed={active}
                onClick={() => onFormChange({ ...form, style: opt.key })}
                className={`rounded-lg border px-2 py-2 text-xs font-semibold transition ${
                  active
                    ? 'border-blue-500 bg-blue-600 text-white'
                    : 'border-slate-700 bg-slate-800/60 text-slate-300 hover:bg-slate-800'
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* 7. Primary Auto Build CTA */}
      <button
        type="button"
        disabled={solving || budgetLoading || budgets.length === 0}
        onClick={onRunAutoBuild}
        className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm shadow-blue-600/30 transition hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {solving ? (
          <>
            <Loader2 className="h-4 w-4 animate-spin" />
            <span>Optimising Both Shops…</span>
          </>
        ) : (
          <>
            <Sparkles className="h-4 w-4" />
            <span>Auto Build</span>
          </>
        )}
      </button>
    </div>
  );
}
