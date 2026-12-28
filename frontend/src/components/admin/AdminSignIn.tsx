import { useState, type FormEvent } from 'react';
import { AlertCircle, ArrowLeft, KeyRound, Lock, ShieldAlert } from 'lucide-react';
import { AdminApiError, getAdminSnapshots } from '../../api/adminClient';
import type { SnapshotsListResponse } from '../../types/admin';

interface AdminSignInProps {
  onAuthenticated: (token: string, initialSnapshots: SnapshotsListResponse) => void;
  onBackToBuilder: () => void;
}

export function AdminSignIn({ onAuthenticated, onBackToBuilder }: AdminSignInProps) {
  const [tokenInput, setTokenInput] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleaned = tokenInput.trim();
    if (!cleaned) {
      setErrorStatus(401);
      setErrorMsg('Please enter your admin token.');
      return;
    }

    setSubmitting(true);
    setErrorStatus(null);
    setErrorMsg(null);
    try {
      const data = await getAdminSnapshots(cleaned);
      onAuthenticated(cleaned, data);
    } catch (err) {
      if (err instanceof AdminApiError) {
        setErrorStatus(err.status);
        setErrorMsg(err.detail);
      } else if (err instanceof Error) {
        setErrorStatus(0);
        setErrorMsg(err.message);
      } else {
        setErrorStatus(0);
        setErrorMsg('Could not reach the SmartBuildLK backend.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10 text-slate-900">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
        <div className="flex items-center justify-between">
          <div className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white">
            <Lock className="h-3.5 w-3.5 text-blue-400" />
            SmartBuildLK Admin
          </div>
          <button
            type="button"
            onClick={onBackToBuilder}
            className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Builder
          </button>
        </div>

        <h1 className="mt-5 text-xl font-bold tracking-tight text-slate-900">
          Admin Data Refresh Sign-In
        </h1>
        <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
          Enter the maintainer access token (<code className="font-mono-num">X-Admin-Token</code>)
          to manage shop price snapshots, review Model B matches, and publish catalogues. Your token
          is stored only in this browser tab&apos;s <code className="font-mono-num">sessionStorage</code>{' '}
          and cleared when you sign out or close the tab.
        </p>

        {errorStatus === 503 && (
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
            <div className="flex items-start gap-2.5">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div>
                <div className="font-semibold">Admin mode is disabled on the backend (HTTP 503)</div>
                <p className="mt-1 leading-relaxed text-amber-800">
                  Set <code className="rounded bg-amber-100 px-1 py-0.5 font-mono-num">SMARTBUILDLK_ADMIN_TOKEN</code>{' '}
                  in your environment and restart FastAPI, then try signing in again.
                </p>
              </div>
            </div>
          </div>
        )}

        {errorStatus !== null && errorStatus !== 503 && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-800">
            <div className="flex items-start gap-2.5">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <div>
                <div className="font-semibold">
                  {errorStatus === 401 ? 'Invalid Admin Token (HTTP 401)' : 'Connection Error'}
                </div>
                <p className="mt-0.5 text-rose-700">{errorMsg}</p>
              </div>
            </div>
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
          <div>
            <label
              htmlFor="admin-token-input"
              className="block text-xs font-semibold text-slate-700"
            >
              Admin Token
            </label>
            <div className="relative mt-1.5">
              <KeyRound className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                id="admin-token-input"
                type="password"
                autoComplete="off"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="Enter SMARTBUILDLK_ADMIN_TOKEN"
                className="w-full rounded-lg border border-slate-300 bg-white py-2.5 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-100"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Verifying Token...' : 'Sign In to Admin Workspace'}
          </button>
        </form>
      </div>
    </div>
  );
}
