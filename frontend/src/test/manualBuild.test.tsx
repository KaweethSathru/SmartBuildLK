import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ManualBuildSidebar } from '../components/manual/ManualBuildSidebar';
import { ManualComparisonView } from '../components/manual/ManualComparisonView';
import { ManualSlotRow } from '../components/manual/ManualSlotRow';
import { ManualSummaryBar } from '../components/manual/ManualSummaryBar';
import type {
  ManualComparisonResponse,
  ManualShopComparisonDto,
  PartDto,
  UnifiedPartOptionDto,
} from '../types/api';

function makeUnifiedCpu(): UnifiedPartOptionDto {
  return {
    key: 'cpu:amd ryzen 7 7800x3d',
    slot: 'cpu',
    slot_label: 'Processor (CPU)',
    name: 'AMD RYZEN 7 7800X3D',
    brand: 'AMD',
    availability: 'shop_a',
    availability_label: 'Gamestreet only',
    price_min_lkr: 145000,
    price_max_lkr: 145000,
    spec_summary: 'AM5 · 8c/16t · 120W',
    display_label: 'AMD RYZEN 7 7800X3D — LKR 145,000 [Gamestreet only]',
    specs: { socket: 'AM5', integrated_graphics: true },
    parts_by_shop: {
      shop_a: {
        part_id: 'shop_a:cpu:0018',
        shop_display: 'Gamestreet',
        price_lkr: 145000,
      },
    },
    image_url: '/assets/images/placeholders/cpu.svg',
    is_custom_image: false,
    fair_price_lkr: 148000,
    fair_price_low_lkr: 120000,
    fair_price_high_lkr: 180000,
    price_gap_pct: -2.0,
    price_label: 'fair',
  };
}

function makePartDto(shop: 'shop_a' | 'shop_b', id: string, name: string, price: number): PartDto {
  return {
    part_id: id,
    slot: 'cpu',
    slot_label: 'Processor (CPU)',
    shop,
    shop_display: shop === 'shop_a' ? 'Gamestreet' : 'MSK Computers',
    name,
    brand: 'AMD',
    price_lkr: price,
    price_date: '2026-12-16',
    budget_share_pct: null,
    specs: { socket: 'AM5' },
    metrics: {},
    image_url: '/assets/images/placeholders/cpu.svg',
    is_custom_image: false,
  };
}

describe('Manual Build UI components', () => {
  it('renders live telemetry in ManualSummaryBar and enables Compare only when ready', async () => {
    const user = userEvent.setup();
    const onCompare = vi.fn();

    const { rerender } = render(
      <ManualSummaryBar
        summary={{
          parts_chosen_count: 2,
          estimated_total_min_lkr: 195000,
          estimated_total_max_lkr: 205000,
          estimated_power_w: 170,
          suggested_psu_w: 450,
        }}
        powerDisclaimer="Estimate only."
        isReady={false}
        missingMessages={['Select a RAM kit']}
        comparing={false}
        onCompare={onCompare}
      />,
    );

    expect(screen.getByText('LKR 195,000 – LKR 205,000')).toBeInTheDocument();
    expect(screen.getByText('170 W')).toBeInTheDocument();
    expect(screen.getByText(/Suggested PSU:/)).toHaveTextContent('450 W');
    expect(screen.getByText('2 / 9')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Build & Compare Shops/i })).toBeDisabled();

    rerender(
      <ManualSummaryBar
        summary={{
          parts_chosen_count: 8,
          estimated_total_min_lkr: 420000,
          estimated_total_max_lkr: 430000,
          estimated_power_w: 320,
          suggested_psu_w: 550,
        }}
        powerDisclaimer="Estimate only."
        isReady={true}
        missingMessages={[]}
        comparing={false}
        onCompare={onCompare}
      />,
    );

    const compareBtn = screen.getByRole('button', { name: /Build & Compare Shops/i });
    expect(compareBtn).toBeEnabled();
    await user.click(compareBtn);
    expect(onCompare).toHaveBeenCalledTimes(1);
  });

  it('toggles Smart Compatibility Filter ON/OFF in ManualBuildSidebar', async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    const onReset = vi.fn();

    const { rerender } = render(
      <ManualBuildSidebar
        smartFilter={true}
        onSmartFilterChange={onToggle}
        selectedCount={3}
        onReset={onReset}
      />,
    );

    const sw = screen.getByRole('switch', { name: /Toggle Smart Compatibility Filter/i });
    expect(sw).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByText(/Part pickers hide options that break/i)).toBeInTheDocument();

    await user.click(sw);
    expect(onToggle).toHaveBeenCalledWith(false);

    rerender(
      <ManualBuildSidebar
        smartFilter={false}
        onSmartFilterChange={onToggle}
        selectedCount={3}
        onReset={onReset}
      />,
    );
    expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'false');
    expect(screen.getByText(/OFF \(Free Mode\):/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Reset Manual Build/i }));
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it('highlights missing required slots only when isMissingRequired is true and displays selected part details', () => {
    const { container, rerender } = render(
      <ManualSlotRow
        slot="ram"
        slotLabel="Memory (RAM)"
        selected={null}
        compatibleCount={24}
        smartFilter={true}
        isMissingRequired={false}
        onOpenPicker={vi.fn()}
        onClearSlot={vi.fn()}
      />,
    );
    // Pristine initial state -> calm neutral border, no rose tint
    expect(container.firstChild).toHaveClass('border-slate-200');
    expect(container.firstChild).not.toHaveClass('border-rose-300');

    // Missing required after user picks another component -> rose border highlight
    rerender(
      <ManualSlotRow
        slot="ram"
        slotLabel="Memory (RAM)"
        selected={null}
        compatibleCount={24}
        smartFilter={true}
        isMissingRequired={true}
        missingHint="Required for DDR5 board"
        onOpenPicker={vi.fn()}
        onClearSlot={vi.fn()}
      />,
    );
    expect(container.firstChild).toHaveClass('border-rose-300');
    expect(screen.getByText('Required for DDR5 board')).toBeInTheDocument();

    // Selected unified option -> renders name, badge, price
    rerender(
      <ManualSlotRow
        slot="cpu"
        slotLabel="Processor (CPU)"
        selected={makeUnifiedCpu()}
        compatibleCount={43}
        smartFilter={true}
        isMissingRequired={false}
        onOpenPicker={vi.fn()}
        onClearSlot={vi.fn()}
      />,
    );
    expect(screen.getByText('AMD RYZEN 7 7800X3D')).toBeInTheDocument();
    expect(screen.getAllByText('Gamestreet only').length).toBeGreaterThanOrEqual(1);
  });

  it('renders two-shop ManualComparisonView with exact match, substitute dropdown, and savings banner', async () => {
    const user = userEvent.setup();
    const onOverride = vi.fn();

    const exactCpuA = makePartDto('shop_a', 'shop_a:cpu:0018', 'AMD RYZEN 7 7800X3D', 145000);
    const subCpuB1 = makePartDto('shop_b', 'shop_b:cpu:0017', 'AMD Ryzen 7 9700X', 84000);
    const subCpuB2 = makePartDto('shop_b', 'shop_b:cpu:0019', 'AMD RYZEN 7 9800X3D', 175000);

    const shopA: ManualShopComparisonDto = {
      shop: 'shop_a',
      shop_display: 'Gamestreet',
      price_date: '2026-12-16',
      total_price_lkr: 345000,
      is_complete: true,
      exact_count: 8,
      substituted_count: 0,
      missing_count: 0,
      slot_resolutions: [
        {
          slot: 'cpu',
          slot_label: 'Processor (CPU)',
          requested_key: 'cpu:amd ryzen 7 7800x3d',
          requested_name: 'AMD RYZEN 7 7800X3D',
          status: 'exact',
          selected_part: exactCpuA,
          auto_substitute: null,
          alternatives: [],
          reason: '',
        },
      ],
      rules: [{ rule_id: 'R1', status: 'pass', reason: 'CPU and motherboard sockets match.' }],
      peak_w: 245,
      recommended_psu_w: 450,
      psu_load: { load_pct: 44.5, band: 'green' },
      suitability: null,
      suitability_pct: null,
      balance: null,
      notes: [],
      mandatory_footer: 'Prices as of 2026-12-16, from Gamestreet. Availability is not checked.',
    };

    const shopB: ManualShopComparisonDto = {
      shop: 'shop_b',
      shop_display: 'MSK Computers',
      price_date: '2026-12-16',
      total_price_lkr: 284000,
      is_complete: true,
      exact_count: 7,
      substituted_count: 1,
      missing_count: 0,
      slot_resolutions: [
        {
          slot: 'cpu',
          slot_label: 'Processor (CPU)',
          requested_key: 'cpu:amd ryzen 7 7800x3d',
          requested_name: 'AMD RYZEN 7 7800X3D',
          status: 'substituted',
          selected_part: subCpuB1,
          auto_substitute: subCpuB1,
          alternatives: [subCpuB1, subCpuB2],
          reason: 'Closest AM5 substitute in stock.',
        },
      ],
      rules: [{ rule_id: 'R1', status: 'pass', reason: 'CPU and motherboard sockets match.' }],
      peak_w: 195,
      recommended_psu_w: 450,
      psu_load: { load_pct: 35.5, band: 'green' },
      suitability: null,
      suitability_pct: null,
      balance: null,
      notes: [],
      mandatory_footer: 'Prices as of 2026-12-16, from MSK Computers. Availability is not checked.',
    };

    const comparison: ManualComparisonResponse = {
      selections: { cpu: 'cpu:amd ryzen 7 7800x3d' },
      use_case: null,
      resolution: null,
      cheaper_shop: 'shop_b',
      cheaper_shop_display: 'MSK Computers',
      savings_lkr: 61000,
      summary_reason: 'MSK Computers is LKR 61,000 cheaper with 1 compatible substitute.',
      by_shop: { shop_a: shopA, shop_b: shopB },
      attributions: [],
    };

    render(
      <ManualComparisonView
        comparison={comparison}
        comparePayload={{ selections: { cpu: 'cpu:amd ryzen 7 7800x3d' } }}
        powerDisclaimer="Estimate only."
        updatingShop={null}
        onOverrideSubstitute={onOverride}
      />,
    );

    expect(screen.getByText(/Save LKR 61,000 at MSK Computers/i)).toBeInTheDocument();
    expect(screen.getByText('Exact Match')).toBeInTheDocument();
    expect(screen.getByText(/Not available in MSK Computers/i)).toBeInTheDocument();

    // Trigger inline substitute dropdown override
    const select = screen.getByLabelText('Substitute Processor (CPU) in MSK Computers');
    await user.selectOptions(select, 'shop_b:cpu:0019');
    expect(onOverride).toHaveBeenCalledWith('shop_b', 'cpu', 'shop_b:cpu:0019');
  });
});
