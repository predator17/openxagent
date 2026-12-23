import { useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Brain,
  CheckCircle2,
  Circle,
  Clock,
  Coins,
  DollarSign,
  GitCompare,
  Loader2,
  X,
} from 'lucide-react';
import {
  computeWordDiff,
  formatClockTime,
  formatMicroUsd,
  formatRelativeTime,
  formatUsd,
  humanizeNode,
} from '../api';
import type {
  ActivityLogItem,
  BudgetResponse,
  CampaignDetail,
  DraftHistoryEntry,
  DrawerKind,
  ProviderName,
} from '../types';

interface DrawersProps {
  openDrawer: DrawerKind;
  onClose: () => void;
  campaign: CampaignDetail | null;
  provider?: ProviderName;
  liveThinking?: string;
  liveActivityLog?: ActivityLogItem[];
  budget: BudgetResponse | null;
  loadingBudget: boolean;
  onUpdateGlobalCap?: (globalCapUsd: number) => Promise<void>;
  updatingGlobalCap?: boolean;
}

const PIPELINE_STEPS = [
  { id: 'scout', label: 'X Trend Scan', model: 'Gemini Neon' },
  { id: 'topic', label: '3 Angle Proposals', model: 'Gemini Neon' },
  { id: 'researcher', label: 'Fact & Context Research', model: 'Gemini Neon' },
  { id: 'writer', label: 'X Thread Draft', model: 'Gemini Neon' },
  { id: 'visual', label: 'Visuals & Video', model: 'Nano Banana 3 / Omni 1.2' },
  { id: 'editor', label: 'Editorial Refinement', model: 'Gemini Neon' },
  { id: 'critic', label: 'Quality Scoring', model: 'Gemini Neon' },
  { id: 'safety', label: 'Safety Verification', model: 'Gemini Neon' },
  { id: 'human', label: 'Creator Review', model: 'You' },
  { id: 'publisher', label: 'Post to X', model: 'X API' },
];

function extractHistoryText(entry: DraftHistoryEntry | string): string {
  if (typeof entry === 'string') return entry;
  if (entry.posts && entry.posts.length > 0) return entry.posts.join('\n\n');
  return entry.draft_markdown || '';
}

export function Drawers({
  openDrawer,
  onClose,
  campaign,
  provider = 'openrouter',
  liveThinking = '',
  liveActivityLog = [],
  budget,
  loadingBudget,
  onUpdateGlobalCap,
  updatingGlobalCap = false,
}: DrawersProps) {
  const [pipelineTab, setPipelineTab] = useState<'steps' | 'diff'>('steps');
  const [leftVersion, setLeftVersion] = useState(0);
  const [rightVersion, setRightVersion] = useState(1);
  const [globalCapInput, setGlobalCapInput] = useState<string>(() =>
    String((budget?.global_cap_usd ?? 5).toFixed(2)),
  );

  const history = campaign?.draft_history ?? [];

  useEffect(() => {
    if (typeof budget?.global_cap_usd === 'number' && Number.isFinite(budget.global_cap_usd)) {
      setGlobalCapInput(budget.global_cap_usd.toFixed(2));
    }
  }, [budget?.global_cap_usd]);

  useEffect(() => {
    if (history.length >= 2) {
      setLeftVersion(history.length - 2);
      setRightVersion(history.length - 1);
    } else {
      setLeftVersion(0);
      setRightVersion(0);
    }
  }, [history.length, campaign?.thread_id]);

  useEffect(() => {
    if (!openDrawer) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [openDrawer, onClose]);

  if (!openDrawer) return null;

  const events = campaign?.pipeline_events ?? [];
  const activityLog = (
    liveActivityLog.length > 0 ? liveActivityLog : (campaign?.activity_log ?? [])
  ).filter((item) => item.kind !== 'thinking_delta' && item.kind !== 'token_delta');
  const latestThinking = liveThinking || campaign?.live_thinking || '';

  const completedNodes = new Set(
    events
      .filter((e) => e.type === 'node_end' || e.status === 'done')
      .map((e) => (e.node || '').toLowerCase()),
  );
  if (campaign?.last_completed_node) {
    completedNodes.add(campaign.last_completed_node.toLowerCase());
  }
  const activeNode = (campaign?.active_node || '').toLowerCase();

  const globalSpend = budget?.global_spend_usd ?? 0;
  const globalCap = budget?.global_cap_usd ?? 5;
  const spendPct = globalCap > 0 ? Math.min(100, (globalSpend / globalCap) * 100) : 0;

  const modalityTotals = budget?.by_modality ?? {};
  const textSpend = modalityTotals.text ?? 0;
  const imageSpend = modalityTotals.image ?? 0;
  const videoSpend = modalityTotals.video ?? 0;
  const modalitySum = Math.max(0.00001, textSpend + imageSpend + videoSpend);

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="presentation">
      {/* Subtle Backdrop */}
      <div
        className="fixed inset-0 bg-black/65 backdrop-blur-[2px]"
        onClick={onClose}
        aria-hidden="true"
      />

      {/* Slide-Over Panel */}
      <div
        role="dialog"
        aria-modal="true"
        aria-label={openDrawer === 'pipeline' ? 'Pipeline Inspector' : 'Cost Ledger'}
        data-testid={openDrawer === 'pipeline' ? 'pipeline-drawer' : 'budget-drawer'}
        className="relative z-10 flex h-full w-full max-w-[460px] flex-col border-l border-[#D4AF37]/25 bg-[var(--surface-panel)] shadow-2xl"
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-4">
          <div className="flex items-center gap-2">
            {openDrawer === 'budget' ? (
              <DollarSign className="h-4 w-4 text-[#D4AF37]" />
            ) : (
              <GitCompare className="h-4 w-4 text-[#D4AF37]" />
            )}
            <h2 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
              {openDrawer === 'pipeline' ? 'Pipeline Inspector' : 'Cost Ledger'}
            </h2>
          </div>

          <button
            type="button"
            data-testid="drawer-close-btn"
            onClick={onClose}
            aria-label="Close drawer"
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--surface-card)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* PIPELINE INSPECTOR CONTENT */}
        {openDrawer === 'pipeline' && (
          <div className="flex flex-1 flex-col overflow-hidden">
            {/* Sub-tabs: Steps vs Version Diff */}
            <div className="flex items-center gap-1 border-b border-[var(--border-subtle)] px-5 py-2.5">
              <button
                type="button"
                data-testid="pipeline-tab-steps"
                onClick={() => setPipelineTab('steps')}
                className={`rounded-lg px-3 py-1 text-[12.5px] font-medium transition-colors ${
                  pipelineTab === 'steps'
                    ? 'border border-[#D4AF37]/30 bg-[var(--surface-card)] text-[#E8C96D]'
                    : 'border border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                Steps &amp; Activity
              </button>
              <button
                type="button"
                data-testid="pipeline-tab-diff"
                onClick={() => setPipelineTab('diff')}
                className={`rounded-lg px-3 py-1 text-[12.5px] font-medium transition-colors ${
                  pipelineTab === 'diff'
                    ? 'border border-[#D4AF37]/30 bg-[var(--surface-card)] text-[#E8C96D]'
                    : 'border border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                Version Diff ({history.length})
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              {!campaign ? (
                <p className="text-[13px] text-[var(--text-muted)]">
                  Select or launch an X post to inspect its live progress and revision history.
                </p>
              ) : pipelineTab === 'steps' ? (
                <div className="space-y-5">
                  {campaign.x_search_degraded && (
                    <div className="flex items-center gap-2 rounded-xl border border-[#F59E0B]/35 bg-[#F59E0B]/10 px-3 py-2 text-[12px] text-[#F59E0B]">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                      <span>X live search offline (401) · using model-estimated signals</span>
                    </div>
                  )}

                  {campaign.error && (
                    <div className="flex items-start gap-2.5 rounded-xl border border-[#FB7185]/30 bg-[#FB7185]/10 p-3 text-[12.5px] text-[#FDA4AF]">
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#FB7185]" />
                      <div>
                        <p className="font-medium text-[#FB7185]">Status detail</p>
                        <p className="mt-0.5 opacity-90">{campaign.error}</p>
                      </div>
                    </div>
                  )}

                  {/* Stepper List */}
                  <ol className="space-y-2">
                    {PIPELINE_STEPS.map((step) => {
                      const isActive = campaign.status === 'running' && activeNode === step.id;
                      const isDone =
                        completedNodes.has(step.id) ||
                        (step.id === 'publisher' && campaign.status === 'published') ||
                        (step.id === 'human' &&
                          (campaign.status === 'approved' || campaign.status === 'published')) ||
                        (step.id === 'writer' && Boolean(campaign.x_thread?.posts?.length)) ||
                        (step.id === 'critic' && Boolean(campaign.critic)) ||
                        (step.id === 'safety' && Boolean(campaign.safety)) ||
                        (step.id === 'visual' && (campaign.media?.length ?? 0) > 0);

                      return (
                        <li
                          key={step.id}
                          className={`flex items-center justify-between rounded-xl border px-3.5 py-2.5 text-[13px] ${
                            isActive
                              ? 'border-[#D4AF37]/50 bg-[#D4AF37]/12'
                              : 'border-[var(--border-subtle)] bg-[var(--surface-card)]/60'
                          }`}
                        >
                          <div className="flex items-center gap-2.5">
                            {isActive ? (
                              <Loader2 className="h-4 w-4 animate-spin text-[#D4AF37]" />
                            ) : isDone ? (
                              <CheckCircle2 className="h-4 w-4 text-[#34D399]" />
                            ) : (
                              <Circle className="h-4 w-4 text-[var(--text-muted)]/50" />
                            )}
                            <span
                              className={
                                isActive
                                  ? 'font-medium text-[#E8C96D]'
                                  : isDone
                                    ? 'font-medium text-[var(--text-primary)]'
                                    : 'text-[var(--text-secondary)]'
                              }
                            >
                              {step.label}
                            </span>
                          </div>
                          <span className="text-[11.5px] text-[var(--text-muted)]">
                            {step.model}
                          </span>
                        </li>
                      );
                    })}
                  </ol>

                  {/* Latest Model Thinking Summary (persisted post-run) */}
                  {latestThinking && (
                    <div
                      data-testid="drawer-thinking-summary"
                      className="overflow-hidden rounded-xl border border-[#D4AF37]/25 bg-[#0B0B0F]"
                    >
                      <div className="flex items-center gap-2 border-b border-[var(--border-subtle)] px-3 py-2 text-[11.5px] font-semibold text-[#E8C96D]">
                        <Brain className="h-3.5 w-3.5" />
                        <span>Latest Model Thinking</span>
                      </div>
                      <pre className="max-h-[180px] overflow-y-auto px-3 py-2.5 font-mono text-[11.5px] leading-relaxed whitespace-pre-wrap break-words text-[#E8E4DA]">
                        {latestThinking}
                      </pre>
                    </div>
                  )}

                  {/* Persisted Activity Log */}
                  {activityLog.length > 0 && (
                    <div data-testid="drawer-activity-log">
                      <h3 className="mb-2 flex items-center gap-1.5 text-[11.5px] font-medium tracking-wider text-[var(--text-muted)] uppercase">
                        <Activity className="h-3 w-3 text-[#D4AF37]" />
                        <span>Activity Log ({activityLog.length})</span>
                      </h3>
                      <ul className="space-y-1.5 text-[12px]">
                        {activityLog
                          .slice(-30)
                          .reverse()
                          .map((item, idx) => {
                            const costVal =
                              typeof item.meta?.cost_usd === 'number' && item.meta.cost_usd > 0
                                ? item.meta.cost_usd
                                : null;
                            return (
                              <li
                                key={`${item.timestamp ?? idx}-${idx}`}
                                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)]/70 px-3 py-2"
                              >
                                <div className="flex items-start justify-between gap-2">
                                  <span className="font-medium text-[var(--text-primary)]">
                                    {item.node && (
                                      <span className="mr-1.5 rounded bg-[var(--surface-elevated)] px-1 py-0.5 font-mono text-[10px] text-[#E8C96D]">
                                        {item.node}
                                      </span>
                                    )}
                                    {item.title}
                                  </span>
                                  <span className="shrink-0 font-mono text-[10.5px] text-[var(--text-muted)] tabular-nums">
                                    {formatClockTime(item.timestamp)}
                                  </span>
                                </div>
                                {item.detail && (
                                  <p className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                                    {item.detail}
                                  </p>
                                )}
                                {costVal !== null && (
                                  <span className="mt-1 inline-flex items-center gap-1 font-mono text-[10.5px] text-[#E8C96D] tabular-nums">
                                    <Coins className="h-2.5 w-2.5" />
                                    {formatUsd(costVal, 4)}
                                  </span>
                                )}
                              </li>
                            );
                          })}
                      </ul>
                    </div>
                  )}

                  {/* Recent Pipeline Events Log */}
                  {events.length > 0 && (
                    <div>
                      <h3 className="mb-2 text-[11.5px] font-medium tracking-wider text-[var(--text-muted)] uppercase">
                        Recent Pipeline Transitions
                      </h3>
                      <ul className="space-y-1.5 text-[12px]">
                        {events
                          .slice(-12)
                          .reverse()
                          .map((ev, idx) => (
                            <li
                              key={idx}
                              className="flex items-start justify-between gap-3 rounded-lg bg-[var(--surface-card)]/50 px-3 py-2"
                            >
                              <span className="text-[var(--text-secondary)]">
                                <span className="font-medium text-[var(--text-primary)]">
                                  {humanizeNode(ev.node)}
                                </span>
                                {ev.message ? ` — ${ev.message}` : ''}
                              </span>
                              <span className="shrink-0 text-[11px] text-[var(--text-muted)] tabular-nums">
                                {formatRelativeTime(ev.timestamp)}
                              </span>
                            </li>
                          ))}
                      </ul>
                    </div>
                  )}
                </div>
              ) : (
                /* Word Diff Viewer (v1 <-> v2) */
                <div className="space-y-4">
                  {history.length < 2 ? (
                    <p className="text-[13px] text-[var(--text-muted)]">
                      Run an AI Polish or edit pass to compare version changes word-by-word.
                    </p>
                  ) : (
                    <>
                      <div className="flex items-center gap-2 text-[12px]">
                        <select
                          value={leftVersion}
                          onChange={(e) => setLeftVersion(Number(e.target.value))}
                          aria-label="Compare base version"
                          className="flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1.5 text-[var(--text-primary)]"
                        >
                          {history.map((h, i) => (
                            <option key={i} value={i}>
                              v{i + 1}
                              {typeof h !== 'string' && (h.source || h.label)
                                ? ` (${h.source || h.label})`
                                : ''}
                            </option>
                          ))}
                        </select>
                        <span className="text-[var(--text-muted)]">↔</span>
                        <select
                          value={rightVersion}
                          onChange={(e) => setRightVersion(Number(e.target.value))}
                          aria-label="Compare target version"
                          className="flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1.5 text-[var(--text-primary)]"
                        >
                          {history.map((h, i) => (
                            <option key={i} value={i}>
                              v{i + 1}
                              {typeof h !== 'string' && (h.source || h.label)
                                ? ` (${h.source || h.label})`
                                : ''}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div
                        data-testid="version-diff-output"
                        className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4 text-[13.5px] leading-relaxed whitespace-pre-wrap"
                      >
                        {computeWordDiff(
                          extractHistoryText(history[leftVersion] ?? ''),
                          extractHistoryText(history[rightVersion] ?? ''),
                        ).map((tok, i) => {
                          if (tok.kind === 'added') {
                            return (
                              <ins
                                key={i}
                                className="rounded bg-[#34D399]/20 px-0.5 text-[#34D399] no-underline"
                              >
                                {tok.text}
                              </ins>
                            );
                          }
                          if (tok.kind === 'removed') {
                            return (
                              <del
                                key={i}
                                className="rounded bg-[#FB7185]/20 px-0.5 text-[#FDA4AF] line-through"
                              >
                                {tok.text}
                              </del>
                            );
                          }
                          return <span key={i}>{tok.text}</span>;
                        })}
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {/* COST LEDGER CONTENT */}
        {openDrawer === 'budget' && (
          <div className="flex-1 space-y-5 overflow-y-auto p-5">
            {loadingBudget && !budget ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-5 w-5 animate-spin text-[#D4AF37]" />
              </div>
            ) : (
              <>
                {/* Global Budget Gauge */}
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4">
                  <div className="flex items-baseline justify-between">
                    <span className="text-[12px] font-medium text-[var(--text-secondary)]">
                      {provider === 'gemini' ? 'Global Gemini Spend' : 'Global OpenRouter Spend'}
                    </span>
                    <span className="text-[11.5px] text-[var(--text-muted)] tabular-nums">
                      {spendPct.toFixed(1)}% of cap
                    </span>
                  </div>
                  <div className="mt-1 flex items-baseline gap-1.5 tabular-nums">
                    <span className="text-[24px] font-semibold text-[var(--text-primary)]">
                      {formatUsd(globalSpend, 4)}
                    </span>
                    <span className="text-[13px] text-[var(--text-muted)]">
                      / {formatUsd(globalCap, 2)} cap
                    </span>
                  </div>
                  <div className="mt-3 h-2 overflow-hidden rounded-full bg-[var(--surface-panel)]">
                    <div
                      className={`h-full rounded-full transition-all ${
                        spendPct >= 100
                          ? 'bg-[#FB7185]'
                          : spendPct >= 80
                            ? 'bg-[#F59E0B]'
                            : 'bg-[#D4AF37]'
                      }`}
                      style={{ width: `${spendPct}%` }}
                    />
                  </div>

                  {/* Inline Update Global Cap ($) Form */}
                  {onUpdateGlobalCap && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        const parsed = Number.parseFloat(globalCapInput);
                        if (Number.isFinite(parsed) && parsed > 0 && parsed <= 500) {
                          void onUpdateGlobalCap(parsed);
                        }
                      }}
                      className="mt-4 flex items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-3"
                    >
                      <label
                        htmlFor="budget-global-cap-input"
                        className="text-[11.5px] font-medium text-[var(--text-secondary)]"
                      >
                        Update Global Cap ($)
                      </label>
                      <div className="flex items-center gap-2">
                        <input
                          id="budget-global-cap-input"
                          type="number"
                          min={0.5}
                          max={500}
                          step={0.5}
                          value={globalCapInput}
                          data-testid="budget-global-cap-input"
                          onChange={(e) => setGlobalCapInput(e.target.value)}
                          className="w-24 rounded-lg border border-[var(--border-strong)] bg-[var(--surface-panel)] px-2.5 py-1 text-right font-mono text-[12px] text-[var(--text-primary)] tabular-nums focus:border-[#D4AF37]/60 focus:outline-none"
                        />
                        <button
                          type="submit"
                          disabled={updatingGlobalCap}
                          data-testid="budget-global-cap-save"
                          className="inline-flex items-center gap-1 rounded-full bg-[#D4AF37] px-3 py-1 text-[11.5px] font-semibold text-[#09090B] transition-colors hover:bg-[#E5C458] disabled:opacity-50"
                        >
                          {updatingGlobalCap ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <span>Save</span>
                          )}
                        </button>
                      </div>
                    </form>
                  )}
                </div>

                {/* Modality Breakdown Bar */}
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)]/70 p-4">
                  <h3 className="text-[12px] font-medium text-[var(--text-secondary)]">
                    Spend by Modality
                  </h3>
                  <div className="mt-2.5 flex h-2 overflow-hidden rounded-full bg-[var(--surface-panel)]">
                    <div
                      className="bg-[#D4AF37]"
                      style={{ width: `${(textSpend / modalitySum) * 100}%` }}
                      title={`Text: ${formatMicroUsd(textSpend)}`}
                    />
                    <div
                      className="bg-[#E8C96D]"
                      style={{ width: `${(imageSpend / modalitySum) * 100}%` }}
                      title={`Images: ${formatMicroUsd(imageSpend)}`}
                    />
                    <div
                      className="bg-[#34D399]"
                      style={{ width: `${(videoSpend / modalitySum) * 100}%` }}
                      title={`Video: ${formatMicroUsd(videoSpend)}`}
                    />
                  </div>
                  <div className="mt-3 grid grid-cols-3 gap-2 text-[12px] tabular-nums">
                    <div>
                      <span className="flex items-center gap-1.5 text-[var(--text-muted)]">
                        <span className="h-2 w-2 rounded-full bg-[#D4AF37]" /> Text
                      </span>
                      <p className="mt-0.5 font-medium text-[var(--text-primary)]">
                        {formatMicroUsd(textSpend)}
                      </p>
                    </div>
                    <div>
                      <span className="flex items-center gap-1.5 text-[var(--text-muted)]">
                        <span className="h-2 w-2 rounded-full bg-[#E8C96D]" /> Images
                      </span>
                      <p className="mt-0.5 font-medium text-[var(--text-primary)]">
                        {formatMicroUsd(imageSpend)}
                      </p>
                    </div>
                    <div>
                      <span className="flex items-center gap-1.5 text-[var(--text-muted)]">
                        <span className="h-2 w-2 rounded-full bg-[#34D399]" /> Video
                      </span>
                      <p className="mt-0.5 font-medium text-[var(--text-primary)]">
                        {formatMicroUsd(videoSpend)}
                      </p>
                    </div>
                  </div>
                </div>

                {/* 4-Decimal Call Table */}
                <div>
                  <h3 className="mb-2.5 text-[11.5px] font-medium tracking-wider text-[var(--text-muted)] uppercase">
                    Recent API Calls
                  </h3>
                  {!budget?.calls || budget.calls.length === 0 ? (
                    <p className="rounded-xl border border-[var(--border-subtle)] p-4 text-center text-[12.5px] text-[var(--text-muted)]">
                      No billable API calls recorded yet.
                    </p>
                  ) : (
                    <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)]">
                      <table className="w-full text-left text-[12px]">
                        <thead className="border-b border-[var(--border-subtle)] bg-[var(--surface-card)] text-[11px] text-[var(--text-muted)]">
                          <tr>
                            <th className="px-3 py-2 font-medium">Step</th>
                            <th className="px-3 py-2 font-medium">Model</th>
                            <th className="px-3 py-2 text-right font-medium">Cost</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--border-subtle)]">
                          {budget.calls.slice(0, 40).map((call, idx) => (
                            <tr key={call.id ?? idx} className="hover:bg-[var(--surface-card)]/60">
                              <td className="px-3 py-2">
                                <p className="font-medium text-[var(--text-primary)]">
                                  {humanizeNode(call.agent)}
                                </p>
                                <p className="flex items-center gap-1 text-[10.5px] text-[var(--text-muted)]">
                                  <Clock className="h-2.5 w-2.5" />
                                  {formatRelativeTime(call.created_at || call.timestamp)}
                                </p>
                              </td>
                              <td className="max-w-[160px] truncate px-3 py-2 font-mono text-[11px] text-[var(--text-secondary)]">
                                {(call.model || 'gemini-4-neon').replace(/^google\//, '')}
                              </td>
                              <td className="px-3 py-2 text-right font-mono font-medium text-[#E8C96D] tabular-nums">
                                {formatUsd(call.cost_usd, 4)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
