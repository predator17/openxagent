import { useEffect, useRef } from 'react';
import { AlertTriangle, Link2, Loader2, Send, X } from 'lucide-react';
import type { XConnectionStatus } from '../types';

interface PublishModalProps {
  open: boolean;
  posts: string[];
  mediaCount: number;
  imageCount?: number;
  videoCount?: number;
  publishing: boolean;
  xStatus: XConnectionStatus | null;
  onOpenXConnect: () => void;
  onCancel: () => void;
  onConfirmLivePublish: () => Promise<void>;
}

export function PublishModal({
  open,
  posts,
  mediaCount,
  imageCount = 0,
  videoCount = 0,
  publishing,
  xStatus,
  onOpenXConnect,
  onCancel,
  onConfirmLivePublish,
}: PublishModalProps) {
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    // Deliberate safety: focus Cancel, never auto-focus Live Publish
    cancelBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !publishing) onCancel();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, publishing, onCancel]);

  if (!open) return null;

  const previewText = posts[0] || '';
  const connectedHandle = xStatus?.username ? `@${xStatus.username.replace(/^@/, '')}` : null;
  const summaryParts: string[] = [
    `${posts.length} ${posts.length === 1 ? 'tweet' : 'tweets'}`,
  ];
  if (imageCount > 0) {
    summaryParts.push(`${imageCount} ${imageCount === 1 ? 'image' : 'images'}`);
  }
  if (videoCount > 0) {
    summaryParts.push(`${videoCount} ${videoCount === 1 ? 'video' : 'videos'}`);
  }
  if (imageCount === 0 && videoCount === 0 && mediaCount > 0) {
    summaryParts.push(`${mediaCount} ${mediaCount === 1 ? 'visual' : 'visuals'}`);
  }
  const hasMixedMedia = videoCount > 0 && imageCount > 0;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="presentation"
    >
      <div
        className="fixed inset-0 bg-black/70 backdrop-blur-[2px]"
        onClick={() => !publishing && onCancel()}
        aria-hidden="true"
      />

      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="publish-modal-title"
        data-testid="publish-confirm-modal"
        className="relative z-10 w-full max-w-[440px] rounded-2xl border border-[#D4AF37]/30 bg-[var(--surface-card)] p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2
              id="publish-modal-title"
              className="text-[16px] font-semibold text-[var(--text-primary)]"
            >
              Post {posts.length > 1 ? `${posts.length}-tweet thread` : 'post'} live to X?
            </h2>
            <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
              This will publish immediately to{' '}
              {connectedHandle ? (
                <span className="font-medium text-[#34D399]">{connectedHandle}</span>
              ) : (
                'your connected X account'
              )}
              {mediaCount > 0 ? ` with ${mediaCount} visual${mediaCount > 1 ? 's' : ''}` : ''}.
            </p>
          </div>
          <button
            type="button"
            disabled={publishing}
            onClick={onCancel}
            aria-label="Close confirmation"
            className="rounded-lg p-1 text-[var(--text-muted)] hover:bg-[var(--surface-elevated)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Rich Live Publish Media & Thread Summary */}
        <div
          data-testid="publish-modal-media-summary"
          className="mt-3.5 rounded-xl border border-[#D4AF37]/25 bg-[var(--surface-panel)]/90 px-3.5 py-2.5"
        >
          <div className="flex items-center justify-between gap-2 text-[12px] font-medium text-[#E8C96D] tabular-nums">
            <span>{summaryParts.join(' · ')}</span>
            {connectedHandle && (
              <span className="truncate font-mono text-[11px] text-[#34D399]">
                {connectedHandle}
              </span>
            )}
          </div>
          {hasMixedMedia && (
            <p
              data-testid="publish-modal-mixed-media-note"
              className="mt-1 text-[11px] leading-snug text-[var(--text-secondary)]"
            >
              Video attaches to Tweet #1; images distribute cleanly to remaining tweets per X API
              rules.
            </p>
          )}
        </div>

        {/* Non-blocking amber-gold note when live X credentials are not yet configured */}
        {!xStatus?.connected && (
          <div
            data-testid="publish-modal-x-warning"
            className="mt-4 rounded-xl border border-[#F59E0B]/35 bg-[#F59E0B]/10 p-3 text-[12px] leading-relaxed text-[#E8C96D]"
          >
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#F59E0B]" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p>
                  Live X API credentials are not configured yet — connect your X account or use
                  &apos;Open in X&apos; to post manually.
                </p>
                <button
                  type="button"
                  data-testid="publish-modal-connect-x-btn"
                  disabled={publishing}
                  onClick={onOpenXConnect}
                  className="mt-2 inline-flex items-center gap-1 text-[12px] font-semibold text-[#D4AF37] underline underline-offset-2 hover:text-[#E5C458] disabled:opacity-45"
                >
                  <Link2 className="h-3 w-3" aria-hidden="true" />
                  <span>Connect X Account</span>
                </button>
              </div>
            </div>
          </div>
        )}

        {/* First Tweet Preview */}
        <div className="mt-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5 text-[13.5px] leading-relaxed text-[var(--text-primary)]">
          <p className="line-clamp-4 whitespace-pre-wrap">{previewText}</p>
          {posts.length > 1 && (
            <p className="mt-2 text-[11.5px] text-[var(--text-muted)] tabular-nums">
              + {posts.length - 1} more tweet{posts.length > 2 ? 's' : ''} in thread
            </p>
          )}
        </div>

        <div className="mt-5 flex items-center justify-end gap-2.5">
          <button
            ref={cancelBtnRef}
            type="button"
            data-testid="cancel-live-publish-btn"
            disabled={publishing}
            onClick={onCancel}
            className="rounded-full border border-[var(--border-strong)] px-4 py-2 text-[13px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-elevated)]"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={publishing}
            onClick={() => void onConfirmLivePublish()}
            data-testid="confirm-live-publish-btn"
            className="inline-flex items-center gap-1.5 rounded-full bg-[#D4AF37] px-4 py-2 text-[13px] font-semibold text-[#09090B] hover:bg-[#E5C458] disabled:opacity-50"
          >
            {publishing ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>Posting…</span>
              </>
            ) : (
              <>
                <Send className="h-3.5 w-3.5" />
                <span>Confirm &amp; Post to X</span>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
