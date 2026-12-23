import { useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { formatRelativeTime, formatShortModelName } from '../api';
import type {
  CampaignSummary,
  HealthResponse,
  StudioModelPreferences,
  XConnectionStatus,
} from '../types';

interface SidebarProps {
  open: boolean;
  campaigns: CampaignSummary[];
  activeThreadId: string | null;
  health: HealthResponse | null;
  modelPrefs: StudioModelPreferences;
  xStatus: XConnectionStatus | null;
  onOpenXConnect: () => void;
  onNewPost: () => void;
  onSelectCampaign: (threadId: string) => void;
  onDeleteCampaign: (threadId: string) => Promise<void>;
}

function statusDotClass(status: CampaignSummary['status']): string {
  switch (status) {
    case 'running':
      return 'bg-[#D4AF37] animate-pulse';
    case 'interrupted':
      return 'bg-[#F59E0B]';
    case 'awaiting_topic':
    case 'awaiting_review':
      return 'bg-[#E8C96D]';
    case 'approved':
    case 'published':
      return 'bg-[#34D399]';
    case 'failed':
    case 'capped':
      return 'bg-[#FB7185]';
    default:
      return 'bg-[#6E6A61]';
  }
}

function statusMetaText(c: CampaignSummary): string {
  if (c.status === 'running') return 'Generating…';
  if (c.status === 'interrupted') return 'Interrupted · resumable';
  if (c.status === 'awaiting_topic') return 'Pick an angle';
  if (c.status === 'failed') return 'Failed · resumable';
  if (c.status === 'capped') return 'Budget cap · resumable';
  const parts: string[] = [];
  if (c.tweet_count && c.tweet_count > 0) {
    parts.push(c.tweet_count === 1 ? '1 post' : `${c.tweet_count} tweets`);
  }
  if (c.media_count && c.media_count > 0) {
    parts.push(c.media_count === 1 ? '1 visual' : `${c.media_count} visuals`);
  }
  if (c.status === 'published') parts.push('Posted');
  return parts.length > 0 ? parts.join(' · ') : 'Draft';
}

export function Sidebar({
  open,
  campaigns,
  activeThreadId,
  health,
  modelPrefs,
  xStatus,
  onOpenXConnect,
  onNewPost,
  onSelectCampaign,
  onDeleteCampaign,
}: SidebarProps) {
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  if (!open) return null;

  const handleDeleteClick = async (e: React.MouseEvent, threadId: string) => {
    e.stopPropagation();
    if (confirmingId !== threadId) {
      setConfirmingId(threadId);
      return;
    }
    setDeletingId(threadId);
    try {
      await onDeleteCampaign(threadId);
    } finally {
      setDeletingId(null);
      setConfirmingId(null);
    }
  };

  return (
    <aside
      aria-label="Campaigns"
      className="flex w-[240px] shrink-0 flex-col border-r border-[var(--border-subtle)] bg-[var(--surface-panel)]"
    >
      {/* Primary "+ New X Post" Action */}
      <div className="p-3">
        <button
          type="button"
          onClick={onNewPost}
          data-testid="new-x-post-btn"
          className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#D4AF37]/30 bg-[var(--surface-card)] px-3 py-2 text-[13px] font-medium text-[var(--text-primary)] transition-all duration-150 hover:border-[#D4AF37]/55 hover:bg-[var(--surface-hover)]"
        >
          <Plus className="h-4 w-4 text-[#D4AF37]" />
          <span>New X Post</span>
        </button>
      </div>

      {/* Campaign List */}
      <div className="flex-1 overflow-y-auto px-2 pb-3">
        <div className="px-2 pb-1.5 pt-1 text-[11px] font-medium tracking-wider text-[var(--text-muted)] uppercase">
          Recent Posts
        </div>

        {campaigns.length === 0 ? (
          <div className="px-2.5 py-6 text-center text-[12.5px] leading-relaxed text-[var(--text-muted)]">
            No posts yet. Start a thread or single post to see it here.
          </div>
        ) : (
          <ul className="space-y-0.5" role="list">
            {campaigns.map((item) => {
              const isSelected = item.thread_id === activeThreadId;
              const isConfirming = confirmingId === item.thread_id;
              const displayTitle = (item.title?.trim() || item.demand || 'Untitled post').slice(
                0,
                68,
              );
              const isInterrupted = item.status === 'interrupted';

              return (
                <li key={item.thread_id} className="group relative">
                  <div
                    role="button"
                    tabIndex={0}
                    data-testid={`sidebar-campaign-${item.thread_id}`}
                    onClick={() => {
                      setConfirmingId(null);
                      onSelectCampaign(item.thread_id);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setConfirmingId(null);
                        onSelectCampaign(item.thread_id);
                      }
                    }}
                    className={`flex w-full cursor-pointer items-start gap-2.5 rounded-lg border px-2.5 py-2 text-left transition-colors duration-150 ${
                      isSelected
                        ? 'border-[#D4AF37]/28 bg-[var(--surface-card)] text-[var(--text-primary)]'
                        : 'border-transparent text-[var(--text-secondary)] hover:bg-[var(--surface-card)]/60 hover:text-[var(--text-primary)]'
                    }`}
                  >
                    <span
                      className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${statusDotClass(item.status)}`}
                      aria-hidden="true"
                    />
                    <div className="min-w-0 flex-1 pr-6">
                      <p className="truncate text-[13px] font-medium leading-snug text-[var(--text-primary)]">
                        {displayTitle}
                      </p>
                      <p
                        className={`mt-0.5 flex items-center gap-1.5 truncate text-[11.5px] tabular-nums ${
                          isInterrupted ? 'text-[#F59E0B]' : 'text-[var(--text-muted)]'
                        }`}
                      >
                        <span className="truncate">{statusMetaText(item)}</span>
                        <span aria-hidden="true" className="text-[var(--text-muted)]">
                          ·
                        </span>
                        <span className="shrink-0 text-[var(--text-muted)]">
                          {formatRelativeTime(item.updated_at || item.created_at)}
                        </span>
                      </p>
                    </div>
                  </div>

                  {/* Hover delete button */}
                  <button
                    type="button"
                    data-testid={`delete-campaign-${item.thread_id}`}
                    onClick={(e) => void handleDeleteClick(e, item.thread_id)}
                    onBlur={() => {
                      if (isConfirming) setConfirmingId(null);
                    }}
                    disabled={deletingId === item.thread_id}
                    aria-label={isConfirming ? 'Confirm delete post' : 'Delete post'}
                    title={isConfirming ? 'Click again to delete' : 'Delete'}
                    className={`absolute top-2 right-1.5 inline-flex h-6 items-center justify-center rounded-md px-1 text-[11px] transition-opacity duration-150 ${
                      isConfirming
                        ? 'bg-[#FB7185]/20 text-[#FB7185] opacity-100'
                        : 'text-[var(--text-muted)] opacity-0 hover:bg-[#FB7185]/10 hover:text-[#FB7185] group-hover:opacity-100 focus:opacity-100'
                    }`}
                  >
                    {isConfirming ? 'Delete?' : <Trash2 className="h-3.5 w-3.5" />}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* Quiet Connection Status Footer */}
      <div className="border-t border-[var(--border-subtle)] px-3.5 py-2.5 text-[11.5px] text-[var(--text-muted)]">
        <div className="flex items-center justify-between gap-2">
          {(() => {
            const isGemini = modelPrefs.provider === 'gemini';
            const ready = isGemini
              ? (health?.providers?.gemini?.configured ?? health?.gemini_configured ?? false)
              : (health?.providers?.openrouter?.configured ??
                health?.openrouter_configured ??
                true);
            const label = ready
              ? `${formatShortModelName(modelPrefs.reasoning_model)} ready`
              : isGemini
                ? 'Gemini key missing'
                : 'OpenRouter key missing';
            return (
              <span className="flex min-w-0 items-center gap-1.5">
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                    ready ? 'bg-[#34D399]' : 'bg-[#F59E0B]'
                  }`}
                />
                <span className="truncate">{label}</span>
              </span>
            );
          })()}
          <button
            type="button"
            data-testid="sidebar-x-status-btn"
            onClick={onOpenXConnect}
            className={`inline-flex max-w-[112px] shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium transition-colors ${
              xStatus?.connected
                ? 'text-[#34D399] hover:bg-[#34D399]/10'
                : 'text-[#E8C96D] hover:bg-[#D4AF37]/12'
            }`}
            title={
              xStatus?.connected
                ? 'X account connected — click to manage'
                : 'Connect X account for live publishing'
            }
          >
            {xStatus?.connected && (
              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#34D399]" aria-hidden="true" />
            )}
            <span className="truncate">
              {xStatus?.connected
                ? xStatus.username
                  ? `@${xStatus.username.replace(/^@/, '')}`
                  : 'X Connected'
                : 'Connect X'}
            </span>
          </button>
        </div>
      </div>
    </aside>
  );
}
