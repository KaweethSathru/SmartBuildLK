import { lazy, Suspense, useState, type ReactNode } from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';
import type { BuildMode, HealthResponse, MetaOptionsResponse } from '../../types/api';
import { AcademicFooter } from './AcademicFooter';
import { Sidebar } from './Sidebar';
import { TopHeader } from './TopHeader';

const InfoDrawer = lazy(() =>
  import('./InfoDrawer').then((m) => ({ default: m.InfoDrawer })),
);

interface AppShellProps {
  mode: BuildMode;
  onModeChange: (mode: BuildMode) => void;
  health: HealthResponse | null;
  meta: MetaOptionsResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onOpenAdmin?: () => void;
  sidebarSlot?: ReactNode;
  children: ReactNode;
}

export function AppShell({
  mode,
  onModeChange,
  health,
  meta,
  loading,
  error,
  onRetry,
  onOpenAdmin,
  sidebarSlot,
  children,
}: AppShellProps) {
  const [drawerTab, setDrawerTab] = useState<'coverage' | 'guide' | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  return (
    <div className="flex min-h-screen overflow-x-clip bg-slate-50 text-slate-900">
      <Sidebar
        mode={mode}
        onModeChange={onModeChange}
        health={health}
        sidebarSlot={sidebarSlot}
        mobileOpen={mobileMenuOpen}
        onMobileClose={() => setMobileMenuOpen(false)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopHeader
          mode={mode}
          health={health}
          loading={loading}
          error={error}
          onRetry={onRetry}
          onOpenDrawer={(tab) => setDrawerTab(tab)}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
        />

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {error && (
            <div className="mb-6 flex flex-wrap items-start justify-between gap-4 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              <div className="flex items-start gap-3">
                <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
                <div>
                  <div className="font-semibold">Unable to connect to the FastAPI backend</div>
                  <p className="mt-0.5 text-xs text-rose-700">{error}</p>
                  <p className="mt-1.5 text-xs text-rose-700">
                    Start the API from the project root with{' '}
                    <code className="rounded bg-rose-100 px-1.5 py-0.5 font-mono-num text-[11px]">
                      .\.venv\Scripts\uvicorn.exe api.main:app --reload --port 8000
                    </code>{' '}
                    or run{' '}
                    <code className="rounded bg-rose-100 px-1.5 py-0.5 font-mono-num text-[11px]">
                      .\start_dev.ps1
                    </code>
                    .
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Retry Connection
              </button>
            </div>
          )}

          {children}
        </main>

        <AcademicFooter health={health} meta={meta} onOpenAdmin={onOpenAdmin} />
      </div>

      {drawerTab !== null && (
        <Suspense fallback={null}>
          <InfoDrawer
            activeTab={drawerTab}
            onClose={() => setDrawerTab(null)}
            onSwitchTab={(tab) => setDrawerTab(tab)}
            meta={meta}
          />
        </Suspense>
      )}
    </div>
  );
}
