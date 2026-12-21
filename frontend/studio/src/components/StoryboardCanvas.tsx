import { useEffect, useState } from 'react';
import {
  Film,
  Image as ImageIcon,
  Loader2,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
} from 'lucide-react';
import type { CampaignDetail, MediaAsset } from '../types';
import { AutoTextarea, CharRing } from './XThreadComposer';

const ASPECT_RATIOS = ['16:9', '1:1', '9:16'] as const;
const STYLE_PRESETS = ['Editorial', 'Minimal 3D', 'Data Graphic', 'Cinematic'] as const;

interface StoryboardCanvasProps {
  campaign: CampaignDetail;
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
  }) => Promise<void>;
  onPublishClick: () => void;
}

export function StoryboardCanvas({
  campaign,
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
  const [tweetIndex, setTweetIndex] = useState<number>(activeAsset?.attached_tweet_index ?? 0);
  const [creatingNew, setCreatingNew] = useState(false);

  useEffect(() => {
    if (!creatingNew && activeAsset) {
      setKind(activeAsset.kind);
      setPrompt(activeAsset.prompt || campaign.selected_topic?.title || campaign.demand);
      setAspectRatio(activeAsset.aspect_ratio || '16:9');
      setStyle(activeAsset.style || 'Editorial');
      setTweetIndex(activeAsset.attached_tweet_index ?? 0);
    }
  }, [activeAsset?.asset_id, creatingNew, campaign.selected_topic?.title, campaign.demand, activeAsset]);

  const handleStartNew = (newKind: 'image' | 'video') => {
    setCreatingNew(true);
    setKind(newKind);
    setPrompt(
      newKind === 'video'
        ? `4-second smooth editorial motion graphic illustrating: ${campaign.selected_topic?.title || campaign.demand}`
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
    });
    setCreatingNew(false);
  };

  const overLimit = posts.some((p) => p.length > 280);
  const safetyBlocked = campaign.safety?.recommended_action === 'block';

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
                  ? 'Rendering 4s clip with Veo 3.1 Lite…'
                  : 'Generating visual with Nano Banana 3…'}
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
                    ? 'New 4s Veo 3.1 Lite video'
                    : 'New Nano Banana 3 image'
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
            <span className="absolute top-3 left-3 rounded-full bg-black/70 px-2.5 py-1 text-[11px] font-medium text-zinc-200 backdrop-blur-sm">
              {activeAsset.kind === 'video' ? 'Veo 3.1 Lite · MP4' : 'Nano Banana 3'}
              {activeAsset.duration_s ? ` · ${activeAsset.duration_s}s` : ''}
            </span>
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
            onClick={() => handleStartNew('video')}
            className={`inline-flex h-14 items-center gap-1.5 rounded-xl border border-dashed px-3 text-[12px] font-medium transition-colors ${
              creatingNew && kind === 'video'
                ? 'border-[#1D9BF0] bg-[#1D9BF0]/10 text-[#1D9BF0]'
                : 'border-[var(--border-strong)] text-[var(--text-secondary)] hover:border-[#1D9BF0]/50 hover:text-[var(--text-primary)]'
            }`}
          >
            <Film className="h-3.5 w-3.5" />
            <span>4s Video</span>
            <span className="text-[10.5px] opacity-70 tabular-nums">~$0.12</span>
          </button>
        </div>

        {/* Prompt + Aspect Ratio + Style + Tweet Attachment Controls */}
        <div className="mt-5 space-y-4 rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Aspect Ratio Pills */}
            <div className="flex items-center gap-1.5">
              <span className="text-[11.5px] text-[var(--text-muted)]">Ratio</span>
              {ASPECT_RATIOS.map((r) => (
                <button
                  key={r}
                  type="button"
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

          {/* Style Presets */}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11.5px] text-[var(--text-muted)]">Style</span>
            {STYLE_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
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

          <div className="flex items-center justify-between gap-3">
            <span className="text-[11.5px] text-[var(--text-muted)]">
              {kind === 'video' ? 'Google Veo 3.1 Lite · 4s 720p' : 'Google Nano Banana 3 · 1K'}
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
