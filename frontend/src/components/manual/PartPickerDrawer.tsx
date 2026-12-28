import { useEffect, useMemo, useState } from 'react';
import {
  Check,
  Filter,
  Loader2,
  Pin,
  Search,
  ShieldCheck,
  ShieldOff,
  Trash2,
  X,
} from 'lucide-react';
import { postManualEvaluate, resolveAssetUrl } from '../../api/client';
import type {
  AvailabilityCode,
  EvaluatedSlotDto,
  Slot,
  SortOption,
  UnifiedPartOptionDto,
} from '../../types/api';
import { formatLkr } from '../../utils/format';
import { FairPriceChip } from '../common/FairPriceChip';

interface PartPickerDrawerProps {
  slot: Slot | null;
  slotLabel: string;
  selections: Partial<Record<Slot, string | null>>;
  smartFilter: boolean;
  onClose: () => void;
  onSelectPart: (slot: Slot, option: UnifiedPartOptionDto) => void;
  onClearSlot: (slot: Slot) => void;
}

const FILTER_LABELS: Record<string, string> = {
  brand: 'Brand',
  socket: 'Socket',
  chipset: 'Chipset',
  ddr_generation: 'DDR Type',
  capacity_gb: 'Capacity',
  min_tdp_w: 'Min TDP',
  gpu_vendor: 'Vendor',
  vram_gb: 'VRAM',
  storage_type: 'Drive Type',
  rated_wattage_w: 'Wattage',
  case_class: 'Case Class',
};

function formatFilterValue(key: string, val: string | number): string {
  if (key === 'min_tdp_w') return `≥ ${val} W`;
  if (key === 'rated_wattage_w') return `${val} W`;
  if (key === 'vram_gb') return `${val} GB VRAM`;
  if (key === 'capacity_gb') {
    const n = Number(val);
    if (n >= 1000 && n % 1000 === 0) return `${n / 1000} TB`;
    return `${n} GB`;
  }
  if (key === 'storage_type') {
    if (val === 'm2_nvme') return 'M.2 NVMe';
    if (val === 'sata_ssd') return '2.5" SATA SSD';
  }
  if (key === 'case_class') {
    if (Number(val) === 1) return 'Class 1 — Entry / Compact';
    if (Number(val) === 2) return 'Class 2 — Mainstream Mid-Tower';
    if (Number(val) === 3) return 'Class 3 — Enthusiast / Full-Tower';
  }
  return String(val);
}

function placeholderForSlot(slot: Slot): string {
  return resolveAssetUrl(`/assets/images/placeholders/${slot === 'cooler' ? 'air_cooler' : slot}.svg`);
}

function availabilityBadgeClass(avail: AvailabilityCode): string {
  if (avail === 'both') return 'border-emerald-200 bg-emerald-50 text-emerald-700';
  if (avail === 'shop_a') return 'border-blue-200 bg-blue-50 text-blue-700';
  return 'border-indigo-200 bg-indigo-50 text-indigo-700';
}

function PickerOptionCard({
  opt,
  isSelected,
  isPinned,
  onSelect,
}: {
  opt: UnifiedPartOptionDto;
  isSelected: boolean;
  isPinned: boolean;
  onSelect: () => void;
}) {
  const fallback = placeholderForSlot(opt.slot);
  const [imgSrc, setImgSrc] = useState(() => resolveAssetUrl(opt.image_url));

  useEffect(() => {
    setImgSrc(resolveAssetUrl(opt.image_url));
  }, [opt.image_url]);

  const shopEntries = Object.entries(opt.parts_by_shop);

  return (
    <div
      className={`rounded-xl border p-3.5 transition ${
        isSelected
          ? 'border-blue-500 bg-blue-50/40 ring-1 ring-blue-200'
          : 'border-slate-200 bg-white hover:border-blue-300 hover:shadow-2xs'
      }`}
    >
      <div className="flex items-start gap-3">
        <div className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50 p-1.5">
          <img
            src={imgSrc}
            alt={opt.name}
            onError={() => setImgSrc(fallback)}
            className="h-full w-full object-contain"
          />
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {opt.brand && (
              <span className="text-[11px] font-semibold text-slate-400">{opt.brand}</span>
            )}
            <span
              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${availabilityBadgeClass(
                opt.availability,
              )}`}
            >
              {opt.availability_label}
            </span>
            {isPinned && (
              <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-semibold text-blue-800">
                <Pin className="h-2.5 w-2.5" />
                Current pick
              </span>
            )}
          </div>

          <h4 className="mt-1 text-sm font-bold text-slate-900 leading-snug">{opt.name}</h4>

          {opt.spec_summary && (
            <div className="mt-1 text-xs font-mono-num text-slate-600">{opt.spec_summary}</div>
          )}

          {/* Per-shop exact price strip */}
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
            {shopEntries.map(([shopKey, ref]) =>
              ref ? (
                <span key={shopKey} className="text-slate-600">
                  {ref.shop_display}:{' '}
                  <strong className="font-mono-num text-slate-900">
                    {formatLkr(ref.price_lkr)}
                  </strong>
                </span>
              ) : null,
            )}
          </div>
        </div>

        <div className="flex shrink-0 flex-col items-end justify-between gap-2">
          <div className="text-right font-mono-num text-sm font-bold text-slate-900">
            {formatLkr(opt.price_min_lkr)}
            {opt.price_max_lkr !== opt.price_min_lkr && (
              <div className="text-[10px] font-normal text-slate-400">
                up to {formatLkr(opt.price_max_lkr)}
              </div>
            )}
            <div className="mt-1 flex justify-end">
              <FairPriceChip
                label={opt.price_label}
                lowLkr={opt.fair_price_low_lkr}
                highLkr={opt.fair_price_high_lkr}
                gapPct={opt.price_gap_pct}
                compact
              />
            </div>
          </div>

          <button
            type="button"
            onClick={onSelect}
            className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
              isSelected
                ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                : 'bg-blue-600 text-white hover:bg-blue-700'
            }`}
          >
            {isSelected ? (
              <>
                <Check className="h-3.5 w-3.5" />
                <span>Selected</span>
              </>
            ) : (
              <span>Select</span>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

export function PartPickerDrawer({
  slot,
  slotLabel,
  selections,
  smartFilter,
  onClose,
  onSelectPart,
  onClearSlot,
}: PartPickerDrawerProps) {
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [sortBy, setSortBy] = useState<SortOption>('price_asc');
  const [filters, setFilters] = useState<Record<string, string | number | null>>({});
  const [slotData, setSlotData] = useState<EvaluatedSlotDto | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset search & filters cleanly whenever a different slot opens
  useEffect(() => {
    setSearchInput('');
    setDebouncedSearch('');
    setSortBy('price_asc');
    setFilters({});
    setSlotData(null);
    setError(null);
  }, [slot]);

  // Debounce search text slightly so rapid typing stays snappy
  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedSearch(searchInput), 140);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  // Escape-key close
  useEffect(() => {
    if (!slot) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [slot, onClose]);

  const filterKeySig = JSON.stringify(filters);
  const selSig = JSON.stringify(selections);

  // Fetch filtered & sorted options from POST /api/manual/evaluate
  useEffect(() => {
    if (!slot) return;
    let cancelled = false;
    setLoading(true);
    setError(null);

    postManualEvaluate({
      selections,
      smart_filter: smartFilter,
      slot,
      search_query: debouncedSearch,
      filters,
      sort_by: sortBy,
    })
      .then((res) => {
        if (!cancelled) {
          setSlotData(res.slots[slot] ?? null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Failed to load compatible options.');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slot, selSig, smartFilter, debouncedSearch, filterKeySig, sortBy]);

  const activeFilterCount = useMemo(() => {
    const fCount = Object.values(filters).filter((v) => v !== null && v !== '').length;
    return fCount + (searchInput.trim() ? 1 : 0);
  }, [filters, searchInput]);

  if (!slot) return null;

  const currentKey = selections[slot] ?? null;
  const filterMetaEntries = Object.entries(slotData?.filter_options ?? {}).filter(
    ([, values]) => values.length > 0,
  );
  const isOptionalSlot = slot === 'gpu' || slot === 'ssd' || slot === 'hdd';

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div
        className="fixed inset-0 bg-slate-950/55 backdrop-blur-xs"
        onClick={onClose}
        aria-hidden="true"
      />

      <div className="relative z-10 flex h-full w-full max-w-2xl flex-col bg-slate-50 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 bg-white px-5 py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-slate-900">Select {slotLabel}</h2>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                  smartFilter
                    ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                    : 'bg-amber-50 text-amber-800 border border-amber-200'
                }`}
              >
                {smartFilter ? (
                  <>
                    <ShieldCheck className="h-3 w-3" />
                    Smart Filter ON
                  </>
                ) : (
                  <>
                    <ShieldOff className="h-3 w-3" />
                    Free Mode
                  </>
                )}
              </span>
            </div>
            <p className="mt-1 font-mono-num text-xs text-slate-500">
              {slotData
                ? `Showing ${slotData.shown_count} of ${slotData.compatible_count} ${
                    smartFilter ? 'compatible' : 'listed'
                  } parts`
                : 'Loading unified catalogue…'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close part picker"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Search, Sort & Dynamic Per-Slot Filters */}
        <div className="space-y-2.5 border-b border-slate-200 bg-white px-5 py-3.5">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div className="relative sm:col-span-2">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder={`Search ${slotLabel.toLowerCase()} by name or brand…`}
                className="w-full rounded-lg border border-slate-300 bg-slate-50/70 py-2 pl-9 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-none"
              />
            </div>

            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortOption)}
              aria-label="Sort parts"
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs font-medium text-slate-700 focus:border-blue-500 focus:outline-none"
            >
              <option value="price_asc">Price: Low to High</option>
              <option value="price_desc">Price: High to Low</option>
              <option value="name_asc">Name: A–Z</option>
            </select>
          </div>

          {filterMetaEntries.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-500">
                <Filter className="h-3 w-3" />
                Filters:
              </span>
              {filterMetaEntries.map(([fkey, values]) => (
                <select
                  key={fkey}
                  value={filters[fkey] == null ? '' : String(filters[fkey])}
                  onChange={(e) => {
                    const raw = e.target.value;
                    if (!raw) {
                      setFilters((prev) => ({ ...prev, [fkey]: null }));
                    } else {
                      const sample = values[0];
                      const parsed = typeof sample === 'number' ? Number(raw) : raw;
                      setFilters((prev) => ({ ...prev, [fkey]: parsed }));
                    }
                  }}
                  aria-label={FILTER_LABELS[fkey] ?? fkey}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700 focus:border-blue-500 focus:bg-white focus:outline-none"
                >
                  <option value="">{FILTER_LABELS[fkey] ?? fkey}: Any</option>
                  {values.map((v) => (
                    <option key={String(v)} value={String(v)}>
                      {formatFilterValue(fkey, v)}
                    </option>
                  ))}
                </select>
              ))}

              {activeFilterCount > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput('');
                    setDebouncedSearch('');
                    setFilters({});
                  }}
                  className="ml-auto text-xs font-semibold text-blue-600 hover:text-blue-700"
                >
                  Clear Filters ({activeFilterCount})
                </button>
              )}
            </div>
          )}

          {isOptionalSlot && currentKey && (
            <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
              <span className="text-slate-600">This slot is optional.</span>
              <button
                type="button"
                onClick={() => {
                  onClearSlot(slot);
                  onClose();
                }}
                className="inline-flex items-center gap-1 font-semibold text-rose-600 hover:text-rose-700"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>Use None</span>
              </button>
            </div>
          )}
        </div>

        {/* Body: Options List */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-2.5">
          {slotData?.pinned_current && (
            <div className="flex items-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-900">
              <Pin className="h-3.5 w-3.5 shrink-0 text-blue-600" />
              <span>
                Your current selection is pinned first so active search/filters never silently drop it.
              </span>
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-800">
              {error}
            </div>
          )}

          {loading && !slotData ? (
            <div className="flex items-center justify-center gap-2 py-16 text-xs text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
              <span>Evaluating compatible options…</span>
            </div>
          ) : slotData && slotData.options.length > 0 ? (
            <>
              {slotData.options.map((opt, idx) => (
                <PickerOptionCard
                  key={opt.key}
                  opt={opt}
                  isSelected={opt.key === currentKey}
                  isPinned={Boolean(slotData.pinned_current && idx === 0 && opt.key === currentKey)}
                  onSelect={() => {
                    onSelectPart(slot, opt);
                    onClose();
                  }}
                />
              ))}
              {slotData.options.some((o) => o.price_label != null) && (
                <p className="pt-2 text-center text-[11px] text-slate-500">
                  Expected prices are estimated from these two shops&apos; own listings; they are not market prices.
                </p>
              )}
            </>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500">
              No parts match the current search and filters.
              {smartFilter && (
                <div className="mt-1 text-slate-400">
                  Tip: clear filters, or toggle Smart Compatibility Filter OFF in the sidebar to
                  browse all parts.
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
