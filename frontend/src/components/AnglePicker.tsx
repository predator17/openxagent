import { useState } from 'react';
import { ArrowRight, Check, ExternalLink, Loader2, PenLine, TrendingUp } from 'lucide-react';
import type { ScoutSignal, TopicAlternative } from '../types';
import { safeExternalUrl } from '../utils/urlSafety';

interface AnglePickerProps {
  demand: string;
  signals: ScoutSignal[];
  alternatives: TopicAlternative[];
  selectedTopic: TopicAlternative | null | undefined;
  submitting: boolean;
  onSelectAngle: (payload: {
    index: number;
    custom_title?: string;
    custom_angle?: string;
  }) => Promise<void>;
  onDismiss?: () => void;
}

export function AnglePicker({
  demand,
  signals,
  alternatives,
  selectedTopic,
  submitting,
  onSelectAngle,
  onDismiss,
}: AnglePickerProps) {
  const [choosingIndex, setChoosingIndex] = useState<number | null>(null);
  const [customOpen, setCustomOpen] = useState(false);
  const [customTitle, setCustomTitle] = useState('');
  const [customAngle, setCustomAngle] = useState('');

  const handlePick = async (index: number) => {
    setChoosingIndex(index);
    try {
      await onSelectAngle({ index });
    } finally {
      setChoosingIndex(null);
    }
  };

  const handleCustomSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customTitle.trim()) return;
    setChoosingIndex(-1);
    try {
      await onSelectAngle({
        index: 0,
        custom_title: customTitle.trim(),
        custom_angle: customAngle.trim() || customTitle.trim(),
      });
    } finally {
      setChoosingIndex(null);
    }
  };

  return (
    <div className="flex-1 overflow-y-auto px-4 py-8 sm:px-8">
      <div className="mx-auto max-w-[1040px]">
        {/* Header */}
        <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-[12px] font-medium text-[#E8C96D]">Choose your angle</p>
            <h2 className="mt-1 text-[22px] font-semibold tracking-tight text-[var(--text-primary)]">
              3 ranked directions for your X post
            </h2>
            <p className="mt-1 max-w-2xl truncate text-[13px] text-[var(--text-secondary)]">
              Prompt: {demand}
            </p>
          </div>
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-[12.5px] font-medium text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
            >
              Back to Composer
            </button>
          )}
        </div>

        {/* Quiet Trend Signals Strip */}
        {signals.length > 0 && (
          <div className="mb-6 flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 text-[11.5px] font-medium text-[var(--text-muted)]">
              <TrendingUp className="h-3.5 w-3.5 text-[#D4AF37]" />
              Trending on X:
            </span>
            {signals.slice(0, 6).map((sig, idx) => (
              <span
                key={`${sig.keyword}-${idx}`}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1 text-[12px] text-[var(--text-secondary)]"
              >
                <span>{sig.keyword}</span>
                {typeof sig.virality_score === 'number' && (
                  <span className="text-[11px] text-[#E8C96D] tabular-nums">
                    {Math.round(sig.virality_score * 100)}%
                  </span>
                )}
              </span>
            ))}
          </div>
        )}

        {/* 3 Horizontal Angle Cards */}
        {alternatives.length === 0 ? (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {[0, 1, 2].map((skeleton) => (
              <div
                key={skeleton}
                className="h-[260px] animate-pulse rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-5"
              />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3" data-testid="angle-cards-grid">
            {alternatives.slice(0, 3).map((alt, idx) => {
              const viralityPct = Math.round(
                Math.max(0, Math.min(1, alt.virality_score ?? 0.7)) * 100,
              );
              const moodNorm = Math.round(
                Math.max(0, Math.min(1, ((alt.mood_alignment ?? 0.5) + 1) / 2)) * 100,
              );
              const isSelected = selectedTopic?.title === alt.title;
              const isLoadingThis = submitting && choosingIndex === idx;

              return (
                <article
                  key={`${alt.title}-${idx}`}
                  data-testid={`angle-card-${idx}`}
                  className={`flex flex-col justify-between rounded-2xl border p-5 transition-all duration-150 ${
                    idx === 0
                      ? 'border-[#D4AF37]/40 bg-[var(--surface-card)]'
                      : 'border-[var(--border-subtle)] bg-[var(--surface-card)] hover:border-[var(--border-strong)]'
                  }`}
                >
                  <div>
                    {/* Rank Badge */}
                    <div className="mb-3 flex items-center justify-between">
                      <span
                        className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          idx === 0
                            ? 'border border-[#D4AF37]/30 bg-[#D4AF37]/12 text-[#E8C96D]'
                            : 'bg-[var(--surface-elevated)] text-[var(--text-secondary)]'
                        }`}
                      >
                        {idx === 0 ? '#1 Recommended' : `#${idx + 1} Angle`}
                      </span>
                      {isSelected && (
                        <span className="inline-flex items-center gap-1 text-[11.5px] font-medium text-[#34D399]">
                          <Check className="h-3 w-3" /> Active
                        </span>
                      )}
                    </div>

                    {/* Title + Hook Preview */}
                    <h3 className="text-[16px] font-semibold leading-snug text-[var(--text-primary)]">
                      {alt.title}
                    </h3>
                    <p className="mt-2 text-[13.5px] leading-relaxed text-[var(--text-secondary)]">
                      {alt.angle}
                    </p>

                    {/* Virality & Mood Meters */}
                    <div className="mt-4 space-y-2.5 border-t border-[var(--border-subtle)] pt-3.5">
                      <div>
                        <div className="flex items-center justify-between text-[11.5px]">
                          <span className="text-[var(--text-muted)]">Virality potential</span>
                          <span className="font-medium text-[var(--text-primary)] tabular-nums">
                            {viralityPct}%
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-[var(--surface-panel)]">
                          <div
                            className="h-full rounded-full bg-[#D4AF37]"
                            style={{ width: `${viralityPct}%` }}
                          />
                        </div>
                      </div>

                      <div>
                        <div className="flex items-center justify-between text-[11.5px]">
                          <span className="text-[var(--text-muted)]">Audience mood fit</span>
                          <span className="font-medium text-[var(--text-primary)] tabular-nums">
                            {moodNorm}%
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-[var(--surface-panel)]">
                          <div
                            className="h-full rounded-full bg-[#34D399]/85"
                            style={{ width: `${moodNorm}%` }}
                          />
                        </div>
                      </div>
                    </div>

                    {/* Expandable Rationale & Citations */}
                    {(alt.rationale || (alt.citations && alt.citations.length > 0)) && (
                      <details
                        data-testid={`angle-rationale-${idx}`}
                        className="mt-3.5 text-[12px] text-[var(--text-secondary)]"
                      >
                        <summary className="cursor-pointer select-none font-medium text-[var(--text-muted)] hover:text-[var(--text-primary)]">
                          Why this angle &amp; sources
                        </summary>
                        {alt.rationale && (
                          <p className="mt-2 leading-relaxed text-[var(--text-secondary)]">
                            {alt.rationale}
                          </p>
                        )}
                        {alt.citations && alt.citations.length > 0 && (
                          <ul className="mt-2 space-y-1">
                            {alt.citations.slice(0, 3).map((cite, cIdx) => {
                              const safeHref = safeExternalUrl(cite.url);
                              return (
                                <li key={cIdx} className="truncate">
                                  {safeHref ? (
                                    <a
                                      href={safeHref}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="inline-flex items-center gap-1 text-[#E8C96D] hover:underline"
                                    >
                                      <ExternalLink className="h-3 w-3 shrink-0" />
                                      <span className="truncate">{cite.title || safeHref}</span>
                                    </a>
                                  ) : (
                                    <span>{cite.title || cite.snippet}</span>
                                  )}
                                </li>
                              );
                            })}
                          </ul>
                        )}
                      </details>
                    )}
                  </div>

                  {/* Card Primary CTA */}
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void handlePick(alt.index ?? idx)}
                    data-testid={`select-angle-btn-${idx}`}
                    className={`mt-5 inline-flex w-full items-center justify-center gap-1.5 rounded-xl px-4 py-2.5 text-[13px] font-semibold transition-all duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                      idx === 0
                        ? 'bg-[#D4AF37] text-[#09090B] hover:bg-[#E5C458]'
                        : 'border border-[var(--border-strong)] bg-[var(--surface-panel)] text-[var(--text-primary)] hover:border-[#D4AF37]/45 hover:bg-[var(--surface-hover)]'
                    }`}
                  >
                    {isLoadingThis ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        <span>Drafting thread…</span>
                      </>
                    ) : (
                      <>
                        <span>Use this angle</span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </>
                    )}
                  </button>
                </article>
              );
            })}
          </div>
        )}

        {/* Custom Angle Override */}
        <div className="mt-6">
          {!customOpen ? (
            <button
              type="button"
              data-testid="custom-angle-toggle"
              onClick={() => setCustomOpen(true)}
              className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-[var(--text-muted)] transition-colors hover:text-[#E8C96D]"
            >
              <PenLine className="h-3.5 w-3.5" />
              <span>Write my own custom angle instead</span>
            </button>
          ) : (
            <form
              onSubmit={(e) => void handleCustomSubmit(e)}
              className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-4"
            >
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <input
                  type="text"
                  data-testid="custom-angle-title"
                  value={customTitle}
                  onChange={(e) => setCustomTitle(e.target.value)}
                  placeholder="Custom topic headline…"
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] px-3 py-2 text-[13.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#D4AF37]/50 focus:outline-none"
                  required
                />
                <input
                  type="text"
                  data-testid="custom-angle-hook"
                  value={customAngle}
                  onChange={(e) => setCustomAngle(e.target.value)}
                  placeholder="Specific hook or framing (optional)…"
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] px-3 py-2 text-[13.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#D4AF37]/50 focus:outline-none"
                />
              </div>
              <div className="mt-3 flex items-center justify-end gap-2">
                <button
                  type="button"
                  data-testid="custom-angle-cancel"
                  onClick={() => {
                    setCustomTitle('');
                    setCustomAngle('');
                    setCustomOpen(false);
                  }}
                  className="rounded-lg px-3 py-1.5 text-[12.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  data-testid="custom-angle-submit"
                  disabled={submitting || !customTitle.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#D4AF37] px-3.5 py-1.5 text-[12.5px] font-semibold text-[#09090B] hover:bg-[#E5C458] disabled:opacity-50"
                >
                  {submitting && choosingIndex === -1 && (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  )}
                  <span>Use custom angle</span>
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
