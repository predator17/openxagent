import { useEffect, useState } from 'react';
import {
  Film,
  Image as ImageIcon,
  Loader2,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  Volume2,
} from 'lucide-react';
import { estimateOmniVideoUsd, formatShortModelName } from '../api';
import type {
  CampaignDetail,
  MediaAsset,
  StudioModelPreferences,
  VideoResolution,
} from '../types';
import { AutoTextarea, CharRing } from './XThreadComposer';

const ASPECT_RATIOS = ['16:9', '1:1', '9:16'] as const;
const STYLE_PRESETS = ['Editorial', 'Minimal 3D', 'Data Graphic', 'Cinematic'] as const;
const VIDEO_RESOLUTIONS: readonly VideoResolution[] = ['360p', '720p', '1080p'];
const VIDEO_DURATIONS = [3, 4, 6, 8] as const;

function slugify(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, '-');
}

interface StoryboardCanvasProps {
  campaign: CampaignDetail;
  modelPrefs: StudioModelPreferences;
  posts: string[];
  selectedAssetId: string | null;
  onSelectAsset: (assetId: string) => void;
  regenerating: boolean;
  dryRun: boolean;
  onToggleDryRun: (v: boolean) => void;
  publishing: boolean;
  onUpdatePost: (index: number, value: string) => void;
  onAttachAssetToTweet: (assetId: string, tweetIndex: number) => void;
  onRegenerateMedia: (payload: {
    asset_id?: string;
    kind: 'image' | 'video';
    prompt: string;
    aspect_ratio: string;
    style: string;
    attached_tweet_index: number;
    resolution?: VideoResolution;
    duration_s?: number;
  }) => Promise<void>;
  onPublishClick: () => void;
}

export function StoryboardCanvas({
  campaign,
  modelPrefs,
  posts,
  selectedAssetId,
  onSelectAsset,
  regenerating,
  dryRun,
  onToggleDryRun,
  publishing,
  onUpdatePost,
  onAttachAssetToTweet,
  onRegenerateMedia,
  onPublishClick,
}: StoryboardCanvasProps) {
  const media = campaign.media ?? [];
  const activeAsset: MediaAsset | null =
    media.find((m) => m.asset_id === selectedAssetId) ?? media[0] ?? null;

  const [kind, setKind] = useState<'image' | 'video'>(activeAsset?.kind ?? 'image');
  const [prompt, setPrompt] = useState(
    activeAsset?.prompt || campaign.selected_topic?.title || campaign.demand || '',
  );
  const [aspectRatio, setAspectRatio] = useState<string>(activeAsset?.aspect_ratio || '16:9');
  const [style, setStyle] = useState<string>(activeAsset?.style || 'Editorial');
  const [resolution, setResolution] = useState<VideoResolution>(
    campaign.config?.video_resolution ?? '720p',
  );
  const [durationS, setDurationS] = useState<number>(campaign.config?.video_duration_s ?? 4);
  const [tweetIndex, setTweetIndex] = useState<number>(activeAsset?.attached_tweet_index ?? 0);
  const [creatingNew, setCreatingNew] = useState(false);

  useEffect(() => {
    if (!creatingNew && activeAsset) {
      setKind(activeAsset.kind);
      setPrompt(activeAsset.prompt || campaign.selected_topic?.title || campaign.demand);
      setAspectRatio(activeAsset.aspect_ratio || '16:9');
      setStyle(activeAsset.style || 'Editorial');
      if (activeAsset.duration_s) {
        setDurationS(Math.max(3, Math.min(15, Math.round(activeAsset.duration_s))));
      }
      setTweetIndex(activeAsset.attached_tweet_index ?? 0);
    }
  }, [activeAsset?.asset_id, creatingNew, campaign.selected_topic?.title, campaign.demand, activeAsset]);

  const handleStartNew = (newKind: 'image' | 'video') => {
    setCreatingNew(true);
    setKind(newKind);
    setPrompt(
      newKind === 'video'
        ? `${durationS}-second smooth editorial motion graphic with synchronized sound illustrating: ${campaign.selected_topic?.title || campaign.demand}`
        : `Clean editorial illustration for X post about: ${campaign.selected_topic?.title || campaign.demand}`,
    );
    setAspectRatio('16:9');
    setTweetIndex(0);
  };

  const handleRunGenerate = async () => {
    if (!prompt.trim() || regenerating) return;
    await onRegenerateMedia({
      asset_id: creatingNew ? undefined : activeAsset?.asset_id,
      kind,
      prompt: prompt.trim(),
      aspect_ratio: aspectRatio,
      style,
      attached_tweet_index: tweetIndex,
      ...(kind === 'video' ? { resolution, duration_s: durationS } : {}),
    });
    setCreatingNew(false);
  };

  const overLimit = posts.some((p) => p.length > 280);
  const safetyBlocked = campaign.safety?.recommended_action === 'block';
  const videoEstimateUsd = estimateOmniVideoUsd(durationS, resolution);
  const videoModelLabel =
    modelPrefs.video_model.includes('omni-1.2-flash')
      ? 'Google Omni 1.2 Flash'
      : formatShortModelName(modelPrefs.video_model);
  const imageModelLabel =
    modelPrefs.image_model.includes('nano-banana-3')
      ? 'Google Nano Banana 3'
      : formatShortModelName(modelPrefs.image_model);

  return (
    <div
      className="flex flex-1 flex-col overflow-hidden lg:flex-row"
      data-testid="storyboard-canvas"
    >
      {/* Left 55%: Large Visual Hero Canvas & Creative Controls */}
      <section className="flex flex-1 flex-col overflow-y-auto border-b border-[var(--border-subtle)] p-4 sm:p-6 lg:w-[55%] lg:flex-none lg:border-r lg:border-b-0">
        {/* Hero Media Stage */}
        <div className="relative flex min-h-[300px] items-center justify-center overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[#050507] sm:min-h-[360px]">
          {regenerating ? (
            <div className="flex flex-col items-center gap-3 text-center">
              <Loader2 className="h-7 w-7 animate-spin text-[#1D9BF0]" />
              <p className="text-[13.5px] font-medium text-zinc-200">
                {kind === 'video'
                  ? `Rendering ${durationS}s ${resolution} clip with ${videoModelLabel}…`
                  : `Generating visual with ${imageModelLabel}…`}
              </p>
            </div>
          ) : !creatingNew && activeAsset ? (
            activeAsset.kind === 'video' ? (
              <video
                key={activeAsset.url}
                src={activeAsset.url}
                controls
                playsInline
                className="max-h-[420px] w-full object-contain"
              />
            ) : (
              <img
                src={activeAsset.url}
                alt={activeAsset.prompt || 'Visual preview'}
                className="max-h-[420px] w-full object-contain"
              />
            )
          ) : (
            <div className="flex flex-col items-center gap-2 px-6 text-center text-zinc-400">
              {kind === 'video' ? (
                <Film className="h-8 w-8 opacity-60" />
              ) : (
                <ImageIcon className="h-8 w-8 opacity-60" />
              )}
              <p className="text-[13.5px] font-medium text-zinc-200">
                {creatingNew
                  ? kind === 'video'
                    ? `New ${durationS}s ${videoModelLabel} video`
                    : `New ${imageModelLabel} image`
                  : 'No visuals yet'}
              </p>
              <p className="max-w-sm text-[12px] text-zinc-500">
                Tune the prompt, aspect ratio, and style preset below to generate media for your X
                thread.
              </p>
            </div>
          )}

          {/* Subtle Model Tag */}
          {!creatingNew && activeAsset && (
            <div className="absolute top-3 left-3 flex items-center gap-1.5">
              <span className="rounded-full bg-black/70 px-2.5 py-1 text-[11px] font-medium text-zinc-200 backdrop-blur-sm">
                {activeAsset.kind === 'video' ? `${videoModelLabel} · MP4` : 'Nano Banana 3'}
                {activeAsset.duration_s ? ` · ${activeAsset.duration_s}s` : ''}
              </span>
              {activeAsset.kind === 'video' && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2 py-1 text-[10.5px] font-medium text-emerald-300 backdrop-blur-sm">
                  <Volume2 className="h-3 w-3" />
                  Native Audio
                </span>
              )}
            </div>
          )}
        </div>

        {/* Thumbnail Strip + Add Buttons */}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {media.map((item, idx) => {
            const selected = !creatingNew && activeAsset?.asset_id === item.asset_id;
            return (
              <button
                key={item.asset_id}
                type="button"
                data-testid={`storyboard-thumb-${idx}`}
                onClick={() => {
                  setCreatingNew(false);
                  onSelectAsset(item.asset_id);
                }}
                aria-label={`Select visual ${idx + 1}`}
                className={`relative h-14 w-20 overflow-hidden rounded-xl border transition-all ${
                  selected
                    ? 'border-[#1D9BF0] ring-2 ring-[#1D9BF0]/30'
                    : 'border-[var(--border-subtle)] opacity-75 hover:opacity-100'
                }`}
              >
                {item.kind === 'video' ? (
                  <div className="flex h-full w-full items-center justify-center bg-zinc-900 text-zinc-300">
                    <Film className="h-4 w-4" />
                  </div>
                ) : (
                  <img src={item.url} alt="" className="h-full w-full object-cover" />
                )}
                <span className="absolute right-1 bottom-1 rounded bg-black/75 px-1 text-[10px] font-medium text-white tabular-nums">
                  #{((item.attached_tweet_index ?? 0) + 1)}
                </span>
              </button>
            );
          })}

          <button
            type="button"
            data-testid="storyboard-add-image-btn"
            onClick={() => handleStartNew('image')}
            className={`inline-flex h-14 items-center gap-1.5 rounded-xl border border-dashed px-3 text-[12px] font-medium transition-colors ${
              creatingNew && kind === 'image'
                ? 'border-[#1D9BF0] bg-[#1D9BF0]/10 text-[#1D9BF0]'
                : 'border-[var(--border-strong)] text-[var(--text-secondary)] hover:border-[#1D9BF0]/50 hover:text-[var(--text-primary)]'
            }`}
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Add Image</span>
          </button>

          <button
            type="button"
            data-testid="storyboard-add-video-btn"
            onClick={() => handleStartNew('video')}
            className={`inline-flex h-14 items-center gap-1.5 rounded-xl border border-dashed px-3 text-[12px] font-medium transition-colors ${
              creatingNew && kind === 'video'
                ? 'border-[#1D9BF0] bg-[#1D9BF0]/10 text-[#1D9BF0]'
                : 'border-[var(--border-strong)] text-[var(--text-secondary)] hover:border-[#1D9BF0]/50 hover:text-[var(--text-primary)]'
            }`}
          >
            <Film className="h-3.5 w-3.5" />
            <span>Omni 1.2 Video</span>
            <span className="text-[10.5px] opacity-70 tabular-nums">
              ~${videoEstimateUsd.toFixed(2)}
            </span>
          </button>
        </div>

        {/* Prompt + Aspect Ratio + Resolution/Duration (Video) + Style + Tweet Attachment Controls */}
        <div className="mt-5 space-y-4 rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Aspect Ratio Pills */}
            <div className="flex items-center gap-1.5">
              <span className="text-[11.5px] text-[var(--text-muted)]">Ratio</span>
              {ASPECT_RATIOS.map((r) => (
                <button
                  key={r}
                  type="button"
                  data-testid={`aspect-ratio-${r}`}
                  onClick={() => setAspectRatio(r)}
                  className={`rounded-lg border px-2 py-1 text-[11.5px] font-medium tabular-nums transition-colors ${
                    aspectRatio === r
                      ? 'border-[#1D9BF0]/50 bg-[#1D9BF0]/12 text-[#1D9BF0]'
                      : 'border-[var(--border-subtle)] bg-[var(--surface-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {r}
                </button>
              ))}
            </div>

            {/* Attach to Tweet Selector */}
            <label className="flex items-center gap-2 text-[12px] text-[var(--text-secondary)]">
              <span className="text-[11.5px] text-[var(--text-muted)]">Attach to</span>
              <select
                value={tweetIndex}
                data-testid="attach-tweet-select"
                onChange={(e) => {
                  const nextIdx = Number.parseInt(e.target.value, 10);
                  setTweetIndex(nextIdx);
                  if (!creatingNew && activeAsset) {
                    onAttachAssetToTweet(activeAsset.asset_id, nextIdx);
                  }
                }}
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[12px] font-medium text-[var(--text-primary)]"
              >
                {posts.map((_, idx) => (
                  <option key={idx} value={idx}>
                    Tweet #{idx + 1}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {/* Omni 1.2 Flash Video Controls: Resolution + Duration + Native Audio Badge */}
          {kind === 'video' && (
            <div
              data-testid="omni-video-controls"
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)]/60 px-3 py-2"
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11.5px] text-[var(--text-muted)]">Resolution</span>
                {VIDEO_RESOLUTIONS.map((res) => (
                  <button
                    key={res}
                    type="button"
                    data-testid={`video-resolution-${res}`}
                    onClick={() => setResolution(res)}
                    className={`rounded-md border px-2 py-0.5 text-[11.5px] font-medium tabular-nums transition-colors ${
                      resolution === res
                        ? 'border-[#1D9BF0]/50 bg-[#1D9BF0]/12 text-[#1D9BF0]'
                        : 'border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    {res}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2.5">
                <label className="flex items-center gap-1.5 text-[11.5px] text-[var(--text-muted)]">
                  <span>Duration</span>
                  <select
                    value={durationS}
                    data-testid="video-duration-select"
                    onChange={(e) => setDurationS(Number.parseInt(e.target.value, 10) || 4)}
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2 py-0.5 text-[11.5px] font-medium text-[var(--text-primary)] tabular-nums"
                  >
                    {VIDEO_DURATIONS.map((d) => (
                      <option key={d} value={d}>
                        {d}s
                      </option>
                    ))}
                  </select>
                </label>

                <span
                  data-testid="omni-audio-badge"
                  className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[11px] font-medium text-emerald-400"
                >
                  <Volume2 className="h-3 w-3" />
                  <span>Native audio</span>
                </span>
              </div>
            </div>
          )}

          {/* Style Presets */}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11.5px] text-[var(--text-muted)]">Style</span>
            {STYLE_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
                data-testid={`style-preset-${slugify(preset)}`}
                onClick={() => setStyle(preset)}
                className={`rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition-colors ${
                  style === preset
                    ? 'border-[var(--text-primary)] bg-[var(--text-primary)] text-[var(--surface-canvas)]'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {preset}
              </button>
            ))}
          </div>

          {/* Visual Prompt Textarea */}
          <div>
            <label
              htmlFor="storyboard-prompt"
              className="mb-1.5 block text-[11.5px] font-medium text-[var(--text-muted)]"
            >
              Visual prompt
            </label>
            <textarea
              id="storyboard-prompt"
              data-testid="storyboard-prompt-input"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              rows={3}
              placeholder="Describe the scene, lighting, composition, or data graphic…"
              className="w-full resize-none rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-3 text-[13.5px] leading-relaxed text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#1D9BF0]/60 focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <span
              data-testid="storyboard-model-estimate"
              className="text-[11.5px] text-[var(--text-muted)] tabular-nums"
            >
              {kind === 'video'
                ? `${videoModelLabel} · ~$${videoEstimateUsd.toFixed(2)} · ${durationS}s ${resolution} w/ audio`
                : `${imageModelLabel} · 1K (~$0.03)`}
            </span>
            <button
              type="button"
              disabled={regenerating || !prompt.trim()}
              onClick={() => void handleRunGenerate()}
              data-testid="storyboard-regenerate-btn"
              className="inline-flex items-center gap-1.5 rounded-full bg-[#1D9BF0] px-4 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-[#1A8CD8] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {regenerating ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Generating…</span>
                </>
              ) : creatingNew ? (
                <>
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>Generate {kind === 'video' ? 'Video' : 'Image'}</span>
                </>
              ) : (
                <>
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>Regenerate</span>
                </>
              )}
            </button>
          </div>
        </div>
      </section>

      {/* Right 45%: Synced Compact X Thread Stack + Quick Publish Footer */}
      <section className="flex flex-1 flex-col overflow-hidden bg-[var(--surface-canvas)] lg:w-[45%]">
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-3">
          <h2 className="text-[13px] font-semibold text-[var(--text-primary)]">
            Synced X Thread ({posts.length})
          </h2>
          <span className="text-[11.5px] text-[var(--text-muted)]">Edits auto-save live</span>
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto p-4 sm:p-5">
          {posts.map((postText, idx) => {
            const isLinked = !creatingNew && (activeAsset?.attached_tweet_index ?? 0) === idx;
            const attachedCount = media.filter((m) => (m.attached_tweet_index ?? 0) === idx).length;
            return (
              <div
                key={idx}
                data-testid={`storyboard-tweet-${idx}`}
                className={`rounded-2xl border p-3.5 transition-colors ${
                  isLinked
                    ? 'border-[#1D9BF0]/50 bg-[var(--surface-panel)]'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-panel)]/80'
                }`}
              >
                <div className="mb-1.5 flex items-center justify-between text-[11.5px]">
                  <span className="font-medium text-[var(--text-secondary)]">
                    Tweet #{idx + 1}
                    {isLinked && (
                      <span className="ml-2 rounded-full bg-[#1D9BF0]/15 px-2 py-0.5 text-[10.5px] text-[#1D9BF0]">
                        Showing visual
                      </span>
                    )}
                  </span>
                  <div className="flex items-center gap-2">
                    {attachedCount > 0 && (
                      <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                        {attachedCount} attached
                      </span>
                    )}
                    <CharRing count={postText.length} />
                  </div>
                </div>
                <AutoTextarea
                  value={postText}
                  onChange={(val) => onUpdatePost(idx, val)}
                  testId={`storyboard-tweet-textarea-${idx}`}
                  ariaLabel={`Storyboard tweet ${idx + 1}`}
                  compact
                />
              </div>
            );
          })}
        </div>

        {/* Quick Publish Footer */}
        <div className="flex items-center justify-between gap-3 border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] px-5 py-3">
          <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px] text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={dryRun}
              onChange={(e) => onToggleDryRun(e.target.checked)}
              className="h-3.5 w-3.5 accent-[#1D9BF0]"
            />
            <span>Dry-Run Check</span>
          </label>

          <button
            type="button"
            disabled={publishing || overLimit || safetyBlocked || posts.length === 0}
            onClick={onPublishClick}
            data-testid="storyboard-publish-btn"
            className="inline-flex items-center gap-1.5 rounded-full bg-[#1D9BF0] px-4 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-[#1A8CD8] disabled:cursor-not-allowed disabled:opacity-45"
          >
            {publishing ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Send className="h-3.5 w-3.5" />
            )}
            <span>{dryRun ? 'Verify X Dry-Run' : 'Post Thread to X'}</span>
          </button>
        </div>
      </section>
    </div>
  );
}
