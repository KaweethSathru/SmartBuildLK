import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError,
  getHealth,
  getMetaOptions,
  postAutoBudgetList,
  postAutoRecommend,
} from './api/client';
import { AutoBuildSidebar } from './components/auto/AutoBuildSidebar';
import { AutoBuildWorkspace } from './components/auto/AutoBuildWorkspace';
import { AppShell } from './components/layout/AppShell';
import { ManualBuildSidebar } from './components/manual/ManualBuildSidebar';
import { ManualBuildWorkspace } from './components/manual/ManualBuildWorkspace';
import type {
  AutoRequestPayload,
  BudgetListResponse,
  BuildMode,
  HealthResponse,
  ManualComparisonResponse,
  MetaOptionsResponse,
  RecommendationResponse,
  ShopId,
  Slot,
} from './types/api';

const DEFAULT_AUTO_FORM: AutoRequestPayload = {
  uses: ['gaming'],
  resolution: '1080p',
  budget_lkr: 450000,
  cpu_brand: 'any',
  gpu_brand: 'any',
  storage_mode: 'ssd_only',
  ssd_size_gb: null,
  hdd_size_gb: null,
  style: 'best_performance',
};

function snapBudgetToNearest(budgets: number[], preferred: number): number {
  if (budgets.length === 0) return preferred;
  if (budgets.includes(preferred)) return preferred;
  return budgets.reduce((best, cur) =>
    Math.abs(cur - preferred) < Math.abs(best - preferred) ? cur : best,
  );
}

export function App() {
  const [mode, setMode] = useState<BuildMode>('auto');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [meta, setMeta] = useState<MetaOptionsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Auto Build state (Phase 3)
  const [autoForm, setAutoForm] = useState<AutoRequestPayload>(DEFAULT_AUTO_FORM);
  const [budgetData, setBudgetData] = useState<BudgetListResponse | null>(null);
  const [budgetLoading, setBudgetLoading] = useState<boolean>(false);
  const [recommendation, setRecommendation] = useState<RecommendationResponse | null>(null);
  const [solving, setSolving] = useState<boolean>(false);
  const [solveError, setSolveError] = useState<string | null>(null);
  const didInitialRecommendRef = useRef<boolean>(false);

  // Manual Build state (Phase 4 — isolated from Auto Build state)
  const [manualSmartFilter, setManualSmartFilter] = useState<boolean>(true);
  const [manualSelections, setManualSelections] = useState<Partial<Record<Slot, string | null>>>({});
  const [manualOverrides, setManualOverrides] = useState<
    Record<ShopId, Partial<Record<Slot, string>>>
  >({ shop_a: {}, shop_b: {} });
  const [manualComparison, setManualComparison] = useState<ManualComparisonResponse | null>(null);

  const loadBootstrap = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [h, m] = await Promise.all([getHealth(), getMetaOptions()]);
      setHealth(h);
      setMeta(m);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`HTTP ${err.status}: ${err.detail}`);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('Unknown error connecting to SmartBuildLK API.');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadBootstrap();
  }, [loadBootstrap]);

  const runRecommend = useCallback(async (payload: AutoRequestPayload) => {
    setSolving(true);
    setSolveError(null);
    try {
      const rec = await postAutoRecommend(payload);
      setRecommendation(rec);
    } catch (err) {
      if (err instanceof ApiError) {
        setSolveError(`HTTP ${err.status}: ${err.detail}`);
      } else if (err instanceof Error) {
        setSolveError(err.message);
      } else {
        setSolveError('Failed to run Auto Build recommendation.');
      }
    } finally {
      setSolving(false);
    }
  }, []);

  // Re-fetch dynamic budget list whenever non-budget Auto Build constraints change
  const budgetConstraintKey = JSON.stringify({
    uses: autoForm.uses,
    resolution: autoForm.resolution,
    storage_mode: autoForm.storage_mode,
    cpu_brand: autoForm.cpu_brand,
    gpu_brand: autoForm.gpu_brand,
    ssd_size_gb: autoForm.ssd_size_gb,
    hdd_size_gb: autoForm.hdd_size_gb,
    style: autoForm.style,
  });

  useEffect(() => {
    if (!health) return;
    let cancelled = false;
    setBudgetLoading(true);

    postAutoBudgetList(autoForm)
      .then((res) => {
        if (cancelled) return;
        setBudgetData(res);

        if (res.budget_list.length > 0) {
          const snapped = snapBudgetToNearest(res.budget_list, autoForm.budget_lkr);
          const effectivePayload =
            snapped !== autoForm.budget_lkr ? { ...autoForm, budget_lkr: snapped } : autoForm;

          if (snapped !== autoForm.budget_lkr) {
            setAutoForm(effectivePayload);
          }

          // Auto-run one initial default recommendation on first load
          if (!didInitialRecommendRef.current) {
            didInitialRecommendRef.current = true;
            void runRecommend(effectivePayload);
          }
        }
      })
      .catch(() => {
        // Handled cleanly via top-level banner / budget empty state
      })
      .finally(() => {
        if (!cancelled) setBudgetLoading(false);
      });

    return () => {
      cancelled = true;
    };
    // Intentionally keyed on non-budget fields + health readiness
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [health, budgetConstraintKey]);

  const handleAcceptSsdOnlyFallback = () => {
    const nextPayload: AutoRequestPayload = {
      ...autoForm,
      storage_mode: 'ssd_only',
      hdd_size_gb: null,
    };
    setAutoForm(nextPayload);
    void runRecommend(nextPayload);
  };

  const handleApplyWhatIfBudget = (nextBudgetLkr: number) => {
    const nextPayload: AutoRequestPayload = {
      ...autoForm,
      budget_lkr: nextBudgetLkr,
    };
    setAutoForm(nextPayload);
    void runRecommend(nextPayload);
  };

  const handleResetManual = () => {
    setManualSelections({});
    setManualOverrides({ shop_a: {}, shop_b: {} });
    setManualComparison(null);
  };

  const manualSelectedCount = Object.values(manualSelections).filter(Boolean).length;
  const powerDisclaimer =
    meta?.power_disclaimer ??
    'This is an estimate; short power spikes and PSU quality are not captured.';

  return (
    <AppShell
      mode={mode}
      onModeChange={setMode}
      health={health}
      meta={meta}
      loading={loading}
      error={error}
      onRetry={() => void loadBootstrap()}
      sidebarSlot={
        mode === 'auto' ? (
          <AutoBuildSidebar
            meta={meta}
            form={autoForm}
            onFormChange={setAutoForm}
            budgetData={budgetData}
            budgetLoading={budgetLoading}
            solving={solving}
            onRunAutoBuild={() => void runRecommend(autoForm)}
          />
        ) : (
          <ManualBuildSidebar
            smartFilter={manualSmartFilter}
            onSmartFilterChange={setManualSmartFilter}
            selectedCount={manualSelectedCount}
            onReset={handleResetManual}
          />
        )
      }
    >
      {mode === 'auto' ? (
        <AutoBuildWorkspace
          recommendation={recommendation}
          solving={solving}
          solveError={solveError}
          powerDisclaimer={powerDisclaimer}
          onRecommendationChange={setRecommendation}
          onAcceptSsdOnlyFallback={handleAcceptSsdOnlyFallback}
          onApplyWhatIfBudget={handleApplyWhatIfBudget}
        />
      ) : (
        <ManualBuildWorkspace
          smartFilter={manualSmartFilter}
          selections={manualSelections}
          onSelectionsChange={setManualSelections}
          overridesByShop={manualOverrides}
          onOverridesChange={setManualOverrides}
          comparison={manualComparison}
          onComparisonChange={setManualComparison}
          powerDisclaimer={powerDisclaimer}
        />
      )}
    </AppShell>
  );
}

export default App;
