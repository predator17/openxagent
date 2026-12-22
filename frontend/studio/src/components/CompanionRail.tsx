import { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Loader2,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import type { CampaignDetail } from '../types';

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
  publishing: boolean;
  onPublishClick: () => void;
}

function formatDimensionName(dim: string): string {
  return dim
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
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
  publishing,
  onPublishClick,
}: CompanionRailProps) {
  const [rubricOpen, setRubricOpen] = useState(false);
  const [instruction, setInstruction] = useState('');

  const critic = campaign.critic;
  const safety = campaign.safety;
  const receipt = campaign.publish_receipt;

  const score = critic ? Math.round(critic.overall_score) : null;
  const scoreColor =
    score === null
      ? '#71717A'
      : score >= 85
        ? '#10B981'
        : score >= 70
          ? '#F59E0B'
          : '#F43F5E';

  const ringRadius = 22;
  const ringCircumference = 2 * Math.PI * ringRadius;
  const ringOffset =
    score === null ? ringCircumference : ringCircumference * (1 - Math.min(100, Math.max(0, score)) / 100);

  const overLimitCount = posts.filter((p) => p.length > 280).length;
  const safetyBlocked = safety?.recommended_action === 'block';
  const canPublish =
    posts.length > 0 &&
    overLimitCount === 0 &&
    !safetyBlocked &&
    !publishing &&
    campaign.status !== 'running';

  const handlePolishSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!instruction.trim() || polishing) return;
    const text = instruction.trim();
    setInstruction('');
    await onPolish(text, polishTargetIndex);
  };

  return (
    <aside
      aria-label="Quality and publish tools"
      className="flex w-full shrink-0 flex-col justify-between border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] lg:w-[320px] lg:border-t-0 lg:border-l"
    >
      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {/* 1. Single Circular Quality Score Ring + Safety Pill */}
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)]/60 p-4">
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
                      critic.delta_vs_previous > 0 ? 'text-emerald-400' : 'text-rose-400'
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
                    <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2 py-0.5 text-[11px] font-medium text-rose-400">
                      <ShieldAlert className="h-3 w-3" />
                      Blocked by safety
                    </span>
                  ) : safety.recommended_action === 'revise' ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-400">
                      <AlertTriangle className="h-3 w-3" />
                      Safety note
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[11px] font-medium text-emerald-400">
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

          {/* Collapsible Rubric & Suggestions (hidden by default for calm canvas) */}
          {(critic || (safety?.flags && safety.flags.length > 0)) && (
            <div className="mt-3 border-t border-[var(--border-subtle)] pt-2.5">
              <button
                type="button"
                data-testid="rubric-toggle-btn"
                onClick={() => setRubricOpen((v) => !v)}
                aria-expanded={rubricOpen}
                className="flex w-full items-center justify-between text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                <span>Score breakdown & notes</span>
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
                                  ? 'bg-emerald-500'
                                  : item.score >= 70
                                    ? 'bg-amber-400'
                                    : 'bg-rose-500'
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
                      <p className="text-[11px] font-medium text-[var(--text-muted)] uppercase tracking-wider">
                        Suggestions
                      </p>
                      {critic.revise_suggestions.slice(0, 3).map((sug, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => setInstruction(sug)}
                          className="block w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1.5 text-left text-[11.5px] leading-snug text-[var(--text-secondary)] hover:border-[#1D9BF0]/40 hover:text-[var(--text-primary)]"
                        >
                          {sug}
                        </button>
                      ))}
                    </div>
                  )}

                  {/* Safety Flags */}
                  {safety?.flags && safety.flags.length > 0 && (
                    <div className="space-y-1.5 border-t border-[var(--border-subtle)] pt-2.5">
                      <p className="text-[11px] font-medium text-rose-400 uppercase tracking-wider">
                        Safety Flags
                      </p>
                      {safety.flags.map((flag, idx) => (
                        <div
                          key={idx}
                          className="rounded-lg border border-rose-500/25 bg-rose-500/10 p-2 text-[11.5px] text-rose-300"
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
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)]/60 p-4">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]">
              <Sparkles className="h-3.5 w-3.5 text-[#1D9BF0]" />
              <span>AI Polish</span>
            </div>

            {polishTargetIndex !== null && (
              <span
                data-testid="polish-target-pill"
                className="inline-flex items-center gap-1 rounded-full bg-[#1D9BF0]/15 px-2 py-0.5 text-[11px] font-medium text-[#1D9BF0]"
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
                className="rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[#1D9BF0]/40 hover:text-[var(--text-primary)] disabled:opacity-45"
              >
                {pill}
              </button>
            ))}
          </div>

          {/* Custom Polish Instruction Input */}
          <form onSubmit={(e) => void handlePolishSubmit(e)} className="mt-3">
            <div className="flex items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1.5 focus-within:border-[#1D9BF0]/60">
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
                className="inline-flex h-7 items-center justify-center rounded-lg bg-[var(--surface-card)] px-2.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)] disabled:opacity-40"
              >
                {polishing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Apply'}
              </button>
            </div>
          </form>
        </section>
      </div>

      {/* 3. Publish to X Card (Pinned at bottom) */}
      <div className="border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] p-4">
        {/* Validation Pre-Check */}
        {overLimitCount > 0 && (
          <p className="mb-2.5 text-[12px] text-rose-400">
            {overLimitCount} tweet{overLimitCount > 1 ? 's exceed' : ' exceeds'} the 280-character X
            limit.
          </p>
        )}

        {/* Dry-Run Toggle (Default ON) */}
        <div className="mb-3 flex items-center justify-between">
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
              dryRun ? 'bg-emerald-500/80' : 'bg-[#1D9BF0]'
            }`}
          >
            <span
              className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white transition-transform duration-150 ${
                dryRun ? 'translate-x-4.5' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {/* Single X-Blue Primary Publish CTA (Never Auto-Focused) */}
        <button
          type="button"
          disabled={!canPublish}
          onClick={onPublishClick}
          data-testid="publish-x-btn"
          className="inline-flex w-full items-center justify-center gap-2 rounded-full bg-[#1D9BF0] px-4 py-2.5 text-[13.5px] font-semibold text-white transition-all duration-150 hover:bg-[#1A8CD8] disabled:cursor-not-allowed disabled:opacity-45"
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

        {/* Publish / Dry-Run Receipt */}
        {receipt && (
          <div
            data-testid="publish-receipt"
            className={`mt-3 rounded-xl border p-3 text-[12px] ${
              receipt.status === 'failed'
                ? 'border-rose-500/30 bg-rose-500/10 text-rose-400'
                : 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400'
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
          </div>
        )}
      </div>
    </aside>
  );
}
