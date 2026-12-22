import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  ExternalLink,
  Link2,
  Loader2,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  UserCheck,
  X,
  XCircle,
} from 'lucide-react';
import { copyTextToClipboard } from '../api';
import type { CampaignDetail, ReviewDecision, ToastNotice, XConnectionStatus } from '../types';

const POLISH_PILLS = [
  'Sharpen hook',
  'Make punchier',
  'Lead with data',
  'Trim fluff',
] as const;

interface CompanionRailProps {
  campaign: CampaignDetail;
  posts: string[];
  polishTargetIndex: number | null;
  onClearPolishTarget: () => void;
  polishing: boolean;
  onPolish: (instruction: string, tweetIndex: number | null) => Promise<void>;
  dryRun: boolean;
  onToggleDryRun: (v: boolean) => void;
  reviewing: boolean;
  onSubmitReview: (decision: ReviewDecision, feedback?: string) => Promise<void>;
  publishing: boolean;
  onPublishClick: () => void;
  onOpenLivePublish: () => void;
  xStatus: XConnectionStatus | null;
  onOpenXConnect: () => void;
  onNotify?: (kind: ToastNotice['kind'], message: string) => void;
}

function formatDimensionName(dim: string): string {
  return dim.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function CompanionRail({
  campaign,
  posts,
  polishTargetIndex,
  onClearPolishTarget,
  polishing,
  onPolish,
  dryRun,
  onToggleDryRun,
  reviewing,
  onSubmitReview,
  publishing,
  onPublishClick,
  onOpenLivePublish,
  xStatus,
  onOpenXConnect,
  onNotify,
}: CompanionRailProps) {
  const [rubricOpen, setRubricOpen] = useState(false);
  const [instruction, setInstruction] = useState('');
  const [revisionOpen, setRevisionOpen] = useState(false);
  const [revisionFeedback, setRevisionFeedback] = useState('');
  const [pendingDecision, setPendingDecision] = useState<ReviewDecision | null>(null);
  const [copiedThread, setCopiedThread] = useState(false);

  useEffect(() => {
    setRevisionOpen(false);
    setRevisionFeedback('');
    setPendingDecision(null);
    setCopiedThread(false);
  }, [campaign.thread_id]);

  const critic = campaign.critic;
  const safety = campaign.safety;
  const receipt = campaign.publish_receipt;

  const score = critic ? Math.round(critic.overall_score) : null;
  const scoreColor =
    score === null
      ? '#6E6A61'
      : score >= 85
        ? '#34D399'
        : score >= 70
          ? '#F59E0B'
          : '#FB7185';

  const ringRadius = 22;
  const ringCircumference = 2 * Math.PI * ringRadius;
  const ringOffset =
    score === null
      ? ringCircumference
      : ringCircumference * (1 - Math.min(100, Math.max(0, score)) / 100);

  const overLimitCount = posts.filter((p) => p.length > 280).length;
  const safetyBlocked = safety?.recommended_action === 'block';
  const safetyPassed = Boolean(safety?.passed);
  const isHumanApproved = Boolean(campaign.human_approved);
  const isReadyToPublish = Boolean(isHumanApproved && safetyPassed);
  const canAutoApproveOnPublish = Boolean(
    campaign.status === 'awaiting_review' && safetyPassed,
  );
  const canPublish =
    posts.length > 0 &&
    overLimitCount === 0 &&
    !safetyBlocked &&
    !publishing &&
    !reviewing &&
    campaign.status !== 'running' &&
    (isReadyToPublish || canAutoApproveOnPublish);
  const showHumanReviewCard =
    posts.length > 0 &&
    campaign.status !== 'running' &&
    campaign.status !== 'awaiting_topic';
  const showPublishGateHint =
    !canPublish &&
    !publishing &&
    !reviewing &&
    posts.length > 0 &&
    !safetyBlocked &&
    overLimitCount === 0 &&
    campaign.status !== 'running';

  const handleReviewAction = async (decision: ReviewDecision, feedback?: string) => {
    if (reviewing || publishing) return;
    setPendingDecision(decision);
    try {
      await onSubmitReview(decision, feedback);
      if (decision === 'revise') {
        setRevisionOpen(false);
        setRevisionFeedback('');
      }
    } finally {
      setPendingDecision(null);
    }
  };

  const handleRevisionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await handleReviewAction('revise', revisionFeedback.trim() || undefined);
  };

  const handlePolishSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!instruction.trim() || polishing) return;
    const text = instruction.trim();
    setInstruction('');
    await onPolish(text, polishTargetIndex);
  };

  const handleCopyThread = async () => {
    if (posts.length === 0) return;
    const formatted =
      posts.length === 1
        ? posts[0] || ''
        : posts.map((text, idx) => `${idx + 1}/${posts.length}\n${text}`).join('\n\n');
    const ok = await copyTextToClipboard(formatted);
    if (ok) {
      setCopiedThread(true);
      window.setTimeout(() => setCopiedThread(false), 2200);
      onNotify?.(
        'success',
        posts.length > 1
          ? `Copied ${posts.length}-tweet thread to clipboard`
          : 'Copied post to clipboard',
      );
    } else {
      onNotify?.('error', 'Could not copy thread to clipboard');
    }
  };

  const xHandle = xStatus?.username ? `@${xStatus.username.replace(/^@/, '')}` : null;
  const xIntentHref = `https://x.com/intent/post?text=${encodeURIComponent(posts[0] || '')}`;
  const isPublished =
    campaign.status === 'published' ||
    (receipt?.status === 'published' && !receipt.dry_run);
  const widgetStatusBadge = isPublished
    ? {
        label: 'Published',
        cls: 'border-[#34D399]/35 bg-[#34D399]/12 text-[#34D399]',
      }
    : safetyBlocked
      ? {
          label: 'Blocked',
          cls: 'border-[#FB7185]/35 bg-[#FB7185]/12 text-[#FB7185]',
        }
      : dryRun
        ? {
            label: 'Dry-Run Mode',
            cls: 'border-[#F59E0B]/35 bg-[#F59E0B]/12 text-[#F59E0B]',
          }
        : xStatus?.connected && canPublish
          ? {
              label: 'Live Ready',
              cls: 'border-[#34D399]/35 bg-[#34D399]/12 text-[#34D399]',
            }
          : xStatus?.connected
            ? {
                label: 'Approval Needed',
                cls: 'border-[#D4AF37]/35 bg-[#D4AF37]/12 text-[#E8C96D]',
              }
            : {
                label: 'Live Mode',
                cls: 'border-[#D4AF37]/35 bg-[#D4AF37]/12 text-[#E8C96D]',
              };

  return (
    <aside
      aria-label="Quality and publish tools"
      className="flex w-full shrink-0 flex-col justify-between border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] lg:h-full lg:w-[320px] lg:overflow-hidden lg:border-t-0 lg:border-l"
    >
      <div className="space-y-4 p-4 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
        {/* 1. Single Circular Quality Score Ring + Safety Pill */}
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4">
          <div className="flex items-center gap-3.5">
            <div className="relative flex h-14 w-14 shrink-0 items-center justify-center">
              <svg className="h-14 w-14 -rotate-90" viewBox="0 0 56 56" aria-hidden="true">
                <circle
                  cx="28"
                  cy="28"
                  r={ringRadius}
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="4"
                  className="text-[var(--border-strong)]"
                />
                <circle
                  cx="28"
                  cy="28"
                  r={ringRadius}
                  fill="none"
                  stroke={scoreColor}
                  strokeWidth="4"
                  strokeDasharray={ringCircumference}
                  strokeDashoffset={ringOffset}
                  strokeLinecap="round"
                />
              </svg>
              <span
                className="absolute text-[15px] font-semibold text-[var(--text-primary)] tabular-nums"
                data-testid="quality-score-value"
              >
                {score === null ? '—' : score}
              </span>
            </div>

            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                  Quality Score
                </span>
                {typeof critic?.delta_vs_previous === 'number' && critic.delta_vs_previous !== 0 && (
                  <span
                    className={`text-[11.5px] font-medium tabular-nums ${
                      critic.delta_vs_previous > 0 ? 'text-[#34D399]' : 'text-[#FB7185]'
                    }`}
                  >
                    {critic.delta_vs_previous > 0 ? '+' : ''}
                    {critic.delta_vs_previous.toFixed(0)}
                  </span>
                )}
              </div>

              <div className="mt-1.5 flex flex-wrap items-center gap-1.5" data-testid="safety-badge">
                {safety ? (
                  safety.recommended_action === 'block' ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#FB7185]/15 px-2 py-0.5 text-[11px] font-medium text-[#FB7185]">
                      <ShieldAlert className="h-3 w-3" />
                      Blocked by safety
                    </span>
                  ) : safety.recommended_action === 'revise' ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#F59E0B]/15 px-2 py-0.5 text-[11px] font-medium text-[#F59E0B]">
                      <AlertTriangle className="h-3 w-3" />
                      Safety note
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#34D399]/12 px-2 py-0.5 text-[11px] font-medium text-[#34D399]">
                      <ShieldCheck className="h-3 w-3" />
                      Safe to post
                    </span>
                  )
                ) : (
                  <span className="text-[12px] text-[var(--text-muted)]">
                    {campaign.status === 'running' ? 'Scoring draft…' : 'Not scored yet'}
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Collapsible Rubric & Suggestions */}
          {(critic || (safety?.flags && safety.flags.length > 0)) && (
            <div className="mt-3 border-t border-[var(--border-subtle)] pt-2.5">
              <button
                type="button"
                data-testid="rubric-toggle-btn"
                onClick={() => setRubricOpen((v) => !v)}
                aria-expanded={rubricOpen}
                className="flex w-full items-center justify-between text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                <span>Score breakdown &amp; notes</span>
                {rubricOpen ? (
                  <ChevronUp className="h-3.5 w-3.5" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </button>

              {rubricOpen && (
                <div className="mt-3 space-y-3" data-testid="rubric-breakdown">
                  {/* Rubric Bars */}
                  {critic?.rubric && critic.rubric.length > 0 && (
                    <div className="space-y-2">
                      {critic.rubric.map((item) => (
                        <div key={item.dimension}>
                          <div className="flex items-center justify-between text-[11.5px]">
                            <span className="text-[var(--text-secondary)]">
                              {formatDimensionName(item.dimension)}
                            </span>
                            <span className="font-medium text-[var(--text-primary)] tabular-nums">
                              {Math.round(item.score)}
                            </span>
                          </div>
                          <div className="mt-1 h-1 overflow-hidden rounded-full bg-[var(--surface-panel)]">
                            <div
                              className={`h-full rounded-full ${
                                item.score >= 85
                                  ? 'bg-[#34D399]'
                                  : item.score >= 70
                                    ? 'bg-[#F59E0B]'
                                    : 'bg-[#FB7185]'
                              }`}
                              style={{ width: `${Math.min(100, Math.max(0, item.score))}%` }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Clickable Revise Suggestions */}
                  {critic?.revise_suggestions && critic.revise_suggestions.length > 0 && (
                    <div className="space-y-1.5 border-t border-[var(--border-subtle)] pt-2.5">
                      <p className="text-[11px] font-medium tracking-wider text-[var(--text-muted)] uppercase">
                        Suggestions
                      </p>
                      {critic.revise_suggestions.slice(0, 3).map((sug, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => setInstruction(sug)}
                          className="block w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1.5 text-left text-[11.5px] leading-snug text-[var(--text-secondary)] hover:border-[#D4AF37]/40 hover:text-[var(--text-primary)]"
                        >
                          {sug}
                        </button>
                      ))}
                    </div>
                  )}

                  {/* Safety Flags */}
                  {safety?.flags && safety.flags.length > 0 && (
                    <div className="space-y-1.5 border-t border-[var(--border-subtle)] pt-2.5">
                      <p className="text-[11px] font-medium tracking-wider text-[#FB7185] uppercase">
                        Safety Flags
                      </p>
                      {safety.flags.map((flag, idx) => (
                        <div
                          key={idx}
                          className="rounded-lg border border-[#FB7185]/25 bg-[#FB7185]/10 p-2 text-[11.5px] text-[#FDA4AF]"
                        >
                          <span className="font-semibold capitalize">{flag.category}:</span>{' '}
                          {flag.description}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </section>

        {/* 2. One-Click AI Polish Card */}
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]">
              <Sparkles className="h-3.5 w-3.5 text-[#D4AF37]" />
              <span>AI Polish</span>
            </div>

            {polishTargetIndex !== null && (
              <span
                data-testid="polish-target-pill"
                className="inline-flex items-center gap-1 rounded-full border border-[#D4AF37]/30 bg-[#D4AF37]/12 px-2 py-0.5 text-[11px] font-medium text-[#E8C96D]"
              >
                <span>Tweet #{polishTargetIndex + 1}</span>
                <button
                  type="button"
                  onClick={onClearPolishTarget}
                  aria-label="Polish whole thread instead"
                  className="hover:opacity-75"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            )}
          </div>

          {/* 4 One-Click Polish Pills */}
          <div className="flex flex-wrap gap-1.5">
            {POLISH_PILLS.map((pill) => (
              <button
                key={pill}
                type="button"
                data-testid={`polish-pill-${pill.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`}
                disabled={polishing || posts.length === 0}
                onClick={() => void onPolish(pill, polishTargetIndex)}
                className="rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[#D4AF37]/40 hover:text-[#E8C96D] disabled:opacity-45"
              >
                {pill}
              </button>
            ))}
          </div>

          {/* Custom Polish Instruction Input */}
          <form onSubmit={(e) => void handlePolishSubmit(e)} className="mt-3">
            <div className="flex items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1.5 focus-within:border-[#D4AF37]/55">
              <input
                type="text"
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
                data-testid="polish-instruction-input"
                placeholder={
                  polishTargetIndex !== null
                    ? `Rewrite tweet #${polishTargetIndex + 1}…`
                    : 'Tell Gemini Neon how to improve…'
                }
                disabled={polishing || posts.length === 0}
                className="min-w-0 flex-1 bg-transparent text-[12.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
              />
              <button
                type="submit"
                disabled={polishing || !instruction.trim() || posts.length === 0}
                data-testid="polish-submit-btn"
                className="inline-flex h-7 items-center justify-center rounded-lg border border-[#D4AF37]/30 bg-[var(--surface-card)] px-2.5 text-[12px] font-medium text-[#E8C96D] hover:bg-[#D4AF37]/15 disabled:opacity-40"
              >
                {polishing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Apply'}
              </button>
            </div>
          </form>
        </section>

        {/* 3. Explicit Human Review & Approval Card (right above Publish to X) */}
        {showHumanReviewCard && (
          <section
            data-testid="human-review-card"
            className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]">
                <UserCheck className="h-3.5 w-3.5 shrink-0 text-[#D4AF37]" aria-hidden="true" />
                <span className="truncate">Human Review &amp; Approval</span>
              </div>

              {safetyBlocked ? (
                <span className="shrink-0 rounded-full border border-[#FB7185]/35 bg-[#FB7185]/12 px-2 py-0.5 text-[10.5px] font-semibold text-[#FB7185]">
                  Blocked
                </span>
              ) : isHumanApproved ? (
                <span className="shrink-0 rounded-full border border-[#34D399]/35 bg-[#34D399]/12 px-2 py-0.5 text-[10.5px] font-semibold text-[#34D399]">
                  Approved
                </span>
              ) : (
                <span className="shrink-0 rounded-full border border-[#D4AF37]/35 bg-[#D4AF37]/12 px-2 py-0.5 text-[10.5px] font-semibold text-[#E8C96D]">
                  Approval Required
                </span>
              )}
            </div>

            {/* 2-Gate Readiness Row */}
            <div data-testid="publish-gates" className="mt-3 grid grid-cols-2 gap-1.5">
              {/* Gate 1: Safety */}
              <div
                className={`rounded-xl border px-2 py-1.5 ${
                  safetyPassed
                    ? 'border-[#34D399]/30 bg-[#34D399]/8'
                    : safetyBlocked
                      ? 'border-[#FB7185]/30 bg-[#FB7185]/10'
                      : 'border-[#F59E0B]/30 bg-[#F59E0B]/8'
                }`}
              >
                <div
                  className={`flex items-center gap-1 text-[11px] font-semibold ${
                    safetyPassed
                      ? 'text-[#34D399]'
                      : safetyBlocked
                        ? 'text-[#FB7185]'
                        : 'text-[#F59E0B]'
                  }`}
                >
                  {safetyPassed ? (
                    <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden="true" />
                  ) : safetyBlocked ? (
                    <ShieldAlert className="h-3 w-3 shrink-0" aria-hidden="true" />
                  ) : (
                    <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
                  )}
                  <span>
                    {safetyPassed
                      ? 'Safety: Passed'
                      : safetyBlocked
                        ? 'Safety: Blocked'
                        : 'Safety: Pending'}
                  </span>
                </div>
                {!safetyPassed && !safetyBlocked && (
                  <p className="mt-0.5 text-[10px] leading-tight text-[var(--text-secondary)]">
                    Runs automatically on Approve
                  </p>
                )}
              </div>

              {/* Gate 2: Human Approval */}
              <div
                className={`flex items-center rounded-xl border px-2 py-1.5 ${
                  isHumanApproved
                    ? 'border-[#34D399]/30 bg-[#34D399]/8'
                    : 'border-[#D4AF37]/30 bg-[#D4AF37]/8'
                }`}
              >
                {isHumanApproved ? (
                  <span
                    data-testid="human-approved-badge"
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#34D399]"
                  >
                    <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span>Approved ✓</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#E8C96D]">
                    <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span>Needs Approval</span>
                  </span>
                )}
              </div>
            </div>

            {/* Approve + Optional Revise/Reject Controls */}
            {!isHumanApproved && !safetyBlocked && (
              <div className="mt-3 space-y-2">
                <button
                  type="button"
                  data-testid="approve-draft-btn"
                  disabled={reviewing || publishing || overLimitCount > 0}
                  onClick={() => void handleReviewAction('approve')}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-[#34D399]/45 bg-[#34D399]/14 px-3.5 py-2 text-[12.5px] font-semibold text-[#34D399] transition-all duration-150 hover:border-[#34D399]/75 hover:bg-[#34D399]/22 disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {reviewing && pendingDecision !== 'revise' && pendingDecision !== 'reject' ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      <span>Verifying safety &amp; approving…</span>
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>
                        {safetyPassed ? 'Approve Draft' : 'Run Safety & Approve Draft'}
                      </span>
                    </>
                  )}
                </button>

                {campaign.status === 'awaiting_review' && (
                  <>
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        data-testid="request-revision-btn"
                        disabled={reviewing || publishing}
                        aria-expanded={revisionOpen}
                        onClick={() => setRevisionOpen((v) => !v)}
                        className={`inline-flex items-center justify-center gap-1 rounded-xl border px-2.5 py-1.5 text-[11.5px] font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45 ${
                          revisionOpen
                            ? 'border-[#D4AF37]/50 bg-[#D4AF37]/14 text-[#E8C96D]'
                            : 'border-[var(--border-strong)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:border-[#D4AF37]/40 hover:text-[#E8C96D]'
                        }`}
                      >
                        <RotateCcw className="h-3 w-3" aria-hidden="true" />
                        <span>Request Revision</span>
                      </button>

                      <button
                        type="button"
                        data-testid="reject-draft-btn"
                        disabled={reviewing || publishing}
                        onClick={() => void handleReviewAction('reject')}
                        className="inline-flex items-center justify-center gap-1 rounded-xl border border-[#FB7185]/30 bg-transparent px-2.5 py-1.5 text-[11.5px] font-medium text-[#FB7185] transition-colors duration-150 hover:border-[#FB7185]/55 hover:bg-[#FB7185]/10 disabled:cursor-not-allowed disabled:opacity-45"
                      >
                        {reviewing && pendingDecision === 'reject' ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <XCircle className="h-3 w-3" aria-hidden="true" />
                        )}
                        <span>Reject</span>
                      </button>
                    </div>

                    {revisionOpen && (
                      <form
                        onSubmit={(e) => void handleRevisionSubmit(e)}
                        className="space-y-2 rounded-xl border border-[#D4AF37]/25 bg-[var(--surface-panel)] p-2.5"
                      >
                        <input
                          type="text"
                          value={revisionFeedback}
                          onChange={(e) => setRevisionFeedback(e.target.value)}
                          data-testid="revision-feedback-input"
                          placeholder="Feedback for Editor (e.g. sharper hook)…"
                          disabled={reviewing}
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#D4AF37]/55 focus:outline-none"
                        />
                        <button
                          type="submit"
                          data-testid="revision-submit-btn"
                          disabled={reviewing || publishing}
                          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#D4AF37]/40 bg-[#D4AF37]/15 px-3 py-1.5 text-[12px] font-semibold text-[#E8C96D] transition-colors hover:bg-[#D4AF37]/25 disabled:cursor-not-allowed disabled:opacity-45"
                        >
                          {reviewing && pendingDecision === 'revise' ? (
                            <>
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              <span>Sending…</span>
                            </>
                          ) : (
                            <span>Send to Editor</span>
                          )}
                        </button>
                      </form>
                    )}
                  </>
                )}
              </div>
            )}
          </section>
        )}
      </div>

      {/* 4. Dedicated Publish to X Widget (Pinned at bottom on desktop, unclipped on < lg) */}
      <section
        data-testid="publish-x-widget"
        aria-label="Publish to X"
        className="border-t border-[#D4AF37]/25 bg-[linear-gradient(180deg,rgba(212,175,55,0.06)_0%,rgba(14,14,19,0.98)_32%)] p-3.5 sm:p-4"
      >
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]">
            <span
              className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-[#D4AF37]/40 bg-[#15151B] text-[11px] font-bold text-[#E8C96D]"
              aria-hidden="true"
            >
              𝕏
            </span>
            <span className="truncate">Publish to X</span>
          </div>
          <span
            data-testid="publish-x-widget-status"
            className={`shrink-0 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${widgetStatusBadge.cls}`}
          >
            {widgetStatusBadge.label}
          </span>
        </div>

        {/* Compact X Account Readiness Bar */}
        <div data-testid="x-account-bar" className="mb-2.5">
          {xStatus?.connected ? (
            <button
              type="button"
              data-testid="x-connected-btn"
              onClick={onOpenXConnect}
              className="flex w-full items-center justify-between gap-2 rounded-xl border border-[#34D399]/30 bg-[#34D399]/10 px-3 py-2 text-left text-[12px] font-medium text-[#34D399] transition-colors hover:border-[#34D399]/55 hover:bg-[#34D399]/16"
            >
              <span className="flex min-w-0 items-center gap-1.5">
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#34D399]" aria-hidden="true" />
                <span className="truncate">
                  {xHandle ? `${xHandle} · Live X Ready` : 'X API Ready'}
                </span>
              </span>
              <span className="shrink-0 text-[10.5px] opacity-80">Manage</span>
            </button>
          ) : (
            <button
              type="button"
              data-testid="connect-x-btn"
              onClick={onOpenXConnect}
              className="flex w-full items-center justify-between gap-2 rounded-xl border border-[#D4AF37]/35 bg-[#D4AF37]/10 px-3 py-2 text-left text-[12px] font-medium text-[#E8C96D] transition-colors hover:border-[#D4AF37]/65 hover:bg-[#D4AF37]/18"
            >
              <span className="flex min-w-0 items-center gap-1.5">
                <Link2 className="h-3.5 w-3.5 shrink-0 text-[#D4AF37]" aria-hidden="true" />
                <span className="truncate">Connect X Account</span>
              </span>
              <span className="shrink-0 text-[10.5px] text-[var(--text-secondary)]">Setup</span>
            </button>
          )}
        </div>

        {/* Validation Pre-Check */}
        {overLimitCount > 0 && (
          <p className="mb-2.5 text-[12px] text-[#FB7185]">
            {overLimitCount} tweet{overLimitCount > 1 ? 's exceed' : ' exceeds'} the 280-character X
            limit.
          </p>
        )}

        {/* Honest Publish Gate Hint */}
        {showPublishGateHint && (
          <p
            data-testid="publish-gate-hint"
            className="mb-2.5 rounded-xl border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-2.5 py-2 text-[11.5px] leading-snug text-[#E8C96D]"
          >
            Approve draft above (runs safety check) or resume pipeline to unlock publishing to X.
          </p>
        )}

        {/* Dry-Run Toggle */}
        <div className="mb-2.5 flex items-center justify-between">
          <div>
            <span className="text-[12.5px] font-medium text-[var(--text-primary)]">
              Dry-Run Check
            </span>
            <p className="text-[11px] text-[var(--text-muted)]">
              {dryRun ? 'Validate safely without posting' : 'Will post live to your X account'}
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={dryRun}
            aria-label="Toggle Dry-Run Check"
            data-testid="dry-run-toggle"
            onClick={() => onToggleDryRun(!dryRun)}
            className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full transition-colors duration-150 ${
              dryRun ? 'bg-[#34D399]/80' : 'bg-[#D4AF37]'
            }`}
          >
            <span
              className={`inline-block h-3.5 w-3.5 transform rounded-full bg-[#09090B] transition-transform duration-150 ${
                dryRun ? 'translate-x-4.5' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {/* Primary Brushed-Gold Publish CTA (Never Auto-Focused) */}
        <button
          type="button"
          disabled={!canPublish}
          onClick={onPublishClick}
          data-testid="publish-x-btn"
          className="inline-flex w-full items-center justify-center gap-2 rounded-full bg-[#D4AF37] px-4 py-2.5 text-[13.5px] font-semibold text-[#09090B] transition-all duration-150 hover:bg-[#E5C458] disabled:cursor-not-allowed disabled:opacity-45"
        >
          {publishing ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>{dryRun ? 'Verifying…' : 'Posting to X…'}</span>
            </>
          ) : (
            <>
              <Send className="h-3.5 w-3.5" />
              <span>
                {dryRun
                  ? 'Verify X Dry-Run'
                  : posts.length > 1
                    ? 'Post Thread to X'
                    : 'Post to X'}
              </span>
            </>
          )}
        </button>

        {/* Direct Live Publish CTA — always visible when Dry-Run Check is ON so live posting is never hidden */}
        {dryRun && canPublish && (
          <button
            type="button"
            disabled={publishing}
            onClick={onOpenLivePublish}
            data-testid="publish-live-direct-btn"
            className="mt-2 inline-flex w-full items-center justify-center gap-1.5 rounded-full border border-[#D4AF37]/55 bg-[#D4AF37]/12 px-4 py-2 text-[12.5px] font-semibold text-[#E8C96D] transition-all duration-150 hover:border-[#D4AF37]/85 hover:bg-[#D4AF37]/22 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Send className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">
              {xHandle ? `Publish Live to ${xHandle}` : 'Publish Live to X'}
            </span>
          </button>
        )}

        {/* Zero-API Manual X Composer Row ($0 API Fallback) */}
        {posts.length > 0 && (
          <div data-testid="manual-x-actions" className="mt-2.5 grid grid-cols-2 gap-1.5">
            <a
              href={xIntentHref}
              target="_blank"
              rel="noopener noreferrer"
              data-testid="open-x-composer-btn"
              title="Open Tweet #1 pre-filled in X Web Composer ($0 API cost)"
              className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[var(--surface-card)] px-2.5 py-1.5 text-[11.5px] font-medium text-[var(--text-primary)] transition-colors hover:border-[#D4AF37]/45 hover:text-[#E8C96D]"
            >
              <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
              <span>Open in X</span>
            </a>

            <button
              type="button"
              data-testid="copy-thread-btn"
              onClick={() => void handleCopyThread()}
              className={`inline-flex items-center justify-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-[11.5px] font-medium transition-colors ${
                copiedThread
                  ? 'border-[#34D399]/45 bg-[#34D399]/12 text-[#34D399]'
                  : 'border-[var(--border-strong)] bg-[var(--surface-card)] text-[var(--text-primary)] hover:border-[#D4AF37]/45 hover:text-[#E8C96D]'
              }`}
            >
              {copiedThread ? (
                <>
                  <Check className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span>Copied!</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span>Copy Thread</span>
                </>
              )}
            </button>
          </div>
        )}

        {/* Publish / Dry-Run Receipt */}
        {receipt && (
          <div
            data-testid="publish-receipt"
            className={`mt-3 rounded-xl border p-3 text-[12px] ${
              receipt.status === 'failed'
                ? 'border-[#FB7185]/30 bg-[#FB7185]/10 text-[#FB7185]'
                : 'border-[#34D399]/30 bg-[#34D399]/10 text-[#34D399]'
            }`}
          >
            <div className="flex items-center gap-1.5 font-medium">
              {receipt.status === 'failed' ? (
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>
                {receipt.status === 'dry_run_ok' || receipt.dry_run
                  ? 'Dry-Run verified — ready for X'
                  : receipt.status === 'published'
                    ? 'Published live to X'
                    : receipt.status === 'failed'
                      ? 'Publish failed'
                      : `Status: ${receipt.status}`}
              </span>
            </div>
            {(receipt.status === 'dry_run_ok' || receipt.dry_run) && !isPublished && (
              <div
                data-testid="dry-run-go-live-prompt"
                className="mt-1.5 flex items-center justify-between gap-2 border-t border-[#34D399]/20 pt-1.5 text-[11px] text-[#E8C96D]"
              >
                <span>Ready to go live — click Publish Live to X</span>
                {canPublish && (
                  <button
                    type="button"
                    onClick={onOpenLivePublish}
                    className="shrink-0 font-semibold text-[#D4AF37] underline underline-offset-2 hover:text-[#E5C458]"
                  >
                    Go Live
                  </button>
                )}
              </div>
            )}
            {receipt.error && <p className="mt-1 text-[11.5px] opacity-90">{receipt.error}</p>}
            {receipt.url && !receipt.dry_run && (
              <a
                href={receipt.url}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-1.5 inline-flex items-center gap-1 text-[11.5px] underline hover:opacity-80"
              >
                <span>Open on X</span>
                <ExternalLink className="h-3 w-3" />
              </a>
            )}
            {!receipt.dry_run && receipt.tweet_urls && receipt.tweet_urls.length > 0 && (
              <div
                data-testid="receipt-tweet-links"
                className="mt-2 flex flex-wrap items-center gap-1.5"
              >
                {receipt.tweet_urls.map((tweetUrl, idx) => (
                  <a
                    key={`${tweetUrl}-${idx}`}
                    href={tweetUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    data-testid={`receipt-tweet-link-${idx}`}
                    title={`Open Tweet #${idx + 1} on X`}
                    className="inline-flex items-center gap-1 rounded-full border border-[#34D399]/35 bg-[#08080A]/60 px-2 py-0.5 text-[11px] font-medium text-[#34D399] transition-colors hover:border-[#34D399]/70 hover:bg-[#34D399]/15"
                  >
                    <span>{idx === 0 ? 'Open Tweet #1' : `#${idx + 1}`}</span>
                    <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                  </a>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    </aside>
  );
}
