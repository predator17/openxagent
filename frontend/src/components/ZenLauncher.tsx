import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  Brain,
  ChevronDown,
  ChevronUp,
  Film,
  Image as ImageIcon,
  Loader2,
  MessageSquareText,
  Sliders,
  SlidersHorizontal,
  Sparkles,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { estimateOmniVideoUsd, formatShortModelName, formatThinkingLabel } from '../api';
import {
  buildMediaSummaryLine,
  COMMON_IMAGE_ASPECT_RATIOS,
  getSupportedImageAspectRatios,
  getSupportedImageBackgrounds,
  getSupportedImageOutputFormats,
  getSupportedImageResolutions,
  getSupportedVideoAspectRatios,
  getSupportedVideoDurations,
  getSupportedVideoResolutions,
  IMAGE_BACKGROUND_OPTIONS,
  IMAGE_OUTPUT_FORMAT_OPTIONS,
  IMAGE_STYLE_PRESET_OPTIONS,
  VIDEO_CAMERA_MOTION_OPTIONS,
  VIDEO_FPS_OPTIONS,
} from '../mediaParams';
import type {
  CreateCampaignRequest,
  HealthResponse,
  ImageBackground,
  ImageOutputFormat,
  ImageResolution,
  PostMode,
  ProviderModelsResponse,
  ProviderName,
  StudioMediaPreferences,
  StudioModelPreferences,
  VideoFps,
  VideoResolution,
} from '../types';

interface ZenLauncherProps {
  health: HealthResponse | null;
  modelPrefs: StudioModelPreferences;
  mediaPrefs: StudioMediaPreferences;
  catalog: ProviderModelsResponse | null;
  onChangeProvider: (provider: ProviderName) => void;
  onUpdateMediaPrefs: (patch: Partial<StudioMediaPreferences>) => void;
  onOpenModelSettings: () => void;
  remainingBudgetUsd: number;
  globalCapUsd: number;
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

function computeDefaultBudgetCap(remainingBudgetUsd: number, globalCapUsd: number): number {
  const maxDefault = Math.min(5, Math.max(0.5, globalCapUsd));
  const raw = Number(remainingBudgetUsd.toFixed(2));
  if (!Number.isFinite(raw) || raw <= 0) {
    return Number(Math.min(maxDefault, 0.5).toFixed(2));
  }
  return Number(Math.max(0.5, Math.min(maxDefault, raw)).toFixed(2));
}

export function ZenLauncher({
  health,
  modelPrefs,
  mediaPrefs,
  catalog,
  onChangeProvider,
  onUpdateMediaPrefs,
  onOpenModelSettings,
  remainingBudgetUsd,
  globalCapUsd,
  submitting,
  error,
  onLaunch,
}: ZenLauncherProps) {
  const [demand, setDemand] = useState('');
  const [mode, setMode] = useState<PostMode>('thread');
  const [pauseForTopic, setPauseForTopic] = useState(true);
  const [generateImages, setGenerateImages] = useState(mediaPrefs.image_count > 0);
  const [generateVideo, setGenerateVideo] = useState(false);
  const [mediaParamsOpen, setMediaParamsOpen] = useState(false);
  const maxCampaignCap = Math.max(50, Math.ceil(globalCapUsd));
  const userEditedBudgetCapRef = useRef(false);
  const [budgetCapStr, setBudgetCapStr] = useState<string>(() =>
    String(computeDefaultBudgetCap(remainingBudgetUsd, globalCapUsd)),
  );
  useEffect(() => {
    if (userEditedBudgetCapRef.current) return;
    setBudgetCapStr(String(computeDefaultBudgetCap(remainingBudgetUsd, globalCapUsd)));
  }, [remainingBudgetUsd, globalCapUsd]);
  const parsedBudgetCap = Number.parseFloat(budgetCapStr);
  const budgetCap = Number.isFinite(parsedBudgetCap)
    ? Math.min(maxCampaignCap, Math.max(0.1, parsedBudgetCap))
    : 5.0;

  const selectedImageModel = useMemo(
    () => catalog?.image.find((m) => m.id === modelPrefs.image_model) ?? null,
    [catalog, modelPrefs.image_model],
  );
  const selectedVideoModel = useMemo(
    () => catalog?.video.find((m) => m.id === modelPrefs.video_model) ?? null,
    [catalog, modelPrefs.video_model],
  );

  const supportedImageResolutions = useMemo(
    () => getSupportedImageResolutions(selectedImageModel),
    [selectedImageModel],
  );
  const supportedImageRatios = useMemo(
    () => getSupportedImageAspectRatios(selectedImageModel),
    [selectedImageModel],
  );
  const commonImageRatios = useMemo(() => {
    const set = new Set(supportedImageRatios);
    const filtered = COMMON_IMAGE_ASPECT_RATIOS.filter((r) => set.has(r));
    return filtered.length > 0 ? filtered : supportedImageRatios.slice(0, 6);
  }, [supportedImageRatios]);
  const supportedImageBackgrounds = useMemo(
    () => getSupportedImageBackgrounds(selectedImageModel, modelPrefs.image_model),
    [selectedImageModel, modelPrefs.image_model],
  );
  const supportedImageFormats = useMemo(
    () => getSupportedImageOutputFormats(selectedImageModel),
    [selectedImageModel],
  );

  const supportedVideoResolutions = useMemo(
    () => getSupportedVideoResolutions(selectedVideoModel),
    [selectedVideoModel],
  );
  const supportedVideoRatios = useMemo(
    () => getSupportedVideoAspectRatios(selectedVideoModel),
    [selectedVideoModel],
  );
  const supportedVideoDurations = useMemo(
    () => getSupportedVideoDurations(selectedVideoModel),
    [selectedVideoModel],
  );
  const videoDurationPills = useMemo(() => {
    if (supportedVideoDurations.length <= 6) return supportedVideoDurations;
    const preferred = [3, 4, 6, 8, 10, 15];
    const picked = preferred.filter((d) => supportedVideoDurations.includes(d));
    const minD = supportedVideoDurations[0];
    const maxD = supportedVideoDurations[supportedVideoDurations.length - 1];
    if (minD !== undefined && !picked.includes(minD)) picked.unshift(minD);
    if (maxD !== undefined && !picked.includes(maxD)) picked.push(maxD);
    return Array.from(new Set(picked)).sort((a, b) => a - b);
  }, [supportedVideoDurations]);

  const effectiveImageCount = generateImages ? mediaPrefs.image_count : 0;
  const imagesEnabled = generateImages && mediaPrefs.image_count > 0;
  const canSubmit = demand.trim().length > 0 && !submitting;

  const openrouterReady =
    health?.providers?.openrouter?.configured ?? health?.openrouter_configured ?? true;
  const geminiReady = health?.providers?.gemini?.configured ?? health?.gemini_configured ?? false;
  const activeKeyMissing =
    modelPrefs.provider === 'gemini'
      ? health !== null && !geminiReady
      : health !== null && !openrouterReady;

  const shortReasoning = formatShortModelName(modelPrefs.reasoning_model);
  const shortImageModel = formatShortModelName(modelPrefs.image_model);
  const shortVideoModel = formatShortModelName(modelPrefs.video_model);
  const shortThinking = formatThinkingLabel(modelPrefs.thinking_level, true);

  const videoEstimateUsd = estimateOmniVideoUsd(
    mediaPrefs.video_duration_s,
    mediaPrefs.video_resolution,
  );
  const mediaSummaryLine = useMemo(
    () => buildMediaSummaryLine(mediaPrefs, generateImages, generateVideo),
    [mediaPrefs, generateImages, generateVideo],
  );

  const handleSetImageCount = (count: number) => {
    const clamped = Math.max(0, Math.min(4, Math.round(count)));
    onUpdateMediaPrefs({ image_count: clamped });
    setGenerateImages(clamped > 0);
  };

  const handleToggleImages = () => {
    if (generateImages) {
      setGenerateImages(false);
    } else {
      setGenerateImages(true);
      if (mediaPrefs.image_count === 0) {
        onUpdateMediaPrefs({ image_count: 3 });
      }
    }
  };

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!canSubmit) return;
    await onLaunch({
      demand: demand.trim(),
      mode,
      pause_for_topic: pauseForTopic,
      generate_images: imagesEnabled,
      generate_video: generateVideo,
      image_count: effectiveImageCount,
      budget_cap_usd: budgetCap,
      provider: modelPrefs.provider,
      reasoning_model: modelPrefs.reasoning_model,
      image_model: modelPrefs.image_model,
      video_model: modelPrefs.video_model,
      thinking_level: modelPrefs.thinking_level,
      image_resolution: mediaPrefs.image_resolution,
      image_aspect_ratio: mediaPrefs.image_aspect_ratio,
      image_background: mediaPrefs.image_background,
      image_output_format: mediaPrefs.image_output_format,
      image_output_quality: mediaPrefs.image_output_quality,
      image_style_preset: mediaPrefs.image_style_preset.trim() || null,
      image_negative_prompt: mediaPrefs.image_negative_prompt.trim() || null,
      image_seed: mediaPrefs.image_seed,
      video_resolution: mediaPrefs.video_resolution,
      video_aspect_ratio: mediaPrefs.video_aspect_ratio,
      video_duration_s: mediaPrefs.video_duration_s,
      video_generate_audio: mediaPrefs.video_generate_audio,
      video_audio_prompt: mediaPrefs.video_audio_prompt.trim() || null,
      video_fps: mediaPrefs.video_fps,
      video_camera_motion: mediaPrefs.video_camera_motion.trim() || null,
      video_negative_prompt: mediaPrefs.video_negative_prompt.trim() || null,
      video_seed: mediaPrefs.video_seed,
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      void handleSubmit();
    }
  };

  const showQualitySlider =
    mediaPrefs.image_output_format === 'jpeg' || mediaPrefs.image_output_format === 'webp';

  const supportsAudioToggle = Boolean(selectedVideoModel?.supports_audio_toggle);
  const hasNativeAudio = selectedVideoModel?.has_native_audio !== false;

  return (
    <div className="flex flex-1 flex-col items-center overflow-y-auto px-4 py-8 sm:px-8">
      <div className="my-auto w-full max-w-[740px]">
        {/* Hero Headline */}
        <div className="mb-6 text-center">
          <h1 className="text-[28px] font-semibold tracking-tight text-[var(--text-primary)] sm:text-[32px]">
            What do you want to post on X?
          </h1>
          <p className="mt-2 text-[14px] text-[var(--text-secondary)]">
            Draft punchy threads with {shortImageModel} visuals and optional {shortVideoModel}{' '}
            video.
          </p>
        </div>

        {/* Main Prompt Composer Card */}
        <form
          onSubmit={(e) => void handleSubmit(e)}
          className="overflow-hidden rounded-2xl border border-[var(--border-strong)] bg-[var(--surface-card)] shadow-lg transition-colors duration-150 focus-within:border-[#D4AF37]/55"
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
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] bg-[var(--surface-panel)]/70 px-4 py-2 sm:px-5">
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
                    ? 'bg-[#1C1C24] text-[#E8C96D] shadow-2xs ring-1 ring-[#D4AF37]/30'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    openrouterReady ? 'bg-[#34D399]' : 'bg-[#F59E0B]'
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
                    ? 'bg-[#1C1C24] text-[#E8C96D] shadow-2xs ring-1 ring-[#D4AF37]/30'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    geminiReady ? 'bg-[#34D399]' : 'bg-[#F59E0B]'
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
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[#D4AF37]/35 hover:text-[var(--text-primary)]"
              >
                <SlidersHorizontal className="h-3 w-3 text-[#D4AF37]" />
                <span className="max-w-[140px] truncate">{shortReasoning}</span>
              </button>

              <button
                type="button"
                onClick={onOpenModelSettings}
                data-testid="zen-thinking-trigger"
                className="inline-flex items-center gap-1 rounded-full border border-[#D4AF37]/28 bg-[#D4AF37]/12 px-2.5 py-1 text-[11.5px] font-medium text-[#E8C96D] transition-colors hover:bg-[#D4AF37]/18"
              >
                <Brain className="h-3 w-3" />
                <span>Thinking: {shortThinking}</span>
              </button>
            </div>
          </div>

          {/* Sleek Pill Controls Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] px-4 py-3 sm:px-5">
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
                      ? 'bg-[#1C1C24] text-[#F6F4EF] shadow-2xs ring-1 ring-[#D4AF37]/25'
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
                      ? 'bg-[#1C1C24] text-[#F6F4EF] shadow-2xs ring-1 ring-[#D4AF37]/25'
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
                    ? 'border-[#D4AF37]/35 bg-[#D4AF37]/12 text-[#E8C96D]'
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
                  aria-checked={imagesEnabled}
                  data-testid="toggle-images"
                  onClick={handleToggleImages}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-medium transition-colors ${
                    imagesEnabled
                      ? 'text-[var(--text-primary)]'
                      : 'text-[var(--text-muted)] line-through'
                  }`}
                >
                  <ImageIcon className={`h-3 w-3 ${imagesEnabled ? 'text-[#D4AF37]' : ''}`} />
                  <span>Nano Banana 3</span>
                </button>
                {imagesEnabled && (
                  <div className="flex items-center border-l border-[var(--border-subtle)] pr-1 pl-1">
                    {[1, 2, 3, 4].map((n) => (
                      <button
                        key={n}
                        type="button"
                        data-testid={`image-count-${n}`}
                        onClick={() => handleSetImageCount(n)}
                        aria-label={`${n} image${n > 1 ? 's' : ''}`}
                        className={`h-5 w-5 rounded-full text-[11px] font-semibold tabular-nums transition-colors ${
                          mediaPrefs.image_count === n
                            ? 'bg-[#D4AF37] text-[#09090B]'
                            : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                        }`}
                      >
                        {n}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Google Omni 1.2 Flash Video */}
              <button
                type="button"
                role="switch"
                aria-checked={generateVideo}
                data-testid="toggle-video"
                onClick={() => setGenerateVideo((v) => !v)}
                title={`${shortVideoModel} · ${mediaPrefs.video_duration_s}s ${mediaPrefs.video_resolution}`}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[12px] font-medium transition-colors ${
                  generateVideo
                    ? 'border-[#D4AF37]/35 bg-[#D4AF37]/12 text-[#E8C96D]'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <Film className="h-3 w-3" />
                <span>Omni 1.2 Video</span>
                <span className="text-[11px] opacity-75 tabular-nums">
                  ~${videoEstimateUsd.toFixed(2)}/{mediaPrefs.video_duration_s}s
                </span>
              </button>

              {/* Quiet Budget Cap Input */}
              <label className="inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1 text-[12px] text-[var(--text-secondary)]">
                <span className="text-[11px] text-[var(--text-muted)]">Cap $</span>
                <input
                  type="number"
                  min={0.1}
                  max={maxCampaignCap}
                  step={0.01}
                  value={budgetCapStr}
                  data-testid="budget-cap-input"
                  onChange={(e) => {
                    userEditedBudgetCapRef.current = true;
                    setBudgetCapStr(e.target.value);
                  }}
                  onBlur={() => setBudgetCapStr(String(Number(budgetCap.toFixed(2))))}
                  aria-label="Run budget cap in US dollars"
                  className="w-12 bg-transparent text-right font-medium text-[var(--text-primary)] tabular-nums focus:outline-none"
                />
              </label>
            </div>

            {/* Single Primary Brushed Gold CTA */}
            <button
              type="submit"
              disabled={!canSubmit}
              data-testid="launch-create-btn"
              className="inline-flex items-center gap-1.5 rounded-full bg-[#D4AF37] px-4 py-2 text-[13px] font-semibold text-[#09090B] transition-all duration-150 hover:bg-[#E5C458] disabled:cursor-not-allowed disabled:opacity-45"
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

          {/* Sleek Media Parameters Accordion Trigger + Live Summary Chip */}
          <div className="border-t border-[var(--border-subtle)] bg-[#0B0B0F]">
            <button
              type="button"
              data-testid="media-params-toggle"
              aria-expanded={mediaParamsOpen}
              onClick={() => setMediaParamsOpen((v) => !v)}
              className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left transition-colors hover:bg-[#121218] sm:px-5"
            >
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <Sliders className="h-3.5 w-3.5 shrink-0 text-[#D4AF37]" aria-hidden="true" />
                <span className="shrink-0 text-[12px] font-semibold text-[#E8C96D]">
                  Media Parameters
                </span>
                <span
                  data-testid="media-params-summary"
                  className="min-w-0 truncate rounded-full border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-0.5 font-mono text-[11px] text-[#A39E93] tabular-nums"
                >
                  {mediaSummaryLine}
                </span>
              </div>
              <span className="inline-flex shrink-0 items-center gap-1 text-[11.5px] font-medium text-[#A39E93]">
                <span className="hidden sm:inline">{mediaParamsOpen ? 'Hide' : 'Customize'}</span>
                {mediaParamsOpen ? (
                  <ChevronUp className="h-3.5 w-3.5 text-[#D4AF37]" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </span>
            </button>

            {/* Granular Image & Video Studio Controls */}
            {mediaParamsOpen && (
              <div
                data-testid="media-params-panel"
                className="grid grid-cols-1 gap-4 border-t border-[var(--border-subtle)] p-4 sm:p-5 md:grid-cols-2"
              >
                {/* IMAGE SETTINGS COLUMN */}
                <section
                  data-testid="media-params-image-section"
                  className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[#111116] p-3.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <ImageIcon className="h-3.5 w-3.5 text-[#D4AF37]" />
                      <h2 className="text-[12.5px] font-semibold text-[#F6F4EF]">Image Settings</h2>
                    </div>
                    <span className="truncate font-mono text-[10.5px] text-[#A39E93]">
                      {shortImageModel}
                    </span>
                  </div>

                  {/* Count 0..4 */}
                  <div>
                    <div className="mb-1 flex items-center justify-between text-[11px] text-[#A39E93]">
                      <span>Image Count</span>
                      <span className="font-mono text-[#E8C96D] tabular-nums">
                        {effectiveImageCount}
                      </span>
                    </div>
                    <div className="grid grid-cols-5 gap-1">
                      {[0, 1, 2, 3, 4].map((n) => (
                        <button
                          key={n}
                          type="button"
                          data-testid={`image-param-count-${n}`}
                          aria-pressed={effectiveImageCount === n}
                          onClick={() => handleSetImageCount(n)}
                          className={`rounded-lg border py-1 text-[11.5px] font-semibold tabular-nums transition-colors ${
                            effectiveImageCount === n
                              ? 'border-[#D4AF37] bg-[#D4AF37] text-[#09090B]'
                              : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                          }`}
                        >
                          {n === 0 ? 'Off' : n}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div
                    className={`space-y-3 transition-opacity ${
                      imagesEnabled ? 'opacity-100' : 'pointer-events-none opacity-45'
                    }`}
                  >
                    {/* Resolution */}
                    <div>
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Resolution</span>
                      <div
                        role="group"
                        aria-label="Image resolution"
                        data-testid="image-resolution-select"
                        className="flex flex-wrap gap-1"
                      >
                        {supportedImageResolutions.map((res) => {
                          const active = mediaPrefs.image_resolution === res;
                          return (
                            <button
                              key={res}
                              type="button"
                              aria-pressed={active}
                              data-testid={`image-resolution-${res}`}
                              onClick={() =>
                                onUpdateMediaPrefs({ image_resolution: res as ImageResolution })
                              }
                              className={`rounded-lg border px-2.5 py-1 text-[11.5px] font-medium tabular-nums transition-colors ${
                                active
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {res}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* Aspect Ratio (Common Pills + Extended Ratio Select) */}
                    <div>
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="text-[11px] text-[#A39E93]">Aspect Ratio</span>
                        <select
                          aria-label="All image aspect ratios"
                          data-testid="image-ratio-select"
                          value={mediaPrefs.image_aspect_ratio}
                          onChange={(e) =>
                            onUpdateMediaPrefs({ image_aspect_ratio: e.target.value })
                          }
                          className="rounded-md border border-[var(--border-subtle)] bg-[#15151B] px-2 py-0.5 font-mono text-[11px] text-[#F6F4EF] focus:border-[#D4AF37]/60 focus:outline-none"
                        >
                          {supportedImageRatios.map((ratio) => (
                            <option key={ratio} value={ratio}>
                              {ratio}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {commonImageRatios.map((ratio) => {
                          const active = mediaPrefs.image_aspect_ratio === ratio;
                          return (
                            <button
                              key={ratio}
                              type="button"
                              aria-pressed={active}
                              data-testid={`image-ratio-pill-${ratio}`}
                              onClick={() => onUpdateMediaPrefs({ image_aspect_ratio: ratio })}
                              className={`rounded-lg border px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums transition-colors ${
                                active
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {ratio}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* Background */}
                    <div>
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Background</span>
                      {supportedImageBackgrounds.length > 0 ? (
                        <div
                          role="group"
                          aria-label="Image background"
                          data-testid="image-background-select"
                          className="grid grid-cols-3 gap-1"
                        >
                          {IMAGE_BACKGROUND_OPTIONS.filter((o) =>
                            supportedImageBackgrounds.includes(o.value),
                          ).map((opt) => {
                            const active = mediaPrefs.image_background === opt.value;
                            return (
                              <button
                                key={opt.value}
                                type="button"
                                aria-pressed={active}
                                data-testid={`image-background-${opt.value}`}
                                onClick={() =>
                                  onUpdateMediaPrefs({
                                    image_background: opt.value as ImageBackground,
                                  })
                                }
                                className={`rounded-lg border px-2 py-1 text-[11.5px] font-medium transition-colors ${
                                  active
                                    ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                    : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                                }`}
                              >
                                {opt.label}
                              </button>
                            );
                          })}
                        </div>
                      ) : (
                        <p className="text-[11px] text-[#6E6A61]">
                          Selected model renders opaque backgrounds only.
                        </p>
                      )}
                    </div>

                    {/* Output Format + Quality Slider */}
                    <div>
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Output Format</span>
                      <div
                        role="group"
                        aria-label="Image output format"
                        data-testid="image-format-select"
                        className="grid grid-cols-3 gap-1"
                      >
                        {IMAGE_OUTPUT_FORMAT_OPTIONS.filter((o) =>
                          supportedImageFormats.includes(o.value),
                        ).map((opt) => {
                          const active = mediaPrefs.image_output_format === opt.value;
                          return (
                            <button
                              key={opt.value}
                              type="button"
                              aria-pressed={active}
                              data-testid={`image-format-${opt.value}`}
                              onClick={() =>
                                onUpdateMediaPrefs({
                                  image_output_format: opt.value as ImageOutputFormat,
                                })
                              }
                              className={`rounded-lg border px-2 py-1 text-[11.5px] font-medium transition-colors ${
                                active
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>

                      {showQualitySlider && (
                        <div className="mt-2">
                          <div className="flex items-center justify-between text-[11px] text-[#A39E93]">
                            <span>Compression Quality</span>
                            <span className="font-mono text-[#E8C96D] tabular-nums">
                              {mediaPrefs.image_output_quality}%
                            </span>
                          </div>
                          <input
                            type="range"
                            min={50}
                            max={100}
                            step={1}
                            value={mediaPrefs.image_output_quality}
                            data-testid="image-quality-slider"
                            aria-label="Image output quality"
                            onChange={(e) =>
                              onUpdateMediaPrefs({
                                image_output_quality: Number.parseInt(e.target.value, 10) || 92,
                              })
                            }
                            className="mt-1 h-1.5 w-full cursor-pointer accent-[#D4AF37]"
                          />
                        </div>
                      )}
                    </div>

                    {/* Style Preset Pills */}
                    <div>
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Style Preset</span>
                      <div
                        role="group"
                        aria-label="Image style preset"
                        data-testid="image-style-select"
                        className="flex flex-wrap gap-1"
                      >
                        {IMAGE_STYLE_PRESET_OPTIONS.map((opt) => {
                          const active = mediaPrefs.image_style_preset === opt.value;
                          return (
                            <button
                              key={opt.value || 'auto'}
                              type="button"
                              aria-pressed={active}
                              data-testid={`image-style-${opt.value || 'auto'}`}
                              onClick={() => onUpdateMediaPrefs({ image_style_preset: opt.value })}
                              className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                                active
                                  ? 'border-[#D4AF37] bg-[#D4AF37] text-[#09090B]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* Negative Prompt + Seed */}
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <label className="block sm:col-span-2">
                        <span className="mb-1 block text-[11px] text-[#A39E93]">
                          Negative Prompt
                        </span>
                        <input
                          type="text"
                          value={mediaPrefs.image_negative_prompt}
                          data-testid="image-negative-prompt"
                          onChange={(e) =>
                            onUpdateMediaPrefs({ image_negative_prompt: e.target.value })
                          }
                          placeholder="Avoid text, watermark, clutter…"
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] focus:border-[#D4AF37]/55 focus:outline-none"
                        />
                      </label>
                      <label className="block">
                        <span className="mb-1 block text-[11px] text-[#A39E93]">Seed</span>
                        <input
                          type="number"
                          min={0}
                          value={mediaPrefs.image_seed ?? ''}
                          data-testid="image-seed"
                          onChange={(e) => {
                            const raw = e.target.value.trim();
                            if (!raw) {
                              onUpdateMediaPrefs({ image_seed: null });
                              return;
                            }
                            const parsed = Number.parseInt(raw, 10);
                            if (Number.isFinite(parsed) && parsed >= 0) {
                              onUpdateMediaPrefs({ image_seed: parsed });
                            }
                          }}
                          placeholder="Random"
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 font-mono text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] tabular-nums focus:border-[#D4AF37]/55 focus:outline-none"
                        />
                      </label>
                    </div>
                  </div>
                </section>

                {/* VIDEO SETTINGS COLUMN */}
                <section
                  data-testid="media-params-video-section"
                  className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[#111116] p-3.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Film className="h-3.5 w-3.5 text-[#D4AF37]" />
                      <h2 className="text-[12.5px] font-semibold text-[#F6F4EF]">Video Settings</h2>
                    </div>
                    <button
                      type="button"
                      data-testid="video-params-enable-btn"
                      onClick={() => setGenerateVideo((v) => !v)}
                      className={`rounded-full border px-2 py-0.5 text-[10.5px] font-semibold transition-colors ${
                        generateVideo
                          ? 'border-[#D4AF37]/45 bg-[#D4AF37]/15 text-[#E8C96D]'
                          : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                      }`}
                    >
                      {generateVideo ? `${shortVideoModel} ON` : 'Enable Video'}
                    </button>
                  </div>

                  {!generateVideo && (
                    <p className="rounded-lg border border-[var(--border-subtle)] bg-[#15151B]/70 px-2.5 py-1.5 text-[11px] text-[#A39E93]">
                      Video generation is off. Toggle{' '}
                      <span className="font-medium text-[#E8C96D]">Omni 1.2 Video</span> on to include
                      an AI video clip with your thread.
                    </p>
                  )}

                  <div
                    className={`space-y-3 transition-opacity ${
                      generateVideo ? 'opacity-100' : 'pointer-events-none opacity-45'
                    }`}
                  >
                    {/* Video Resolution */}
                    <div>
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Resolution</span>
                      <div
                        role="group"
                        aria-label="Video resolution"
                        data-testid="video-resolution-select"
                        className="flex flex-wrap gap-1"
                      >
                        {supportedVideoResolutions.map((res) => {
                          const active = mediaPrefs.video_resolution === res;
                          return (
                            <button
                              key={res}
                              type="button"
                              aria-pressed={active}
                              data-testid={`launcher-video-resolution-${res}`}
                              onClick={() =>
                                onUpdateMediaPrefs({ video_resolution: res as VideoResolution })
                              }
                              className={`rounded-lg border px-2.5 py-1 text-[11.5px] font-medium tabular-nums transition-colors ${
                                active
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {res}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* Video Aspect Ratio */}
                    <div>
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Aspect Ratio</span>
                      <div
                        role="group"
                        aria-label="Video aspect ratio"
                        data-testid="video-ratio-select"
                        className="flex flex-wrap gap-1"
                      >
                        {supportedVideoRatios.map((ratio) => {
                          const active = mediaPrefs.video_aspect_ratio === ratio;
                          return (
                            <button
                              key={ratio}
                              type="button"
                              aria-pressed={active}
                              data-testid={`video-ratio-${ratio}`}
                              onClick={() => onUpdateMediaPrefs({ video_aspect_ratio: ratio })}
                              className={`rounded-lg border px-2.5 py-1 font-mono text-[11px] font-medium tabular-nums transition-colors ${
                                active
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {ratio}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* Duration Selector (Model-aware) */}
                    <div>
                      <div className="mb-1 flex items-center justify-between text-[11px] text-[#A39E93]">
                        <span>Duration</span>
                        <span className="font-mono text-[#E8C96D] tabular-nums">
                          {mediaPrefs.video_duration_s}s (~${videoEstimateUsd.toFixed(2)})
                        </span>
                      </div>
                      <div
                        role="group"
                        aria-label="Video duration"
                        data-testid="video-duration-pills"
                        className="flex flex-wrap gap-1"
                      >
                        {videoDurationPills.map((d) => {
                          const active = mediaPrefs.video_duration_s === d;
                          return (
                            <button
                              key={d}
                              type="button"
                              aria-pressed={active}
                              data-testid={`launcher-video-duration-${d}`}
                              onClick={() => onUpdateMediaPrefs({ video_duration_s: d })}
                              className={`rounded-lg border px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums transition-colors ${
                                active
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {d}s
                            </button>
                          );
                        })}
                      </div>
                      {supportedVideoDurations.length > 6 && (
                        <input
                          type="range"
                          min={supportedVideoDurations[0] ?? 3}
                          max={supportedVideoDurations[supportedVideoDurations.length - 1] ?? 15}
                          step={1}
                          value={mediaPrefs.video_duration_s}
                          data-testid="launcher-video-duration-slider"
                          aria-label="Video duration in seconds"
                          onChange={(e) =>
                            onUpdateMediaPrefs({
                              video_duration_s: Number.parseInt(e.target.value, 10) || 4,
                            })
                          }
                          className="mt-1.5 h-1.5 w-full cursor-pointer accent-[#D4AF37]"
                        />
                      )}
                    </div>

                    {/* Audio & Music Toggle + Direction */}
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] text-[#A39E93]">Sound &amp; Music</span>
                        <button
                          type="button"
                          role="switch"
                          aria-checked={mediaPrefs.video_generate_audio}
                          data-testid="video-audio-toggle"
                          onClick={() =>
                            onUpdateMediaPrefs({
                              video_generate_audio: !mediaPrefs.video_generate_audio,
                            })
                          }
                          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                            mediaPrefs.video_generate_audio
                              ? 'border-[#34D399]/35 bg-[#34D399]/12 text-[#34D399]'
                              : 'border-[var(--border-strong)] bg-[#15151B] text-[#A39E93]'
                          }`}
                        >
                          {mediaPrefs.video_generate_audio ? (
                            <>
                              <Volume2 className="h-3 w-3" />
                              <span>With Sound &amp; Music</span>
                            </>
                          ) : (
                            <>
                              <VolumeX className="h-3 w-3" />
                              <span>Muted / Silent</span>
                            </>
                          )}
                        </button>
                      </div>
                      <p className="text-[10.5px] leading-snug text-[#6E6A61]">
                        {supportsAudioToggle
                          ? 'Native audio toggle supported directly by model.'
                          : hasNativeAudio
                            ? `${shortVideoModel} generates native audio by default; Muted adds a silent-atmosphere cue.`
                            : 'Silent video output.'}
                      </p>
                      <input
                        type="text"
                        value={mediaPrefs.video_audio_prompt}
                        data-testid="video-audio-prompt"
                        onChange={(e) => onUpdateMediaPrefs({ video_audio_prompt: e.target.value })}
                        placeholder="Sound direction — e.g. Ambient cinematic synth, no voiceover"
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] focus:border-[#D4AF37]/55 focus:outline-none"
                      />
                    </div>

                    {/* Framerate (FPS) */}
                    <div>
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Framerate (FPS)</span>
                      <div
                        role="group"
                        aria-label="Video framerate"
                        data-testid="video-fps-select"
                        className="grid grid-cols-3 gap-1"
                      >
                        {VIDEO_FPS_OPTIONS.map((opt) => {
                          const active = mediaPrefs.video_fps === opt.value;
                          return (
                            <button
                              key={opt.value}
                              type="button"
                              aria-pressed={active}
                              data-testid={`video-fps-${opt.value}`}
                              onClick={() =>
                                onUpdateMediaPrefs({ video_fps: opt.value as VideoFps })
                              }
                              className={`rounded-lg border px-1.5 py-1 text-[11px] font-medium tabular-nums transition-colors ${
                                active
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* Camera Motion */}
                    <label className="block">
                      <span className="mb-1 block text-[11px] text-[#A39E93]">Camera Motion</span>
                      <select
                        value={mediaPrefs.video_camera_motion}
                        data-testid="video-camera-motion-select"
                        onChange={(e) =>
                          onUpdateMediaPrefs({ video_camera_motion: e.target.value })
                        }
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 text-[11.5px] text-[#F6F4EF] focus:border-[#D4AF37]/55 focus:outline-none"
                      >
                        {VIDEO_CAMERA_MOTION_OPTIONS.map((opt) => (
                          <option key={opt.value || 'auto'} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </label>

                    {/* Video Negative Prompt + Seed */}
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <label className="block sm:col-span-2">
                        <span className="mb-1 block text-[11px] text-[#A39E93]">
                          Negative Prompt
                        </span>
                        <input
                          type="text"
                          value={mediaPrefs.video_negative_prompt}
                          data-testid="video-negative-prompt"
                          onChange={(e) =>
                            onUpdateMediaPrefs({ video_negative_prompt: e.target.value })
                          }
                          placeholder="Avoid flicker, jump cuts, morphing…"
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] focus:border-[#D4AF37]/55 focus:outline-none"
                        />
                      </label>
                      <label className="block">
                        <span className="mb-1 block text-[11px] text-[#A39E93]">Seed</span>
                        <input
                          type="number"
                          min={0}
                          value={mediaPrefs.video_seed ?? ''}
                          data-testid="video-seed"
                          onChange={(e) => {
                            const raw = e.target.value.trim();
                            if (!raw) {
                              onUpdateMediaPrefs({ video_seed: null });
                              return;
                            }
                            const parsed = Number.parseInt(raw, 10);
                            if (Number.isFinite(parsed) && parsed >= 0) {
                              onUpdateMediaPrefs({ video_seed: parsed });
                            }
                          }}
                          placeholder="Random"
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 font-mono text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] tabular-nums focus:border-[#D4AF37]/55 focus:outline-none"
                        />
                      </label>
                    </div>
                  </div>
                </section>
              </div>
            )}
          </div>
        </form>

        {/* Inline Error or Missing Key Notice */}
        {error && (
          <div
            role="alert"
            className="mt-3 rounded-xl border border-[#FB7185]/30 bg-[#FB7185]/10 px-4 py-2.5 text-[13px] text-[#FB7185]"
          >
            {error}
          </div>
        )}

        {activeKeyMissing && (
          <div
            data-testid="missing-key-banner"
            className="mt-3 rounded-xl border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-4 py-2.5 text-[12.5px] text-[#F59E0B]"
          >
            {modelPrefs.provider === 'gemini' ? (
              <>
                Google Gemini API key is not configured in <code className="font-mono">.env</code>.
                Add <code className="font-mono">OPENXAGENT_GEMINI_API_KEY</code> or switch to
                OpenRouter.
              </>
            ) : (
              <>
                OpenRouter API key is not configured in <code className="font-mono">.env</code>. Add{' '}
                <code className="font-mono">OPENXAGENT_OPENROUTER_API_KEY</code> to generate live posts.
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
              className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5 text-left transition-all duration-150 hover:border-[#D4AF37]/30 hover:bg-[var(--surface-card)]"
            >
              <span className="text-[11.5px] font-medium text-[#E8C96D]">{starter.label}</span>
              <p className="mt-1 line-clamp-3 text-[12.5px] leading-relaxed text-[var(--text-secondary)] group-hover:text-[var(--text-primary)]">
                {starter.text}
              </p>
            </button>
          ))}
        </div>

        <p className="mt-5 text-center text-[11.5px] text-[var(--text-muted)]">
          Press{' '}
          <kbd className="rounded border border-[var(--border-subtle)] bg-[var(--surface-card)] px-1 py-0.5 font-mono text-[10.5px]">
            ⌘↵
          </kbd>{' '}
          to launch
        </p>
      </div>
    </div>
  );
}
