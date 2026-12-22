import { useState } from 'react';
import {
  ArrowRight,
  Brain,
  Film,
  Image as ImageIcon,
  Loader2,
  MessageSquareText,
  SlidersHorizontal,
  Sparkles,
} from 'lucide-react';
import { formatShortModelName, formatThinkingLabel } from '../api';
import type {
  CreateCampaignRequest,
  HealthResponse,
  PostMode,
  ProviderName,
  StudioModelPreferences,
} from '../types';

interface ZenLauncherProps {
  health: HealthResponse | null;
  modelPrefs: StudioModelPreferences;
  onChangeProvider: (provider: ProviderName) => void;
  onOpenModelSettings: () => void;
  remainingBudgetUsd: number;
  submitting: boolean;
  error: string | null;
  onLaunch: (payload: CreateCampaignRequest) => Promise<void>;
}

const STARTER_PROMPTS = [
  {
    label: 'AI Agents',
    text: 'Why most multi-agent AI demos fail in production — 4 concrete lessons builders keep learning the hard way.',
  },
  {
    label: 'Product Craft',
    text: 'A sharp thread on why calm, focused tools beat bloated dashboards for solo creators in 2026.',
  },
  {
    label: 'Data Take',
    text: 'The real economics of running multimodal AI pipelines on a $5 budget: text, image, and short video trade-offs.',
  },
];

export function ZenLauncher({
  health,
  modelPrefs,
  onChangeProvider,
  onOpenModelSettings,
  remainingBudgetUsd,
  submitting,
  error,
  onLaunch,
}: ZenLauncherProps) {
  const [demand, setDemand] = useState('');
  const [mode, setMode] = useState<PostMode>('thread');
  const [pauseForTopic, setPauseForTopic] = useState(true);
  const [generateImages, setGenerateImages] = useState(true);
  const [imageCount, setImageCount] = useState(2);
  const [generateVideo, setGenerateVideo] = useState(false);
  const [budgetCap, setBudgetCap] = useState(() =>
    Math.max(0.5, Math.min(5, Number(remainingBudgetUsd.toFixed(2)) || 5)),
  );

  const canSubmit = demand.trim().length > 0 && !submitting;

  const openrouterReady =
    health?.providers?.openrouter?.configured ?? health?.openrouter_configured ?? true;
  const geminiReady = health?.providers?.gemini?.configured ?? health?.gemini_configured ?? false;
  const activeKeyMissing =
    modelPrefs.provider === 'gemini'
      ? health !== null && !geminiReady
      : health !== null && !openrouterReady;

  const shortReasoning = formatShortModelName(modelPrefs.reasoning_model);
  const shortThinking = formatThinkingLabel(modelPrefs.thinking_level, true);

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!canSubmit) return;
    await onLaunch({
      demand: demand.trim(),
      mode,
      pause_for_topic: pauseForTopic,
      generate_images: generateImages,
      generate_video: generateVideo,
      image_count: generateImages ? imageCount : 0,
      budget_cap_usd: budgetCap,
      provider: modelPrefs.provider,
      reasoning_model: modelPrefs.reasoning_model,
      image_model: modelPrefs.image_model,
      video_model: modelPrefs.video_model,
      thinking_level: modelPrefs.thinking_level,
      video_resolution: '720p',
      video_duration_s: 4,
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      void handleSubmit();
    }
  };

  return (
    <div className="flex flex-1 flex-col items-center justify-center overflow-y-auto px-4 py-10 sm:px-8">
      <div className="w-full max-w-[680px]">
        {/* Hero Headline */}
        <div className="mb-7 text-center">
          <h1 className="text-[28px] font-semibold tracking-tight text-[var(--text-primary)] sm:text-[32px]">
            What do you want to post on X?
          </h1>
          <p className="mt-2 text-[14px] text-[var(--text-secondary)]">
            Draft punchy threads with Nano Banana 3 visuals and optional Google Omni 1.2 Flash
            video.
          </p>
        </div>

        {/* Main Prompt Composer Card */}
        <form
          onSubmit={(e) => void handleSubmit(e)}
          className="rounded-2xl border border-[var(--border-strong)] bg-[var(--surface-panel)] shadow-sm transition-colors duration-150 focus-within:border-[#1D9BF0]/60"
        >
          <div className="p-4 sm:p-5">
            <label htmlFor="zen-demand-input" className="sr-only">
              Describe your X post or thread idea
            </label>
            <textarea
              id="zen-demand-input"
              data-testid="demand-input"
              value={demand}
              onChange={(e) => setDemand(e.target.value)}
              onKeyDown={handleKeyDown}
              rows={4}
              placeholder="Share a topic, link, opinion, or raw note — e.g. 'Break down why small focused AI teams ship 10x faster'…"
              className="w-full resize-none bg-transparent text-[15.5px] leading-relaxed text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
              autoFocus
            />
          </div>

          {/* Compact Provider, Model & Thinking Strip */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)]/70 bg-[var(--surface-card)]/35 px-4 py-2 sm:px-5">
            <div
              role="group"
              aria-label="Active API provider"
              data-testid="zen-provider-toggle"
              className="inline-flex items-center rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)] p-0.5 text-[11.5px]"
            >
              <button
                type="button"
                aria-pressed={modelPrefs.provider === 'openrouter'}
                data-testid="zen-provider-openrouter"
                onClick={() => onChangeProvider('openrouter')}
                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-medium transition-colors ${
                  modelPrefs.provider === 'openrouter'
                    ? 'bg-[var(--surface-panel)] text-[var(--text-primary)] shadow-2xs'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    openrouterReady ? 'bg-emerald-500' : 'bg-amber-400'
                  }`}
                />
                <span>OpenRouter</span>
              </button>
              <button
                type="button"
                aria-pressed={modelPrefs.provider === 'gemini'}
                data-testid="zen-provider-gemini"
                onClick={() => onChangeProvider('gemini')}
                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-medium transition-colors ${
                  modelPrefs.provider === 'gemini'
                    ? 'bg-[var(--surface-panel)] text-[var(--text-primary)] shadow-2xs'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    geminiReady ? 'bg-emerald-500' : 'bg-amber-400'
                  }`}
                />
                <span>Gemini API</span>
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={onOpenModelSettings}
                data-testid="zen-models-trigger"
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
              >
                <SlidersHorizontal className="h-3 w-3 text-[#1D9BF0]" />
                <span className="max-w-[140px] truncate">{shortReasoning}</span>
              </button>

              <button
                type="button"
                onClick={onOpenModelSettings}
                data-testid="zen-thinking-trigger"
                className="inline-flex items-center gap-1 rounded-full border border-[#1D9BF0]/30 bg-[#1D9BF0]/10 px-2.5 py-1 text-[11.5px] font-medium text-[#1D9BF0] transition-colors hover:bg-[#1D9BF0]/15"
              >
                <Brain className="h-3 w-3" />
                <span>Thinking: {shortThinking}</span>
              </button>
            </div>
          </div>

          {/* Sleek Pill Controls Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] px-4 py-3 sm:px-5">
            <div className="flex flex-wrap items-center gap-2">
              {/* Thread vs Single Post */}
              <div
                role="group"
                aria-label="Post format"
                className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)] p-0.5 text-[12px]"
              >
                <button
                  type="button"
                  data-testid="mode-thread-btn"
                  onClick={() => setMode('thread')}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-medium transition-colors ${
                    mode === 'thread'
                      ? 'bg-[var(--surface-panel)] text-[var(--text-primary)] shadow-2xs'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  <MessageSquareText className="h-3 w-3" />
                  <span>Thread</span>
                </button>
                <button
                  type="button"
                  data-testid="mode-single-btn"
                  onClick={() => setMode('single')}
                  className={`rounded-full px-2.5 py-1 font-medium transition-colors ${
                    mode === 'single'
                      ? 'bg-[var(--surface-panel)] text-[var(--text-primary)] shadow-2xs'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  Single Post
                </button>
              </div>

              {/* Pause for 3 Angles */}
              <button
                type="button"
                role="switch"
                aria-checked={pauseForTopic}
                data-testid="toggle-3-angles"
                onClick={() => setPauseForTopic((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[12px] font-medium transition-colors ${
                  pauseForTopic
                    ? 'border-[#1D9BF0]/40 bg-[#1D9BF0]/10 text-[#1D9BF0]'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <Sparkles className="h-3 w-3" />
                <span>3 Angles</span>
              </button>

              {/* Nano Banana 3 Images */}
              <div className="inline-flex items-center rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)] text-[12px]">
                <button
                  type="button"
                  role="switch"
                  aria-checked={generateImages}
                  data-testid="toggle-images"
                  onClick={() => setGenerateImages((v) => !v)}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-medium transition-colors ${
                    generateImages
                      ? 'text-[var(--text-primary)]'
                      : 'text-[var(--text-muted)] line-through'
                  }`}
                >
                  <ImageIcon className={`h-3 w-3 ${generateImages ? 'text-[#1D9BF0]' : ''}`} />
                  <span>Nano Banana 3</span>
                </button>
                {generateImages && (
                  <div className="flex items-center border-l border-[var(--border-subtle)] pr-1 pl-1">
                    {[1, 2, 3].map((n) => (
                      <button
                        key={n}
                        type="button"
                        data-testid={`image-count-${n}`}
                        onClick={() => setImageCount(n)}
                        aria-label={`${n} image${n > 1 ? 's' : ''}`}
                        className={`h-5 w-5 rounded-full text-[11px] font-medium tabular-nums transition-colors ${
                          imageCount === n
                            ? 'bg-[var(--text-primary)] text-[var(--surface-canvas)]'
                            : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                        }`}
                      >
                        {n}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Google Omni 1.2 Flash Video (Opt-in, native audio) */}
              <button
                type="button"
                role="switch"
                aria-checked={generateVideo}
                data-testid="toggle-video"
                onClick={() => setGenerateVideo((v) => !v)}
                title="Google Omni 1.2 Flash · 4s 720p with native audio"
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[12px] font-medium transition-colors ${
                  generateVideo
                    ? 'border-[#1D9BF0]/40 bg-[#1D9BF0]/10 text-[#1D9BF0]'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <Film className="h-3 w-3" />
                <span>Omni 1.2 Video</span>
                <span className="text-[11px] opacity-70 tabular-nums">~$0.28/4s</span>
              </button>

              {/* Quiet Budget Cap Input */}
              <label className="inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1 text-[12px] text-[var(--text-secondary)]">
                <span className="text-[11px] text-[var(--text-muted)]">Cap $</span>
                <input
                  type="number"
                  min={0.1}
                  max={5}
                  step={0.01}
                  value={budgetCap}
                  data-testid="budget-cap-input"
                  onChange={(e) => {
                    const parsed = Number.parseFloat(e.target.value);
                    if (Number.isFinite(parsed)) {
                      setBudgetCap(Math.min(5, Math.max(0.1, parsed)));
                    }
                  }}
                  aria-label="Run budget cap in US dollars"
                  className="w-12 bg-transparent text-right font-medium text-[var(--text-primary)] tabular-nums focus:outline-none"
                />
              </label>
            </div>

            {/* Single Primary X-Blue CTA */}
            <button
              type="submit"
              disabled={!canSubmit}
              data-testid="launch-create-btn"
              className="inline-flex items-center gap-1.5 rounded-full bg-[#1D9BF0] px-4 py-2 text-[13px] font-semibold text-white transition-all duration-150 hover:bg-[#1A8CD8] disabled:cursor-not-allowed disabled:opacity-45"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Creating…</span>
                </>
              ) : (
                <>
                  <span>Create</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </>
              )}
            </button>
          </div>
        </form>

        {/* Inline Error or Missing Key Notice */}
        {error && (
          <div
            role="alert"
            className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-[13px] text-rose-400"
          >
            {error}
          </div>
        )}

        {activeKeyMissing && (
          <div
            data-testid="missing-key-banner"
            className="mt-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-[12.5px] text-amber-400"
          >
            {modelPrefs.provider === 'gemini' ? (
              <>
                Google Gemini API key is not configured in <code className="font-mono">.env</code>.
                Add <code className="font-mono">PRED17_GEMINI_API_KEY</code> or switch to
                OpenRouter.
              </>
            ) : (
              <>
                OpenRouter API key is not configured in <code className="font-mono">.env</code>. Add{' '}
                <code className="font-mono">PRED17_OPENROUTER_API_KEY</code> to generate live posts.
              </>
            )}
          </div>
        )}

        {/* 3 Clickable Starter Prompts */}
        <div className="mt-6 grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          {STARTER_PROMPTS.map((starter, idx) => (
            <button
              key={starter.label}
              type="button"
              data-testid={`starter-prompt-${idx}`}
              onClick={() => setDemand(starter.text)}
              className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)]/70 p-3.5 text-left transition-all duration-150 hover:border-[var(--border-strong)] hover:bg-[var(--surface-card)]"
            >
              <span className="text-[11.5px] font-medium text-[#1D9BF0]">{starter.label}</span>
              <p className="mt-1 line-clamp-3 text-[12.5px] leading-relaxed text-[var(--text-secondary)] group-hover:text-[var(--text-primary)]">
                {starter.text}
              </p>
            </button>
          ))}
        </div>

        <p className="mt-5 text-center text-[11.5px] text-[var(--text-muted)]">
          Press <kbd className="rounded border border-[var(--border-subtle)] px-1 py-0.5 font-mono text-[10.5px]">⌘↵</kbd> to launch
        </p>
      </div>
    </div>
  );
}
