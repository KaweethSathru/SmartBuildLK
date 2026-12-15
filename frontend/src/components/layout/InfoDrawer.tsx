import { useEffect } from 'react';
import { BookOpen, Database, X } from 'lucide-react';
import type { MetaOptionsResponse } from '../../types/api';

interface InfoDrawerProps {
  activeTab: 'coverage' | 'guide' | null;
  onClose: () => void;
  onSwitchTab: (tab: 'coverage' | 'guide') => void;
  meta: MetaOptionsResponse | null;
}

export function InfoDrawer({ activeTab, onClose, onSwitchTab, meta }: InfoDrawerProps) {
  useEffect(() => {
    if (!activeTab) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [activeTab, onClose]);

  if (!activeTab) return null;

  const helpEntries = meta ? Object.entries(meta.help_texts) : [];
  const coverageRows = meta?.coverage ?? [];

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div
        className="fixed inset-0 bg-slate-950/50 backdrop-blur-xs"
        onClick={onClose}
        aria-hidden="true"
      />
      <div className="relative z-10 flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
        {/* Drawer header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onSwitchTab('coverage')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === 'coverage'
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              <Database className="h-3.5 w-3.5" />
              Data Coverage
            </button>
            <button
              type="button"
              onClick={() => onSwitchTab('guide')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === 'guide'
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              <BookOpen className="h-3.5 w-3.5" />
              Beginner Hardware Guide
            </button>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close drawer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Drawer body */}
        <div className="flex-1 overflow-y-auto px-6 py-5">
          {!meta ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-6 text-center text-sm text-slate-500">
              Metadata is not loaded yet. Make sure the FastAPI backend is running on port 8000.
            </div>
          ) : activeTab === 'coverage' ? (
            <div>
              <h2 className="text-base font-bold text-slate-900">
                Catalogue Eligibility &amp; Verification Coverage
              </h2>
              <p className="mt-1 text-xs text-slate-500">
                Per-shop, per-slot counts showing verified eligible parts vs excluded items (never treating missing specs as zero).
              </p>

              <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-3.5 py-2.5">Shop</th>
                      <th className="px-3.5 py-2.5">Slot</th>
                      <th className="px-3 py-2.5 text-right">Listed</th>
                      <th className="px-3 py-2.5 text-right">Eligible</th>
                      <th className="px-3 py-2.5 text-right">Excluded</th>
                      <th className="px-3.5 py-2.5">Exclusion Reasons</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {coverageRows.map((row) => (
                      <tr key={`${row.shop}-${row.slot}`} className="hover:bg-slate-50/80">
                        <td className="px-3.5 py-2.5 font-medium text-slate-800 whitespace-nowrap">
                          {row.shop}
                        </td>
                        <td className="px-3.5 py-2.5 font-mono-num uppercase text-slate-600">
                          {row.slot}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono-num text-slate-700">
                          {row.listed}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono-num font-semibold text-emerald-700">
                          {row.eligible}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono-num">
                          <span
                            className={
                              row.excluded > 0
                                ? 'rounded-md bg-amber-50 px-1.5 py-0.5 font-semibold text-amber-700'
                                : 'text-slate-400'
                            }
                          >
                            {row.excluded}
                          </span>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-500">{row.exclusion_reasons}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <div>
              <h2 className="text-base font-bold text-slate-900">Beginner Hardware Guide</h2>
              <p className="mt-1 text-xs text-slate-500">
                Plain-language explanations of every PC component and key concepts used across SmartBuildLK.
              </p>

              <div className="mt-4 space-y-3">
                {helpEntries.map(([topic, description]) => (
                  <div
                    key={topic}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-4"
                  >
                    <h3 className="text-sm font-semibold text-slate-900">{topic}</h3>
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">{description}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
