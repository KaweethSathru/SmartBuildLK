import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  FileEdit,
  Save,
  ShieldAlert,
} from 'lucide-react';
import {
  AdminApiError,
  getAdminManualEntry,
  getAdminReview,
  postAdminManualEntry,
  postAdminReview,
} from '../../api/adminClient';
import type {
  AdminFieldError,
  ManualEntryQueueItem,
  ManualEntryQueueResponse,
  ReviewDecisionInput,
  ReviewRowDto,
  ReviewRowsResponse,
} from '../../types/admin';

interface ReviewManualStepProps {
  token: string;
  snapshotId: string;
  onNextStep: () => void;
  onAuthError: (err: AdminApiError) => void;
}

const SOCKETS = ['AM4', 'AM5', 'LGA1200', 'LGA1700', 'LGA1851'];
const FORM_FACTORS = ['ATX', 'EATX', 'Micro ATX', 'Mini ITX'];
const MEMORY_TYPES = ['DDR4', 'DDR5'];
const POWER_DEFS = ['max_turbo', 'ppt', 'tdp'];

const SLOT_MANUAL_FIELDS: Record<string, Array<{ key: string; label: string; type: 'text' | 'number' | 'select' | 'bool'; options?: string[]; placeholder?: string }>> = {
  cpu: [
    { key: 'socket', label: 'Socket', type: 'select', options: SOCKETS },
    { key: 'cores', label: 'Cores', type: 'number', placeholder: 'e.g. 8' },
    { key: 'threads', label: 'Threads', type: 'number', placeholder: 'e.g. 16' },
    { key: 'processor_power_w', label: 'Max Power (W, 15-400)', type: 'number', placeholder: 'e.g. 162' },
    { key: 'power_definition', label: 'Power Definition', type: 'select', options: POWER_DEFS },
    { key: 'integrated_graphics', label: 'Integrated Graphics', type: 'bool' },
    { key: 'boxed_cooler_included', label: 'Boxed Cooler Included', type: 'bool' },
  ],
  motherboard: [
    { key: 'socket', label: 'Socket', type: 'select', options: SOCKETS },
    { key: 'chipset', label: 'Chipset', type: 'text', placeholder: 'e.g. B650' },
    { key: 'form_factor', label: 'Form Factor', type: 'select', options: FORM_FACTORS },
    { key: 'memory_type', label: 'Memory Type', type: 'select', options: MEMORY_TYPES },
  ],
  gpu: [
    { key: 'gpu_model', label: 'GPU Model', type: 'text', placeholder: 'e.g. RTX 5070' },
    { key: 'vram_gb', label: 'VRAM (GB, 1-128)', type: 'number', placeholder: 'e.g. 12' },
    { key: 'length_mm', label: 'Length (mm, 100-450)', type: 'number', placeholder: 'e.g. 304' },
    { key: 'board_power_w', label: 'Board Power (W, 15-800)', type: 'number', placeholder: 'e.g. 250' },
    { key: 'recommended_psu_w', label: 'Rec. PSU (W, 200-1600)', type: 'number', placeholder: 'e.g. 650' },
  ],
  case: [
    { key: 'supported_form_factors', label: 'Form Factors (;-separated)', type: 'text', placeholder: 'ATX;Micro ATX;Mini ITX' },
    { key: 'max_gpu_length_mm', label: 'Max GPU (mm, 150-600)', type: 'number', placeholder: 'e.g. 380' },
    { key: 'max_cooler_height_mm', label: 'Max Cooler (mm, 50-250)', type: 'number', placeholder: 'e.g. 165' },
    { key: 'drive_bays_3_5', label: '3.5" Bays (0-12)', type: 'number', placeholder: 'e.g. 2' },
    { key: 'drive_bays_2_5', label: '2.5" Bays (0-16)', type: 'number', placeholder: 'e.g. 2' },
  ],
};

interface DraftManualForm {
  source_url: string;
  date_verified: string;
  fields: Record<string, string | boolean>;
}

export function ReviewManualStep({
  token,
  snapshotId,
  onNextStep,
  onAuthError,
}: ReviewManualStepProps) {
  const [subTab, setSubTab] = useState<'review' | 'manual'>('review');

  // Match Review state
  const [slotFilter, setSlotFilter] = useState<string>('');
  const [decisionFilter, setDecisionFilter] = useState<string>('review');
  const [page, setPage] = useState<number>(1);
  const [reviewData, setReviewData] = useState<ReviewRowsResponse | null>(null);
  const [draftDecisions, setDraftDecisions] = useState<Record<string, ReviewDecisionInput>>({});
  const [showSpotCheck, setShowSpotCheck] = useState<boolean>(false);
  const [savingReview, setSavingReview] = useState<boolean>(false);
  const [reviewMsg, setReviewMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  // Manual Entry state
  const [queueData, setQueueData] = useState<ManualEntryQueueResponse | null>(null);
  const [draftForms, setDraftForms] = useState<Record<string, DraftManualForm>>({});
  const [savingRowKey, setSavingRowKey] = useState<string | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<string, AdminFieldError[]>>({});
  const [manualMsg, setManualMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const loadReview = useCallback(async () => {
    try {
      const res = await getAdminReview(token, snapshotId, {
        slot: slotFilter || undefined,
        decision: decisionFilter || undefined,
        page,
        pageSize: 30,
      });
      setReviewData(res);
    } catch (err) {
      if (err instanceof AdminApiError && (err.status === 401 || err.status === 503)) {
        onAuthError(err);
      }
    }
  }, [token, snapshotId, slotFilter, decisionFilter, page, onAuthError]);

  const loadManual = useCallback(async () => {
    try {
      const res = await getAdminManualEntry(token, snapshotId);
      setQueueData(res);
    } catch (err) {
      if (err instanceof AdminApiError && (err.status === 401 || err.status === 503)) {
        onAuthError(err);
      }
    }
  }, [token, snapshotId, onAuthError]);

  useEffect(() => {
    void loadReview();
  }, [loadReview]);

  useEffect(() => {
    void loadManual();
  }, [loadManual]);

  const setRowDecision = (
    row: ReviewRowDto,
    decision: 'accept' | 'new_product' | 'skip',
    candidateId?: string,
  ) => {
    setDraftDecisions((prev) => ({
      ...prev,
      [row.row_id]: {
        row_id: row.row_id,
        decision,
        candidate_id: decision === 'accept' ? candidateId ?? row.candidates[0]?.candidate_id ?? '' : null,
      },
    }));
  };

  const handleSaveReview = async () => {
    const items = Object.values(draftDecisions);
    if (items.length === 0) return;
    setSavingReview(true);
    setReviewMsg(null);
    try {
      const res = await postAdminReview(token, snapshotId, items);
      setDraftDecisions({});
      setReviewMsg({
        type: 'ok',
        text: `Saved ${res.saved_count} review decision(s) (${res.total_decided} total recorded).`,
      });
      await Promise.all([loadReview(), loadManual()]);
    } catch (err) {
      if (err instanceof AdminApiError) {
        if (err.status === 401 || err.status === 503) {
          onAuthError(err);
          return;
        }
        setReviewMsg({ type: 'err', text: `HTTP ${err.status}: ${err.detail}` });
      }
    } finally {
      setSavingReview(false);
    }
  };

  const getDraft = (item: ManualEntryQueueItem): DraftManualForm => {
    const key = `${item.slot}:${item.product_name}`;
    return (
      draftForms[key] ?? {
        source_url: '',
        date_verified: new Date().toISOString().slice(0, 10),
        fields: {},
      }
    );
  };

  const updateDraft = (item: ManualEntryQueueItem, patch: Partial<DraftManualForm>) => {
    const key = `${item.slot}:${item.product_name}`;
    setDraftForms((prev) => {
      const cur = prev[key] ?? getDraft(item);
      return { ...prev, [key]: { ...cur, ...patch } };
    });
  };

  const updateDraftField = (item: ManualEntryQueueItem, field: string, value: string | boolean) => {
    const key = `${item.slot}:${item.product_name}`;
    setDraftForms((prev) => {
      const cur = prev[key] ?? getDraft(item);
      return {
        ...prev,
        [key]: { ...cur, fields: { ...cur.fields, [field]: value } },
      };
    });
  };

  const handleSaveManualItem = async (item: ManualEntryQueueItem) => {
    const key = `${item.slot}:${item.product_name}`;
    const draft = getDraft(item);
    setSavingRowKey(key);
    setManualMsg(null);
    setRowErrors((prev) => ({ ...prev, [key]: [] }));

    const cleanFields: Record<string, string | number | boolean | null> = {};
    for (const [k, v] of Object.entries(draft.fields)) {
      if (typeof v === 'boolean') {
        cleanFields[k] = v;
      } else if (v.trim() !== '') {
        cleanFields[k] = v.trim();
      }
    }

    try {
      const res = await postAdminManualEntry(token, snapshotId, [
        {
          slot: item.slot,
          product_name: item.product_name,
          shops: item.shops,
          source_url: draft.source_url.trim(),
          date_verified: draft.date_verified.trim(),
          fields: cleanFields,
        },
      ]);
      setQueueData(res.queue);
      setManualMsg({
        type: 'ok',
        text: `Saved verified specs for "${item.product_name}" (appended: ${res.appended}, skipped existing: ${res.skipped_existing_verified}).`,
      });
    } catch (err) {
      if (err instanceof AdminApiError) {
        if (err.status === 401 || err.status === 503) {
          onAuthError(err);
          return;
        }
        if (err.fieldErrors.length > 0) {
          setRowErrors((prev) => ({ ...prev, [key]: err.fieldErrors }));
        }
        setManualMsg({ type: 'err', text: err.detail });
      }
    } finally {
      setSavingRowKey(null);
    }
  };

  const reviewCount = reviewData?.summary?.by_suggested_decision?.review ?? 0;
  const rejectCount = reviewData?.summary?.by_suggested_decision?.reject ?? 0;
  const manualRemaining = queueData?.remaining ?? 0;
  const draftCount = Object.keys(draftDecisions).length;

  return (
    <div className="space-y-5">
      {/* Sub-Tab Selector */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-xs">
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setSubTab('review')}
            className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
              subTab === 'review'
                ? 'bg-blue-600 text-white'
                : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            <ClipboardCheck className="h-4 w-4" />
            Match Review Queue
            <span
              className={`rounded-full px-2 py-0.5 font-mono-num text-[11px] ${
                subTab === 'review' ? 'bg-blue-500 text-white' : 'bg-white text-slate-700'
              }`}
            >
              {reviewCount} review · {rejectCount} new
            </span>
          </button>

          <button
            type="button"
            onClick={() => setSubTab('manual')}
            className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
              subTab === 'manual'
                ? 'bg-blue-600 text-white'
                : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            <FileEdit className="h-4 w-4" />
            Manual Entry Queue
            <span
              className={`rounded-full px-2 py-0.5 font-mono-num text-[11px] ${
                subTab === 'manual' ? 'bg-blue-500 text-white' : 'bg-white text-slate-700'
              }`}
            >
              {manualRemaining} pending
            </span>
          </button>
        </div>

        <button
          type="button"
          onClick={onNextStep}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
        >
          Proceed to Step 3: Rebuild &amp; Diff
          <ArrowRight className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Sub-Tab 1: Match Review Queue */}
      {subTab === 'review' && (
        <div className="space-y-4">
          {reviewMsg && (
            <div
              className={`rounded-xl border px-4 py-3 text-xs font-medium ${
                reviewMsg.type === 'ok'
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-rose-200 bg-rose-50 text-rose-800'
              }`}
            >
              {reviewMsg.text}
            </div>
          )}

          {/* Auto-Accept Spot Check Collapsible */}
          {reviewData && reviewData.auto_accept_spot_check.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
              <button
                type="button"
                onClick={() => setShowSpotCheck((s) => !s)}
                className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                <span>
                  Auto-Accept Spot Check (Random Sample of {reviewData.auto_accept_spot_check.length}{' '}
                  Model B Auto-Accepted Rows)
                </span>
                {showSpotCheck ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </button>
              {showSpotCheck && (
                <div className="border-t border-slate-100 px-4 py-3">
                  <div className="space-y-2 text-xs">
                    {reviewData.auto_accept_spot_check.map((row) => (
                      <div
                        key={row.row_id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2"
                      >
                        <div>
                          <span className="font-mono-num text-[10px] uppercase text-slate-500">
                            {row.shop} · {row.slot}
                          </span>
                          <div className="font-medium text-slate-900">{row.new_product_name}</div>
                        </div>
                        <div className="text-right">
                          <div className="text-emerald-800">
                            → {row.candidates[0]?.candidate_name ?? '—'}
                          </div>
                          <div className="font-mono-num text-[11px] text-slate-500">
                            p = {row.candidates[0]?.p?.toFixed(3) ?? '—'} · sim{' '}
                            {row.candidates[0]?.similarity?.toFixed(1) ?? '—'}%
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Filters & Save Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-xs">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                value={decisionFilter}
                onChange={(e) => {
                  setDecisionFilter(e.target.value);
                  setPage(1);
                }}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
              >
                <option value="review">Suggested: Review ({reviewCount})</option>
                <option value="reject">Suggested: New / Reject ({rejectCount})</option>
                <option value="auto_accept">
                  Suggested: Auto-Accept ({reviewData?.summary?.by_suggested_decision?.auto_accept ?? 0})
                </option>
                <option value="exact_carry_over">
                  Exact Carry-Over ({reviewData?.summary?.by_suggested_decision?.exact_carry_over ?? 0})
                </option>
                <option value="">All Rows ({reviewData?.summary?.total_rows ?? 0})</option>
              </select>

              <select
                value={slotFilter}
                onChange={(e) => {
                  setSlotFilter(e.target.value);
                  setPage(1);
                }}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
              >
                <option value="">All Slots</option>
                {['cpu', 'cooler', 'motherboard', 'ram', 'ssd', 'hdd', 'gpu', 'psu', 'case'].map(
                  (sl) => (
                    <option key={sl} value={sl}>
                      {sl.toUpperCase()}
                    </option>
                  ),
                )}
              </select>
            </div>

            <button
              type="button"
              disabled={draftCount === 0 || savingReview}
              onClick={() => void handleSaveReview()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {savingReview ? 'Saving...' : `Save ${draftCount} Decision(s)`}
            </button>
          </div>

          {/* Review Rows */}
          <div className="space-y-3">
            {!reviewData || reviewData.rows.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
                No rows match the current filter. Try switching to &ldquo;New / Reject&rdquo; or
                &ldquo;All Rows&rdquo;, or proceed to Manual Entry / Rebuild.
              </div>
            ) : (
              reviewData.rows.map((row) => {
                const draft = draftDecisions[row.row_id];
                const effDecision = draft?.decision ?? row.admin_decision ?? null;
                const effCandId = draft?.candidate_id ?? row.admin_candidate_id ?? null;

                return (
                  <div
                    key={row.row_id}
                    className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono-num text-[10px] font-bold uppercase text-slate-700">
                            {row.shop} · {row.slot}
                          </span>
                          <span className="rounded bg-blue-50 px-1.5 py-0.5 font-mono-num text-[10px] font-semibold text-blue-700">
                            suggested: {row.suggested_decision}
                          </span>
                          {row.veto_reason && (
                            <span className="inline-flex items-center gap-1 rounded bg-rose-100 px-1.5 py-0.5 font-mono-num text-[10px] font-semibold text-rose-800">
                              <ShieldAlert className="h-3 w-3" />
                              Veto: {row.veto_reason}
                            </span>
                          )}
                          {effDecision && (
                            <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono-num text-[10px] font-bold text-emerald-800">
                              Selected: {effDecision}
                            </span>
                          )}
                        </div>
                        <div className="mt-1.5 text-sm font-bold text-slate-900">
                          {row.new_product_name}
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          onClick={() => setRowDecision(row, 'new_product')}
                          className={`rounded-lg border px-2.5 py-1 text-xs font-semibold ${
                            effDecision === 'new_product'
                              ? 'border-blue-600 bg-blue-600 text-white'
                              : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                          }`}
                        >
                          New Product
                        </button>
                        <button
                          type="button"
                          onClick={() => setRowDecision(row, 'skip')}
                          className={`rounded-lg border px-2.5 py-1 text-xs font-semibold ${
                            effDecision === 'skip'
                              ? 'border-rose-600 bg-rose-600 text-white'
                              : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                          }`}
                        >
                          Skip Row
                        </button>
                      </div>
                    </div>

                    {row.candidates.length > 0 && (
                      <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-3">
                        {row.candidates.map((cand) => {
                          const isPicked =
                            effDecision === 'accept' && effCandId === cand.candidate_id;
                          return (
                            <button
                              key={cand.candidate_id}
                              type="button"
                              onClick={() => setRowDecision(row, 'accept', cand.candidate_id)}
                              className={`rounded-lg border p-2.5 text-left text-xs transition ${
                                isPicked
                                  ? 'border-emerald-500 bg-emerald-50 ring-1 ring-emerald-400'
                                  : 'border-slate-200 bg-slate-50/70 hover:border-blue-300 hover:bg-blue-50/30'
                              }`}
                            >
                              <div className="flex items-center justify-between gap-1">
                                <span className="font-mono-num text-[10px] font-bold text-slate-500">
                                  #{cand.rank} · {cand.candidate_id}
                                </span>
                                <span className="font-mono-num text-[11px] font-bold text-blue-700">
                                  p={cand.p !== null ? cand.p.toFixed(3) : '—'}
                                </span>
                              </div>
                              <div className="mt-1 line-clamp-2 font-semibold text-slate-900">
                                {cand.candidate_name}
                              </div>
                              <div className="mt-1 flex items-center justify-between text-[10px] text-slate-500">
                                <span className="font-mono-num">
                                  Sim: {cand.similarity !== null ? `${cand.similarity.toFixed(1)}%` : '—'}
                                </span>
                                {cand.veto_reason && (
                                  <span className="font-semibold text-rose-700">
                                    Veto: {cand.veto_reason}
                                  </span>
                                )}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>

          {/* Pagination */}
          {reviewData && reviewData.total > reviewData.page_size && (
            <div className="flex items-center justify-between text-xs text-slate-600">
              <span>
                Page {reviewData.page} of {Math.ceil(reviewData.total / reviewData.page_size)} (
                {reviewData.total} matching rows)
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1 font-semibold disabled:opacity-40"
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={page * reviewData.page_size >= reviewData.total}
                  onClick={() => setPage((p) => p + 1)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1 font-semibold disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Sub-Tab 2: Manual Entry Queue */}
      {subTab === 'manual' && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-bold text-slate-900">
                  Manual-Entry Queue — {queueData?.progress_text ?? '0 of 0 products complete'}
                </div>
                <p className="mt-0.5 text-xs text-slate-600">
                  Enter manufacturer-verified specifications with <code className="font-mono-num">source_url</code>{' '}
                  and <code className="font-mono-num">date_verified</code>. Earlier verified rows are never
                  overwritten. <strong>Incomplete items may be deferred safely</strong> — they stay
                  excluded from recommendations until verified.
                </p>
              </div>
              {queueData && queueData.total > 0 && (
                <div className="w-40">
                  <div className="h-2 overflow-hidden rounded-full bg-slate-200">
                    <div
                      className="h-full bg-emerald-500 transition-all"
                      style={{
                        width: `${Math.round((queueData.completed / Math.max(1, queueData.total)) * 100)}%`,
                      }}
                    />
                  </div>
                  <div className="mt-1 text-right font-mono-num text-[10px] text-slate-500">
                    {queueData.completed}/{queueData.total} complete
                  </div>
                </div>
              )}
            </div>
          </div>

          {manualMsg && (
            <div
              className={`rounded-xl border px-4 py-3 text-xs font-medium ${
                manualMsg.type === 'ok'
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-rose-200 bg-rose-50 text-rose-800'
              }`}
            >
              {manualMsg.text}
            </div>
          )}

          {!queueData || queueData.items.length === 0 ? (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-6 text-center text-xs font-medium text-emerald-900">
              <CheckCircle2 className="mx-auto mb-2 h-6 w-6 text-emerald-600" />
              All products in this snapshot have verified critical specifications. Ready for Step 3: Rebuild.
            </div>
          ) : (
            queueData.items.map((item) => {
              const key = `${item.slot}:${item.product_name}`;
              const draft = getDraft(item);
              const fDefs = SLOT_MANUAL_FIELDS[item.slot] ?? [];
              const errs = rowErrors[key] ?? [];
              const errMap = Object.fromEntries(errs.map((e) => [e.field, e.message]));

              return (
                <div
                  key={key}
                  className={`rounded-xl border p-4 shadow-xs ${
                    item.completed
                      ? 'border-emerald-200 bg-emerald-50/30'
                      : 'border-slate-200 bg-white'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono-num text-[10px] font-bold uppercase text-slate-700">
                          {item.slot}
                        </span>
                        <span className="font-mono-num text-[11px] text-slate-500">
                          {item.shops}
                        </span>
                        {item.completed && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                            <CheckCircle2 className="h-3 w-3" />
                            Verified
                          </span>
                        )}
                      </div>
                      <div className="mt-1 text-sm font-bold text-slate-900">
                        {item.product_name}
                      </div>
                      <div className="mt-0.5 text-[11px] text-amber-800">
                        Missing critical fields:{' '}
                        <span className="font-mono-num font-semibold">
                          {item.missing_fields.join(', ')}
                        </span>
                      </div>
                    </div>
                  </div>

                  {!item.completed && (
                    <div className="mt-4 space-y-3 border-t border-slate-100 pt-3">
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                        {fDefs.map((fd) => {
                          const fieldErr = errMap[fd.key];
                          const isMissing = item.missing_fields.includes(fd.key);
                          return (
                            <div key={fd.key}>
                              <label className="block text-[11px] font-semibold text-slate-700">
                                {fd.label}
                                {isMissing && <span className="ml-1 text-rose-600">*</span>}
                              </label>
                              {fd.type === 'select' ? (
                                <select
                                  value={String(draft.fields[fd.key] ?? '')}
                                  onChange={(e) => updateDraftField(item, fd.key, e.target.value)}
                                  className={`mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs ${
                                    fieldErr ? 'border-rose-400 bg-rose-50' : 'border-slate-300 bg-white'
                                  }`}
                                >
                                  <option value="">Select...</option>
                                  {(fd.options ?? []).map((opt) => (
                                    <option key={opt} value={opt}>
                                      {opt}
                                    </option>
                                  ))}
                                </select>
                              ) : fd.type === 'bool' ? (
                                <label className="mt-2 flex items-center gap-2 text-xs text-slate-700">
                                  <input
                                    type="checkbox"
                                    checked={Boolean(draft.fields[fd.key])}
                                    onChange={(e) => updateDraftField(item, fd.key, e.target.checked)}
                                    className="h-4 w-4 rounded border-slate-300 text-blue-600"
                                  />
                                  Yes
                                </label>
                              ) : (
                                <input
                                  type={fd.type}
                                  step={fd.type === 'number' ? 'any' : undefined}
                                  value={String(draft.fields[fd.key] ?? '')}
                                  placeholder={fd.placeholder}
                                  onChange={(e) => updateDraftField(item, fd.key, e.target.value)}
                                  className={`mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs ${
                                    fieldErr ? 'border-rose-400 bg-rose-50' : 'border-slate-300 bg-white'
                                  }`}
                                />
                              )}
                              {fieldErr && (
                                <div className="mt-0.5 text-[10px] font-medium text-rose-600">
                                  {fieldErr}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                        <div className="sm:col-span-2">
                          <label className="block text-[11px] font-semibold text-slate-700">
                            Manufacturer Source URL <span className="text-rose-600">*</span>
                          </label>
                          <input
                            type="url"
                            value={draft.source_url}
                            onChange={(e) => updateDraft(item, { source_url: e.target.value })}
                            placeholder="https://www.amd.com/..."
                            className={`mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs ${
                              errMap.source_url ? 'border-rose-400 bg-rose-50' : 'border-slate-300 bg-white'
                            }`}
                          />
                          {errMap.source_url && (
                            <div className="mt-0.5 text-[10px] font-medium text-rose-600">
                              {errMap.source_url}
                            </div>
                          )}
                        </div>
                        <div>
                          <label className="block text-[11px] font-semibold text-slate-700">
                            Date Verified (ISO) <span className="text-rose-600">*</span>
                          </label>
                          <input
                            type="text"
                            value={draft.date_verified}
                            onChange={(e) => updateDraft(item, { date_verified: e.target.value })}
                            placeholder="YYYY-MM-DD"
                            className={`mt-1 w-full rounded-lg border px-2.5 py-1.5 font-mono-num text-xs ${
                              errMap.date_verified ? 'border-rose-400 bg-rose-50' : 'border-slate-300 bg-white'
                            }`}
                          />
                          {errMap.date_verified && (
                            <div className="mt-0.5 text-[10px] font-medium text-rose-600">
                              {errMap.date_verified}
                            </div>
                          )}
                        </div>
                      </div>

                      {errMap.fields && (
                        <div className="flex items-center gap-1.5 text-xs font-medium text-rose-600">
                          <AlertCircle className="h-3.5 w-3.5" />
                          {errMap.fields}
                        </div>
                      )}

                      <div className="flex justify-end">
                        <button
                          type="button"
                          disabled={savingRowKey === key}
                          onClick={() => void handleSaveManualItem(item)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                        >
                          <Save className="h-3.5 w-3.5" />
                          {savingRowKey === key ? 'Saving...' : 'Save Verified Specs'}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
