/**
 * Pure presentation formatting & semantic badge-class helpers (zero business rules).
 */

import type { BalanceLabel, PartDto, PsuBand, RuleStatus } from '../types/api';

const LKR_FORMATTER = new Intl.NumberFormat('en-LK', {
  maximumFractionDigits: 0,
});

export function formatLkr(amount: number | null | undefined): string {
  if (amount == null || Number.isNaN(amount)) return '—';
  return `LKR ${LKR_FORMATTER.format(Math.round(amount))}`;
}

export function formatLkrShort(amount: number): string {
  if (amount >= 1_000_000) {
    const m = amount / 1_000_000;
    return `${Number.isInteger(m) ? m.toFixed(0) : m.toFixed(2).replace(/0$/, '')}M`;
  }
  if (amount >= 1_000) {
    return `${Math.round(amount / 1_000)}k`;
  }
  return String(Math.round(amount));
}

export function formatPct(val: number | null | undefined, digits = 1): string {
  if (val == null || Number.isNaN(val)) return '—';
  return `${val.toFixed(digits)}%`;
}

export function formatWatts(w: number | null | undefined): string {
  if (w == null || Number.isNaN(w)) return '—';
  return `${Math.round(w)} W`;
}

export function ruleStatusClasses(status: RuleStatus): {
  badge: string;
  card: string;
  label: string;
} {
  switch (status) {
    case 'pass':
      return {
        badge: 'bg-emerald-100 text-emerald-800 border-emerald-200',
        card: 'border-emerald-200/80 bg-emerald-50/40',
        label: 'PASS',
      };
    case 'warning':
      return {
        badge: 'bg-amber-100 text-amber-800 border-amber-200',
        card: 'border-amber-200/90 bg-amber-50/50',
        label: 'WARNING',
      };
    case 'fail':
      return {
        badge: 'bg-rose-100 text-rose-800 border-rose-200',
        card: 'border-rose-200/90 bg-rose-50/60',
        label: 'FAIL',
      };
    default:
      return {
        badge: 'bg-slate-100 text-slate-700 border-slate-200',
        card: 'border-slate-200 bg-slate-50/60',
        label: 'UNVERIFIED',
      };
  }
}

export function psuBandClasses(band: PsuBand): {
  bar: string;
  pill: string;
  label: string;
} {
  switch (band) {
    case 'green':
      return {
        bar: 'bg-emerald-500',
        pill: 'bg-emerald-50 text-emerald-700 border-emerald-200',
        label: 'Healthy Headroom',
      };
    case 'amber':
      return {
        bar: 'bg-amber-500',
        pill: 'bg-amber-50 text-amber-700 border-amber-200',
        label: 'Moderate Load',
      };
    case 'red':
      return {
        bar: 'bg-rose-500',
        pill: 'bg-rose-50 text-rose-700 border-rose-200',
        label: 'High Load',
      };
    default:
      return {
        bar: 'bg-rose-700',
        pill: 'bg-rose-100 text-rose-800 border-rose-300',
        label: 'Overloaded (>100%)',
      };
  }
}

export function balanceLabelMeta(label: BalanceLabel): {
  title: string;
  pill: string;
} {
  switch (label) {
    case 'balanced':
      return {
        title: 'Well Balanced',
        pill: 'bg-emerald-50 text-emerald-700 border-emerald-200',
      };
    case 'gpu_limits':
      return {
        title: 'Graphics Card Limits Build',
        pill: 'bg-amber-50 text-amber-800 border-amber-200',
      };
    case 'cpu_limits':
      return {
        title: 'Processor Limits Build',
        pill: 'bg-amber-50 text-amber-800 border-amber-200',
      };
  }
}

export function formatPartSpecBadges(part: PartDto): string[] {
  const s = part.specs;
  const out: string[] = [];

  switch (part.slot) {
    case 'cpu':
      if (s.socket) out.push(String(s.socket));
      if (s.cores && s.threads) out.push(`${s.cores}C / ${s.threads}T`);
      if (s.boost_clock_ghz) out.push(`${s.boost_clock_ghz} GHz`);
      if (s.processor_power_w) out.push(`${s.processor_power_w} W`);
      if (s.integrated_graphics === true) out.push('iGPU');
      break;
    case 'cooler':
      if (s.supported_power_w) out.push(`Up to ${s.supported_power_w} W`);
      if (s.cooler_height_mm) out.push(`${s.cooler_height_mm} mm`);
      break;
    case 'motherboard':
      if (s.socket) out.push(String(s.socket));
      if (s.chipset) out.push(String(s.chipset));
      if (s.memory_type) out.push(String(s.memory_type));
      if (s.form_factor) out.push(String(s.form_factor));
      if (s.board_class) out.push(`Class ${s.board_class}`);
      break;
    case 'ram':
      if (s.capacity_gb) out.push(`${s.capacity_gb} GB`);
      if (s.ddr_generation) out.push(String(s.ddr_generation));
      if (s.speed_mhz) out.push(`${s.speed_mhz} MHz`);
      break;
    case 'ssd':
      if (s.capacity_gb) out.push(`${s.capacity_gb} GB`);
      if (s.storage_type === 'm2_nvme') out.push('M.2 NVMe');
      else if (s.storage_type === 'sata_ssd') out.push('2.5" SATA SSD');
      break;
    case 'hdd':
      if (s.capacity_gb) out.push(`${s.capacity_gb} GB`);
      out.push('3.5" HDD');
      break;
    case 'gpu':
      if (s.gpu_vendor) out.push(String(s.gpu_vendor));
      if (s.vram_gb) out.push(`${s.vram_gb} GB VRAM`);
      if (s.board_power_w) out.push(`${s.board_power_w} W`);
      if (s.length_mm) out.push(`${s.length_mm} mm`);
      break;
    case 'psu':
      if (s.rated_wattage_w) out.push(`${s.rated_wattage_w} W`);
      if (s.efficiency_rating) out.push(String(s.efficiency_rating));
      break;
    case 'case':
      if (s.case_class) out.push(`Class ${s.case_class}`);
      if (s.max_gpu_length_mm) out.push(`GPU ≤ ${s.max_gpu_length_mm} mm`);
      if (s.max_cooler_height_mm) out.push(`Cooler ≤ ${s.max_cooler_height_mm} mm`);
      if (s.drive_bays_3_5 != null) out.push(`${s.drive_bays_3_5}× 3.5"`);
      break;
  }
  return out;
}
