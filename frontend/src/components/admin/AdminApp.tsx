import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  ArrowLeft,
  CheckCircle2,
  Database,
  GitBranch,
  LogOut,
  Monitor,
  Shield,
} from 'lucide-react';
import { AdminApiError, getAdminSnapshots } from '../../api/adminClient';
import { getHealth } from '../../api/client';
import type { SnapshotsListResponse } from '../../types/admin';
import type { HealthResponse } from '../../types/api';
import { AdminSignIn } from './AdminSignIn';
import { ModelHealthTab } from './ModelHealthTab';
import { RefreshStepperTab } from './RefreshStepperTab';
import { SnapshotsTab } from './SnapshotsTab';

const SESSION_TOKEN_KEY = 'smartbuildlk_admin_token';

type AdminTab = 'snapshots' | 'pipeline' | 'models';

interface AdminAppProps {
  onBackToBuilder: () => void;
}

function readStoredToken(): string {
  try {
    return window.sessionStorage.getItem(SESSION_TOKEN_KEY) ?? '';
  } catch {
    return '';
  }
}

function writeStoredToken(token: string | null): void {
  try {
    if (token) {
      window.sessionStorage.setItem(SESSION_TOKEN_KEY, token);
    } else {
      window.sessionStorage.removeItem(SESSION_TOKEN_KEY);
    }
  } catch {
    // Ignore storage restriction errors in private browsing contexts
  }
}

export default function AdminApp({ onBackToBuilder }: AdminAppProps) {
  const [token, setToken] = useState<string>(() => readStoredToken());
  const [verified, setVerified] = useState<boolean>(false);
  const [verifyingStored, setVerifyingStored] = useState<boolean>(() => Boolean(readStoredToken()));
  const [activeTab, setActiveTab] = useState<AdminTab>('snapshots');
  const [snapshotsData, setSnapshotsData] = useState<SnapshotsListResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [workingSnapshotId, setWorkingSnapshotId] = useState<string | null>(null);

  const handleSignOut = useCallback(() => {
    writeStoredToken(null);
    setToken('');
    setVerified(false);
    setSnapshotsData(null);
    setWorkingSnapshotId(null);
  }, []);

  const handleAuthError = useCallback(
    (err: AdminApiError) => {
      if (err.status === 401 || err.status === 503) {
        handleSignOut();
      }
    },
    [handleSignOut],
  );

  const refreshAll = useCallback(
    async (tok: string) => {
      setLoading(true);
      try {
        const [snaps, h] = await Promise.all([getAdminSnapshots(tok), getHealth()]);
        setSnapshotsData(snaps);
        setHealth(h);
        setVerified(true);
      } catch (err) {
        if (err instanceof AdminApiError && (err.status === 401 || err.status === 503)) {
          handleSignOut();
        }
      } finally {
        setLoading(false);
        setVerifyingStored(false);
      }
    },
    [handleSignOut],
  );

  useEffect(() => {
    if (token && !verified) {
      void refreshAll(token);
    } else {
      setVerifyingStored(false);
    }
  }, [token, verified, refreshAll]);

  const handleAuthenticated = (newToken: string, initialSnapshots: SnapshotsListResponse) => {
    writeStoredToken(newToken);
    setToken(newToken);
    setSnapshotsData(initialSnapshots);
    setVerified(true);
    void getHealth().then(setHealth).catch(() => {});
  };

  if (verifyingStored) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-xs font-medium text-slate-600">
        Verifying admin session...
      </div>
    );
  }

  if (!token || !verified) {
    return (
      <AdminSignIn
        onAuthenticated={handleAuthenticated}
        onBackToBuilder={onBackToBuilder}
      />
    );
  }

  const activeSnapshotId =
    health?.snapshot_id ?? snapshotsData?.active_snapshot_id ?? '2026-11-14_1';

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Dark Navy Admin Utility Header */}
      <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900 text-slate-100 shadow-xs">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white">
              <Shield className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-white">
                SmartBuildLK Admin Console
              </div>
              <div className="text-[11px] text-slate-400">
                Versioned Data Refresh Pipeline &amp; ML Model Health
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/15 px-3 py-1 font-mono-num text-xs font-semibold text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
              Active: {activeSnapshotId}
            </span>

            <button
              type="button"
              onClick={onBackToBuilder}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Builder
            </button>

            <button
              type="button"
              onClick={handleSignOut}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-rose-300 hover:bg-slate-700"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign Out
            </button>
          </div>
        </div>

        {/* 3 Top Navigation Tabs */}
        <div className="border-t border-slate-800 bg-slate-950/50">
          <div className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 sm:px-6 lg:px-8">
            {(
              [
                { id: 'snapshots' as const, label: 'Snapshots & Rollback', icon: Database },
                { id: 'pipeline' as const, label: 'Refresh Pipeline', icon: GitBranch },
                { id: 'models' as const, label: 'Model Health', icon: Activity },
              ] as const
            ).map(({ id, label, icon: Icon }) => {
              const active = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setActiveTab(id)}
                  className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-semibold whitespace-nowrap transition ${
                    active
                      ? 'border-blue-500 text-white'
                      : 'border-transparent text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {label}
                </button>
              );
            })}
          </div>
        </div>
      </header>

      {/* Non-blocking Desktop-First Small-Screen Notice (< 768px, Section 25.12) */}
      <div
        role="status"
        className="border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900 md:hidden"
      >
        <div className="flex items-center gap-2">
          <Monitor className="h-4 w-4 shrink-0 text-amber-600" />
          <span>
            The Admin Data Refresh workspace is optimised for desktop/tablet screens (≥ 768 px).
            Tables scroll horizontally on smaller viewports.
          </span>
        </div>
      </div>

      {/* Main Content */}
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        {activeTab === 'snapshots' && (
          <SnapshotsTab
            token={token}
            data={snapshotsData}
            health={health}
            loading={loading}
            onRefresh={() => refreshAll(token)}
            onOpenInPipeline={(sid) => {
              setWorkingSnapshotId(sid);
              setActiveTab('pipeline');
            }}
            onStartNewRefresh={() => {
              setWorkingSnapshotId(null);
              setActiveTab('pipeline');
            }}
            onAuthError={handleAuthError}
          />
        )}

        {activeTab === 'pipeline' && (
          <RefreshStepperTab
            token={token}
            snapshotsData={snapshotsData}
            workingSnapshotId={workingSnapshotId}
            onSelectWorkingSnapshot={setWorkingSnapshotId}
            onRefreshGlobal={() => refreshAll(token)}
            onAuthError={handleAuthError}
          />
        )}

        {activeTab === 'models' && (
          <ModelHealthTab
            token={token}
            snapshots={snapshotsData?.snapshots ?? []}
            defaultSnapshotId={workingSnapshotId ?? activeSnapshotId}
            onAuthError={handleAuthError}
          />
        )}
      </main>
    </div>
  );
}
