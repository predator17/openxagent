import { useEffect, useRef } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Bookmark,
  Check,
  Heart,
  Loader2,
  Maximize2,
  MessageCircle,
  Plus,
  RefreshCw,
  Repeat2,
  Share,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { humanizeNode } from '../api';
import type { CampaignDetail, MediaAsset } from '../types';

const X_LIMIT = 280;

interface CharRingProps {
  count: number;
  testId?: string;
}

export function CharRing({ count, testId }: CharRingProps) {
  const remaining = X_LIMIT - count;
  const pct = Math.min(1, count / X_LIMIT);
  const radius = 9;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - pct);

  const isOver = count > X_LIMIT;
  const isWarn = !isOver && count >= 250;

  const strokeColor = isOver ? '#F43F5E' : isWarn ? '#F59E0B' : '#1D9BF0';

  return (
    <div
      className="inline-flex items-center gap-1.5"
      data-testid={testId}
      title={`${count} / ${X_LIMIT} characters`}
      aria-label={`${count} of ${X_LIMIT} characters`}
    >
      {(isWarn || isOver) && (
        <span
          className={`text-[11.5px] font-semibold tabular-nums ${
            isOver ? 'text-rose-400' : 'text-amber-400'
          }`}
        >
          {remaining}
        </span>
      )}
      <svg className="h-5 w-5 -rotate-90" viewBox="0 0 24 24" aria-hidden="true">
        <circle
          cx="12"
          cy="12"
          r={radius}
          fill="none"
          stroke="currentColor"
          strokeWidth="2.2"
          className="text-[var(--border-strong)]"
        />
        <circle
          cx="12"
          cy="12"
          r={radius}
          fill="none"
          stroke={strokeColor}
          strokeWidth="2.2"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          strokeLinecap="round"
        />
      </svg>
    </div>
  );
}

interface AutoTextareaProps {
  value: string;
  onChange: (val: string) => void;
  placeholder?: string;
  testId?: string;
  ariaLabel: string;
  compact?: boolean;
}

export function AutoTextarea({
  value,
  onChange,
  placeholder,
  testId,
  ariaLabel,
  compact = false,
}: AutoTextareaProps) {
  const ref = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.max(el.scrollHeight, compact ? 52 : 68)}px`;
  }, [value, compact]);

  return (
    <textarea
      ref={ref}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      data-testid={testId}
      aria-label={ariaLabel}
      rows={compact ? 2 : 3}
      className={`w-full resize-none overflow-hidden bg-transparent text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none ${
        compact ? 'text-[14px] leading-relaxed' : 'text-[15.5px] leading-[1.52]'
      }`}
    />
  );
}

interface XThreadComposerProps {
  campaign: CampaignDetail;
  posts: string[];
  saveState: 'saved' | 'saving' | 'dirty';
  regeneratingAssetId: string | null;
  onUpdatePost: (index: number, value: string) => void;
  onAddPost: () => void;
  onRemovePost: (index: number) => void;
  onMovePost: (index: number, direction: -1 | 1) => void;
  onPolishTweet: (index: number) => void;
  onExpandMedia: (assetId: string) => void;
  onRegenerateAsset: (asset: MediaAsset) => Promise<void>;
}

function mediaForTweet(media: MediaAsset[], tweetIndex: number, totalTweets: number): MediaAsset[] {
  return media.filter((asset) => {
    const target = asset.attached_tweet_index;
    if (typeof target === 'number' && target >= 0 && target < totalTweets) {
      return target === tweetIndex;
    }
    return tweetIndex === 0;
  });
}

export function XThreadComposer({
  campaign,
  posts,
  saveState,
  regeneratingAssetId,
  onUpdatePost,
  onAddPost,
  onRemovePost,
  onMovePost,
  onPolishTweet,
  onExpandMedia,
  onRegenerateAsset,
}: XThreadComposerProps) {
  const isRunning = campaign.status === 'running';
  const media = campaign.media ?? [];
  const hasContent = posts.length > 0;

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-8">
      <div className="mx-auto max-w-[640px]">
        {/* Calm Running Progress Banner */}
        {isRunning && (
          <div
            role="status"
            aria-live="polite"
            className="mb-5 flex items-center gap-3 rounded-2xl border border-[#1D9BF0]/30 bg-[#1D9BF0]/8 px-4 py-3 text-[13px] text-[var(--text-primary)]"
          >
            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[#1D9BF0]" />
            <div className="min-w-0 flex-1">
              <p className="font-medium">{humanizeNode(campaign.active_node)}…</p>
              <p className="truncate text-[12px] text-[var(--text-secondary)]">
                Your X thread will appear here automatically as each step completes.
              </p>
            </div>
          </div>
        )}

        {/* Error / Budget Capped Callout */}
        {(campaign.status === 'failed' || campaign.status === 'capped') && campaign.error && (
          <div
            role="alert"
            className="mb-5 rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-[13px] text-rose-400"
          >
            <p className="font-medium">
              {campaign.status === 'capped' ? 'Budget cap reached' : 'Generation paused on error'}
            </p>
            <p className="mt-0.5 opacity-90">{campaign.error}</p>
          </div>
        )}

        {/* Thread Header Meta */}
        <div className="mb-4 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <h1 className="truncate text-[16px] font-semibold tracking-tight text-[var(--text-primary)]">
              {campaign.selected_topic?.title || campaign.demand}
            </h1>
            <p className="mt-0.5 text-[12px] text-[var(--text-muted)] tabular-nums">
              {posts.length === 1 ? 'Single X post' : `${posts.length}-post X thread`}
              {media.length > 0 ? ` · ${media.length} visual${media.length > 1 ? 's' : ''}` : ''}
            </p>
          </div>

          <div
            className="inline-flex shrink-0 items-center gap-1.5 text-[12px] text-[var(--text-muted)]"
            data-testid="save-status"
          >
            {saveState === 'saving' ? (
              <>
                <Loader2 className="h-3 w-3 animate-spin" />
                <span>Saving…</span>
              </>
            ) : saveState === 'dirty' ? (
              <span>Editing…</span>
            ) : (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-500" />
                <span>Saved</span>
              </>
            )}
          </div>
        </div>

        {/* Empty/Skeleton state while waiting for first draft */}
        {!hasContent ? (
          <div className="space-y-4 rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-6">
            <div className="flex items-start gap-3">
              <div className="h-10 w-10 shrink-0 animate-pulse rounded-full bg-[var(--surface-card)]" />
              <div className="flex-1 space-y-2.5 pt-1">
                <div className="h-3 w-32 animate-pulse rounded bg-[var(--surface-card)]" />
                <div className="h-3.5 w-full animate-pulse rounded bg-[var(--surface-card)]" />
                <div className="h-3.5 w-5/6 animate-pulse rounded bg-[var(--surface-card)]" />
                <div className="h-3.5 w-2/3 animate-pulse rounded bg-[var(--surface-card)]" />
              </div>
            </div>
          </div>
        ) : (
          /* Authentic Connected X Thread Timeline */
          <div
            className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)]"
            data-testid="x-thread-composer"
          >
            {posts.map((postText, idx) => {
              const isLast = idx === posts.length - 1;
              const attached = mediaForTweet(media, idx, posts.length);
              const images = attached.filter((m) => m.kind === 'image').slice(0, 4);
              const videos = attached.filter((m) => m.kind === 'video');
              const isOver = postText.length > X_LIMIT;

              return (
                <div
                  key={idx}
                  data-testid={`tweet-card-${idx}`}
                  className={`group relative flex gap-3.5 px-4 py-4 sm:px-5 ${
                    !isLast ? 'border-b border-[var(--border-subtle)]/50' : ''
                  } ${isOver ? 'bg-rose-500/[0.03]' : ''}`}
                >
                  {/* Left Avatar + Vertical Connector Line */}
                  <div className="flex flex-col items-center">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[var(--surface-card)] border border-[var(--border-strong)] text-[14px] font-bold text-[var(--text-primary)] select-none">
                      𝕏
                    </div>
                    {!isLast && (
                      <div
                        className="mt-2 w-[2px] flex-1 rounded-full bg-[var(--border-strong)]"
                        aria-hidden="true"
                      />
                    )}
                  </div>

                  {/* Right Tweet Body */}
                  <div className="min-w-0 flex-1">
                    {/* Handle + Index + Quiet Hover Actions */}
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 text-[13.5px]">
                        <span className="font-semibold text-[var(--text-primary)]">You</span>
                        <span className="text-[var(--text-muted)]">@pred17ator</span>
                        {posts.length > 1 && (
                          <span className="rounded-full bg-[var(--surface-card)] px-1.5 py-0.2 text-[11px] font-medium text-[var(--text-muted)] tabular-nums">
                            {idx + 1}/{posts.length}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-1 opacity-100 transition-opacity sm:opacity-0 sm:group-focus-within:opacity-100 sm:group-hover:opacity-100">
                        <button
                          type="button"
                          data-testid={`tweet-polish-btn-${idx}`}
                          onClick={() => onPolishTweet(idx)}
                          title="Polish this tweet with AI"
                          className="inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[11.5px] text-[var(--text-muted)] hover:bg-[var(--surface-card)] hover:text-[#1D9BF0]"
                        >
                          <Sparkles className="h-3 w-3" />
                          <span className="hidden sm:inline">Polish</span>
                        </button>
                        {posts.length > 1 && (
                          <>
                            <button
                              type="button"
                              disabled={idx === 0}
                              data-testid={`tweet-move-up-${idx}`}
                              onClick={() => onMovePost(idx, -1)}
                              aria-label={`Move tweet ${idx + 1} up`}
                              className="inline-flex h-6 w-6 items-center justify-center rounded-md text-[var(--text-muted)] hover:bg-[var(--surface-card)] hover:text-[var(--text-primary)] disabled:opacity-30"
                            >
                              <ArrowUp className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              disabled={isLast}
                              data-testid={`tweet-move-down-${idx}`}
                              onClick={() => onMovePost(idx, 1)}
                              aria-label={`Move tweet ${idx + 1} down`}
                              className="inline-flex h-6 w-6 items-center justify-center rounded-md text-[var(--text-muted)] hover:bg-[var(--surface-card)] hover:text-[var(--text-primary)] disabled:opacity-30"
                            >
                              <ArrowDown className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              data-testid={`tweet-remove-${idx}`}
                              onClick={() => onRemovePost(idx)}
                              aria-label={`Remove tweet ${idx + 1}`}
                              className="inline-flex h-6 w-6 items-center justify-center rounded-md text-[var(--text-muted)] hover:bg-rose-500/10 hover:text-rose-400"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </>
                        )}
                      </div>
                    </div>

                    {/* Inline Auto-Resizing Editable Tweet */}
                    <AutoTextarea
                      value={postText}
                      onChange={(val) => onUpdatePost(idx, val)}
                      placeholder={idx === 0 ? 'Write your hook…' : 'Continue the thread…'}
                      testId={`tweet-textarea-${idx}`}
                      ariaLabel={`Tweet ${idx + 1} text`}
                    />

                    {/* Inline Authentic X Media Grid (1–4 Nano Banana 3 PNGs) */}
                    {images.length > 0 && (
                      <div
                        className={`mt-2.5 grid gap-1.5 overflow-hidden rounded-2xl border border-[var(--border-subtle)] ${
                          images.length === 1
                            ? 'grid-cols-1'
                            : images.length === 2
                              ? 'grid-cols-2'
                              : 'grid-cols-2'
                        }`}
                      >
                        {images.map((img, mIdx) => {
                          const isRegenerating = regeneratingAssetId === img.asset_id;
                          const spanTall = images.length === 3 && mIdx === 0;
                          return (
                            <div
                              key={img.asset_id}
                              className={`group/media relative overflow-hidden bg-[var(--surface-card)] ${
                                images.length === 1
                                  ? 'aspect-video'
                                  : spanTall
                                    ? 'row-span-2 aspect-[4/5]'
                                    : 'aspect-[16/10]'
                              }`}
                            >
                              <img
                                src={img.url}
                                alt={img.prompt || 'Generated X visual'}
                                className={`h-full w-full object-cover transition-transform duration-200 group-hover/media:scale-[1.01] ${
                                  isRegenerating ? 'opacity-40 blur-[1px]' : ''
                                }`}
                              />
                              {isRegenerating && (
                                <div className="absolute inset-0 flex items-center justify-center bg-black/40">
                                  <Loader2 className="h-5 w-5 animate-spin text-white" />
                                </div>
                              )}
                              <div className="absolute right-2 bottom-2 flex items-center gap-1.5 opacity-0 transition-opacity duration-150 group-hover/media:opacity-100 focus-within:opacity-100">
                                <button
                                  type="button"
                                  data-testid={`inline-media-expand-${mIdx}`}
                                  onClick={() => onExpandMedia(img.asset_id)}
                                  className="inline-flex items-center gap-1 rounded-full bg-black/75 px-2.5 py-1 text-[11.5px] font-medium text-white backdrop-blur-sm hover:bg-black/90"
                                >
                                  <Maximize2 className="h-3 w-3" />
                                  <span>Storyboard</span>
                                </button>
                                <button
                                  type="button"
                                  data-testid={`inline-media-regen-${mIdx}`}
                                  disabled={Boolean(regeneratingAssetId)}
                                  onClick={() => void onRegenerateAsset(img)}
                                  className="inline-flex items-center gap-1 rounded-full bg-black/75 px-2.5 py-1 text-[11.5px] font-medium text-white backdrop-blur-sm hover:bg-black/90 disabled:opacity-50"
                                >
                                  <RefreshCw className="h-3 w-3" />
                                  <span>Regen</span>
                                </button>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {/* Inline Google Omni 1.2 Flash Native HTML5 Video */}
                    {videos.map((vid) => {
                      const isRegenerating = regeneratingAssetId === vid.asset_id;
                      return (
                        <div
                          key={vid.asset_id}
                          className="group/media relative mt-2.5 overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-black"
                        >
                          <video
                            src={vid.url}
                            controls
                            playsInline
                            preload="metadata"
                            className={`max-h-[360px] w-full ${isRegenerating ? 'opacity-40' : ''}`}
                          />
                          <div className="absolute top-2 right-2 flex items-center gap-1.5 opacity-0 transition-opacity group-hover/media:opacity-100 focus-within:opacity-100">
                            <button
                              type="button"
                              onClick={() => onExpandMedia(vid.asset_id)}
                              className="inline-flex items-center gap-1 rounded-full bg-black/75 px-2.5 py-1 text-[11.5px] font-medium text-white backdrop-blur-sm hover:bg-black/90"
                            >
                              <Maximize2 className="h-3 w-3" />
                              <span>Storyboard</span>
                            </button>
                            <button
                              type="button"
                              disabled={Boolean(regeneratingAssetId)}
                              onClick={() => void onRegenerateAsset(vid)}
                              className="inline-flex items-center gap-1 rounded-full bg-black/75 px-2.5 py-1 text-[11.5px] font-medium text-white backdrop-blur-sm hover:bg-black/90 disabled:opacity-50"
                            >
                              <RefreshCw className="h-3 w-3" />
                              <span>Regen</span>
                            </button>
                          </div>
                        </div>
                      );
                    })}

                    {/* Authentic Minimal X Action Bar + 280-char Ring */}
                    <div className="mt-3 flex items-center justify-between pt-1">
                      <div
                        className="flex items-center gap-6 text-[var(--text-muted)]/60 select-none"
                        aria-hidden="true"
                      >
                        <MessageCircle className="h-4 w-4" />
                        <Repeat2 className="h-4 w-4" />
                        <Heart className="h-4 w-4" />
                        <Bookmark className="h-4 w-4" />
                        <Share className="h-4 w-4" />
                      </div>
                      <CharRing count={postText.length} testId={`char-ring-${idx}`} />
                    </div>
                  </div>
                </div>
              );
            })}

            {/* Add Tweet Footer */}
            {posts.length < 25 && (
              <div className="border-t border-[var(--border-subtle)] px-5 py-3">
                <button
                  type="button"
                  onClick={onAddPost}
                  data-testid="add-tweet-btn"
                  className="inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-[13px] font-medium text-[#1D9BF0] transition-colors hover:bg-[#1D9BF0]/10"
                >
                  <Plus className="h-4 w-4" />
                  <span>Add tweet to thread</span>
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
