import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AutoBuildSidebar } from '../components/auto/AutoBuildSidebar';
import { AutoBuildWorkspace } from '../components/auto/AutoBuildWorkspace';
import { AutoChartsPanel } from '../components/auto/AutoChartsPanel';
import { BuildPartCard } from '../components/auto/BuildPartCard';
import type {
  AutoRequestPayload,
  BudgetListResponse,
  MetaOptionsResponse,
  PartDto,
  RecommendationResponse,
} from '../types/api';

function makePart(overrides: Partial<PartDto> = {}): PartDto {
  return {
    part_id: 'shop_a:cpu:0001',
    slot: 'cpu',
    slot_label: 'Processor (CPU)',
    shop: 'shop_a',
    shop_display: 'Gamestreet',
    name: 'AMD Ryzen 5 8400F',
    brand: 'AMD',
    price_lkr: 54000,
    price_date: '2026-12-16',
    specs: { socket: 'AM5', cores: 6, threads: 12, processor_power_w: 65 },
    metrics: {
      cpu_mt: {
        benchmark_key: 'est:ryzen_5_8400f',
        score: 172.4,
        type: 'estimated',
        percentile: 48.2,
        tier: 1,
        tier_label: 'Mid',
        est_low: 77.6,
        est_high: 267.2,
        est_model: 'linear',
      },
    },
    image_url: '/assets/images/placeholders/cpu.svg',
    is_custom_image: false,
    budget_share_pct: 15.0,
    fair_price_lkr: 64000,
    fair_price_low_lkr: 55000,
    fair_price_high_lkr: 74000,
    price_gap_pct: -15.6,
    price_label: 'good_deal',
    ...overrides,
  };
}

const SAMPLE_META: MetaOptionsResponse = {
  data_source: 'real',
  shop_display_names: { shop_a: 'Gamestreet', shop_b: 'MSK Computers' },
  price_dates: { shop_a: '2026-12-16', shop_b: '2026-12-16' },
  uses: [
    { key: 'gaming', label: 'Gaming', gpu_required: true },
    { key: 'office', label: 'Office Work', gpu_required: false },
  ],
  resolutions: ['1080p', '1440p', '4K'],
  storage_modes: [
    { key: 'ssd_only', label: 'SSD only' },
    { key: 'ssd_hdd', label: 'SSD + HDD (Mixed)' },
  ],
  styles: [
    { key: 'best_performance', label: 'Best Performance' },
    { key: 'best_value', label: 'Best Value' },
  ],
  catalogue_options: {
    cpu_brands: ['amd', 'intel'],
    gpu_brands: ['nvidia'],
    ssd_sizes: [256, 512, 1000],
    hdd_sizes: [1000, 2000],
    gpu_required: true,
  },
  coverage: [],
  help_texts: {},
  attributions: [],
  power_disclaimer: 'Estimate only.',
};

const SAMPLE_BUDGET: BudgetListResponse = {
  budget_list: [250000, 350000, 450000, 550000],
  storage_mode_minimums: { ssd_only: 250000, ssd_hdd: 290000 },
};

describe('Auto Build UI components', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders only Value Frontier and Budget Sensitivity charts in AutoChartsPanel (no redundant descriptive charts)', async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/analytics/pareto')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              metric: 'gpu_gaming',
              category: 'gpu',
              count: 2,
              pareto_count: 2,
              gems_count: 1,
              rows: [
                {
                  name: 'RTX 5060',
                  shop: 'shop_b',
                  shop_display: 'MSK Computers',
                  price_lkr: 155000,
                  score: 7200,
                  percentile: 45,
                  tier_label: 'Mid',
                  is_pareto: true,
                  residual_z: 1.2,
                  value_label: 'Undervalued Gem',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        );
      }
      if (url.includes('/api/analytics/fair-prices')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              slot: 'gpu',
              gate_passed: true,
              count: 1,
              message: null,
              disclaimer: "Expected prices are estimated from these two shops' own listings; they are not market prices.",
              gate: null,
              rows: [
                {
                  part_id: 'shop_b:gpu:0001',
                  name: 'RTX 5060',
                  shop: 'shop_b',
                  shop_display: 'MSK Computers',
                  price_lkr: 155000,
                  fair_price_lkr: 185000,
                  fair_price_low_lkr: 159000,
                  fair_price_high_lkr: 215000,
                  price_gap_pct: -16.2,
                  price_label: 'good_deal',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        );
      }
      if (url.includes('/api/analytics/budget-sensitivity')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              current_budget_lkr: 450000,
              sweet_spot: {
                budget_lkr: 500000,
                suitability_pct: 76.5,
                chosen_shop_display: 'MSK Computers',
              },
              points: [
                {
                  budget_lkr: 350000,
                  suitability_pct: 55.0,
                  chosen_shop_display: 'MSK Computers',
                  cpu_name: 'Ryzen 5 5600',
                  gpu_name: 'RTX 5060',
                  ram_gb: 16,
                  ssd_gb: 512,
                  marginal_gain_per_100k: null,
                  key_upgrade: 'Baseline',
                },
                {
                  budget_lkr: 500000,
                  suitability_pct: 76.5,
                  chosen_shop_display: 'MSK Computers',
                  cpu_name: 'Ryzen 5 7600X3D',
                  gpu_name: 'RTX 5060 Ti',
                  ram_gb: 32,
                  ssd_gb: 1000,
                  marginal_gain_per_100k: 14.3,
                  key_upgrade: 'Upgraded GPU & 32 GB DDR5',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        );
      }
      return Promise.resolve(new Response('{}', { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AutoChartsPanel
        request={{
          uses: ['gaming'],
          resolution: '1440p',
          budget_lkr: 450000,
          storage_mode: 'ssd_only',
          style: 'best_performance',
        }}
      />,
    );

    // Both algorithmic charts render cleanly
    expect(screen.getByText('Market Value & Fair Price Analysis')).toBeInTheDocument();
    expect(screen.getByText(/Live Budget Sensitivity & Diminishing Returns/i)).toBeInTheDocument();
    expect(await screen.findByText(/Best Value Deals/i)).toBeInTheDocument();

    // Removed redundant descriptive charts must NOT exist
    expect(screen.queryByText('Build Budget Split')).not.toBeInTheDocument();
    expect(screen.queryByText(/Shop Price Comparison/i)).not.toBeInTheDocument();

    // Trigger on-demand Budget Sensitivity curve & verify Kneedle Sweet Spot displays
    await user.click(screen.getByRole('button', { name: /Run Budget Sensitivity Analysis/i }));
    expect(await screen.findByText(/Detected Sweet Spot \(Kneedle Elbow\):/i)).toBeInTheDocument();
    expect(screen.getAllByText(/LKR 500,000/).length).toBeGreaterThanOrEqual(1);
  });

  it('renders selection-only AutoBuildSidebar controls and toggles use cases & styles', async () => {
    const user = userEvent.setup();
    const onFormChange = vi.fn();
    const onRunAutoBuild = vi.fn();
    const form: AutoRequestPayload = {
      uses: ['gaming'],
      resolution: '1080p',
      budget_lkr: 450000,
      cpu_brand: 'any',
      gpu_brand: 'any',
      storage_mode: 'ssd_only',
      style: 'best_performance',
    };

    render(
      <AutoBuildSidebar
        meta={SAMPLE_META}
        form={form}
        onFormChange={onFormChange}
        budgetData={SAMPLE_BUDGET}
        budgetLoading={false}
        solving={false}
        onRunAutoBuild={onRunAutoBuild}
      />,
    );

    expect(screen.getByText('1. Use Cases')).toBeInTheDocument();
    expect(screen.getByText('2. Gaming Resolution')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Gaming' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Best Performance' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    await user.click(screen.getByRole('button', { name: 'Best Value' }));
    expect(onFormChange).toHaveBeenCalledWith(expect.objectContaining({ style: 'best_value' }));

    await user.click(screen.getByRole('button', { name: /Auto Build/i }));
    expect(onRunAutoBuild).toHaveBeenCalledTimes(1);
  });

  it('renders Fair Price chips (Good deal / Fair price / Above expected) and ML-3 Estimated badge on BuildPartCard', async () => {
    const user = userEvent.setup();
    const onToggleLock = vi.fn();

    const { rerender } = render(
      <BuildPartCard
        part={makePart({ price_label: 'good_deal', price_gap_pct: -15.6 })}
        isLocked={false}
        onToggleLock={onToggleLock}
        compatibleOptions={null}
        loadingCompatible={false}
        onRequestCompatible={vi.fn()}
        onSwapPart={vi.fn()}
        swapping={false}
      />,
    );

    // Good deal chip + ML-3 Estimated by ML badge + 80% conformal interval
    expect(screen.getByText(/Good deal \(-16%\)/i)).toBeInTheDocument();
    expect(screen.getByText('Estimated by ML')).toBeInTheDocument();
    expect(screen.getByText(/est\. 77\.6–267\.2/)).toBeInTheDocument();

    // Soft lock click
    await user.click(screen.getByRole('button', { name: /^Lock$/i }));
    expect(onToggleLock).toHaveBeenCalledWith('cpu');

    // Fair price chip
    rerender(
      <BuildPartCard
        part={makePart({ price_label: 'fair', price_gap_pct: 2.1, metrics: {} })}
        isLocked={true}
        onToggleLock={onToggleLock}
        compatibleOptions={null}
        loadingCompatible={false}
        onRequestCompatible={vi.fn()}
        onSwapPart={vi.fn()}
        swapping={false}
      />,
    );
    expect(screen.getByText(/Fair price \(\+2%\)/i)).toBeInTheDocument();
    expect(screen.getByText('Soft-locked')).toBeInTheDocument();

    // Above expected chip
    rerender(
      <BuildPartCard
        part={makePart({ price_label: 'overpriced', price_gap_pct: 19.4, metrics: {} })}
        isLocked={false}
        onToggleLock={onToggleLock}
        compatibleOptions={null}
        loadingCompatible={false}
        onRequestCompatible={vi.fn()}
        onSwapPart={vi.fn()}
        swapping={false}
      />,
    );
    expect(screen.getByText(/Above expected \(\+19%\)/i)).toBeInTheDocument();
  });

  it('gracefully handles infeasible Auto Build responses and offers explicit SSD-Only Fallback', async () => {
    const user = userEvent.setup();
    const onAcceptFallback = vi.fn();

    const infeasibleRec: RecommendationResponse = {
      request: {
        uses: ['gaming'],
        resolution: '1080p',
        budget_lkr: 200000,
        cpu_brand: 'any',
        gpu_brand: 'any',
        storage_mode: 'ssd_hdd',
        ssd_size_gb: null,
        hdd_size_gb: null,
        style: 'best_performance',
      },
      chosen_shop: null,
      chosen_shop_display: null,
      choice_reason: 'Budget LKR 200,000 is below the SSD + HDD minimum of LKR 230,000.',
      price_dates: { shop_a: '2026-12-16', shop_b: '2026-12-16' },
      attributions: [],
      results_by_shop: {
        shop_a: {
          shop: 'shop_a',
          shop_display: 'Gamestreet',
          price_date: '2026-12-16',
          status: 'infeasible',
          build: null,
          suitability: null,
          suitability_pct: null,
          dropped_preferences: [],
          changes: [],
          blocking: ['Budget too low for SSD + HDD'],
          rules: [],
          peak_w: null,
          recommended_psu_w: null,
          psu_load: null,
          balance: null,
          platform_balance_note: '',
          thermal_balance_note: '',
          chassis_balance_note: '',
          mandatory_footer: 'Prices as of 2026-12-16, from Gamestreet. Availability is not checked.',
        },
        shop_b: {
          shop: 'shop_b',
          shop_display: 'MSK Computers',
          price_date: '2026-12-16',
          status: 'infeasible',
          build: null,
          suitability: null,
          suitability_pct: null,
          dropped_preferences: [],
          changes: [],
          blocking: ['Budget too low for SSD + HDD'],
          rules: [],
          peak_w: null,
          recommended_psu_w: null,
          psu_load: null,
          balance: null,
          platform_balance_note: '',
          thermal_balance_note: '',
          chassis_balance_note: '',
          mandatory_footer: 'Prices as of 2026-12-16, from MSK Computers. Availability is not checked.',
        },
      },
      explanations: [],
      fallback_offer: {
        status: 'optimal',
        suitability: 0.42,
        suitability_pct: 42.0,
        dropped_preferences: [],
        changes: ['Switched to SSD only to fit within LKR 200,000.'],
        blocking: [],
        build: {
          shop: 'shop_b',
          shop_display: 'MSK Computers',
          storage_mode: 'ssd_only',
          storage_mode_label: 'SSD only',
          total_price_lkr: 196500,
          money_left_lkr: 3500,
          locked_slots: [],
          parts: [],
          parts_by_slot: {},
        },
      },
      mandatory_footer: 'Prices as of 2026-12-16. Availability is not checked.',
    };

    render(
      <AutoBuildWorkspace
        recommendation={infeasibleRec}
        solving={false}
        solveError={null}
        powerDisclaimer="Estimate only."
        onRecommendationChange={vi.fn()}
        onAcceptSsdOnlyFallback={onAcceptFallback}
        onApplyWhatIfBudget={vi.fn()}
      />,
    );

    expect(screen.getByText('No feasible build for this configuration')).toBeInTheDocument();
    expect(screen.getByText(/SSD-Only Fallback Available/i)).toBeInTheDocument();
    expect(screen.getByText(/MSK Computers can build an SSD-only PC/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Accept SSD-Only Fallback/i }));
    expect(onAcceptFallback).toHaveBeenCalledTimes(1);
  });
});
