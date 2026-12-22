import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Brain,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  Coins,
  Image as ImageIcon,
  Radio,
  RefreshCw,
  Search,
  Shield,
  Sparkles,
  Video,
  Wrench,
} from 'lucide-react';
import {
  formatClockTime,
  formatElapsedClock,
  formatShortModelName,
  formatThinkingLabel,
  formatUsd,
  humanizeNode,
} from '../api';
import type { ActivityLogItem, CampaignDetail, HealthResponse } from '../types';

interface LiveActivityFeedProps {
  campaign: CampaignDetail;
  health?: HealthResponse | null;
  liveThinking: string;
  activityLog: ActivityLogItem[];
  wsConnected: boolean;
  liveCostUsd: number;
  runStartedAtMs: number;
  posts?: string[];
}

const PIPELINE_STAGES: ReadonlyArray<{
  id: string;
  label: string;
  nodes: readonly string[];
}> = [
  { id: 'scout', label: 'Scout', nodes: ['guard', 'scout'] },
  { id: 'angles', label: 'Angles', nodes: ['topic', 'topic_selector', 'topic_checkpoint'] },
  { id: 'research', label: 'Research', nodes: ['researcher'] },
  { id: 'write', label: 'Write', nodes: ['writer', 'editor'] },
  { id: 'visuals', label: 'Visuals', nodes: ['visual', 'visual_artist'] },
  { id: 'critic', label: 'Critic', nodes: ['critic'] },
  { id: 'safety', label: 'Safety', nodes: ['safety'] },
  { id: 'review', label: 'Review', nodes: ['human', 'human_checkpoint', 'publisher'] },
];

function stageIndexForNode(node?: string | null): number {
  if (!node) return -1;
  const lower = node.toLowerCase();
  return PIPELINE_STAGES.findIndex((stage) => stage.nodes.includes(lower));
}

function formatLatency(ms: unknown): string | null {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms <= 0) return null;
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return `${Math.round(ms)}ms`;
}

function renderActivityIcon(item: ActivityLogItem) {
  const kind = (item.kind || '').toLowerCase();
  const text = `${item.title} ${item.detail ?? ''} ${String(item.meta?.tool ?? '')} ${item.node ?? ''}`.toLowerCase();

  if (kind === 'retry_notice' || item.meta?.x_search_degraded === true) {
    return <AlertTriangle className="h-3.5 w-3.5 text-[#F59E0B]" aria-hidden="true" />;
  }
  if (kind === 'llm_start' || kind === 'llm_done') {
    return <Sparkles className="h-3.5 w-3.5 text-[#E8C96D]" aria-hidden="true" />;
  }
  if (text.includes('video') || text.includes('omni')) {
    return <Video className="h-3.5 w-3.5 text-[#E8C96D]" aria-hidden="true" />;
  }
  if (text.includes('image') || text.includes('nano') || text.includes('visual')) {
    return <ImageIcon className="h-3.5 w-3.5 text-[#E8C96D]" aria-hidden="true" />;
  }
  if (text.includes('search') || text.includes('trend') || text.includes('scout')) {
    return <Search className="h-3.5 w-3.5 text-[#E8C96D]" aria-hidden="true" />;
  }
  if (text.includes('safety') || text.includes('guard')) {
    return <Shield className="h-3.5 w-3.5 text-[#34D399]" aria-hidden="true" />;
  }
  if (kind === 'tool_progress') {
    return <RefreshCw className="h-3.5 w-3.5 animate-spin text-[#D4AF37]" aria-hidden="true" />;
  }
  if (kind === 'tool_call' || kind === 'tool_result') {
    return <Wrench className="h-3.5 w-3.5 text-[#A39E93]" aria-hidden="true" />;
  }
  return <Activity className="h-3.5 w-3.5 text-[#D4AF37]" aria-hidden="true" />;
}

export function LiveActivityFeed({
  campaign,
  health = null,
  liveThinking,
  activityLog,
  wsConnected,
  liveCostUsd,
  runStartedAtMs,
  posts = [],
}: LiveActivityFeedProps) {
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(() =>
    Math.max(0, Math.floor((Date.now() - runStartedAtMs) / 1000)),
  );
  const [thinkingExpanded, setThinkingExpanded] = useState(true);
  const [thinkingPaused, setThinkingPaused] = useState(false);

  const thinkingScrollRef = useRef<HTMLDivElement | null>(null);
  const thinkingAutoScrollRef = useRef(true);
  const feedScrollRef = useRef<HTMLDivElement | null>(null);
  const feedAutoScrollRef = useRef(true);

  // Live 1-second ticking elapsed timer
  useEffect(() => {
    setElapsedSeconds(Math.max(0, Math.floor((Date.now() - runStartedAtMs) / 1000)));
    const timer = window.setInterval(() => {
      setElapsedSeconds(Math.max(0, Math.floor((Date.now() - runStartedAtMs) / 1000)));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [runStartedAtMs]);

  // Auto-scroll thinking stream unless user scrolled up
  useEffect(() => {
    const el = thinkingScrollRef.current;
    if (!el || !thinkingExpanded || !thinkingAutoScrollRef.current) return;
    el.scrollTop = el.scrollHeight;
  }, [liveThinking, thinkingExpanded]);

  // Auto-scroll live activity feed unless user scrolled up
  useEffect(() => {
    const el = feedScrollRef.current;
    if (!el || !feedAutoScrollRef.current) return;
    el.scrollTop = el.scrollHeight;
  }, [activityLog.length]);

  const handleThinkingScroll = () => {
    const el = thinkingScrollRef.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 36;
    thinkingAutoScrollRef.current = nearBottom;
    setThinkingPaused(!nearBottom);
  };

  const handleFeedScroll = () => {
    const el = feedScrollRef.current;
    if (!el) return;
    feedAutoScrollRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 36;
  };

  const jumpThinkingToLive = () => {
    thinkingAutoScrollRef.current = true;
    setThinkingPaused(false);
    const el = thinkingScrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  };

  const { completedStageIndices, activeStageIndex } = useMemo(() => {
    const completed = new Set<number>();
    const events = campaign.pipeline_events ?? [];
    for (const ev of events) {
      if (ev.type === 'node_end' || ev.status === 'done') {
        const idx = stageIndexForNode(ev.node);
        if (idx >= 0) completed.add(idx);
      }
    }
    const lastDoneIdx = stageIndexForNode(campaign.last_completed_node);
    if (lastDoneIdx >= 0) {
      for (let i = 0; i <= lastDoneIdx; i += 1) completed.add(i);
    }
    if ((campaign.scout_signals?.length ?? 0) > 0) completed.add(0);
    if ((campaign.topic_alternatives?.length ?? 0) > 0 || campaign.selected_topic) {
      completed.add(0);
      completed.add(1);
    }
    if ((campaign.x_thread?.posts?.length ?? 0) > 0) completed.add(3);
    if ((campaign.media?.length ?? 0) > 0) completed.add(4);
    if (campaign.critic) completed.add(5);
    if (campaign.safety) completed.add(6);

    let activeIdx = stageIndexForNode(campaign.active_node);
    if (activeIdx < 0) {
      if (lastDoneIdx >= 0) {
        activeIdx = Math.min(PIPELINE_STAGES.length - 1, lastDoneIdx + 1);
      } else {
        const maxDone = completed.size > 0 ? Math.max(...completed) : -1;
        activeIdx = Math.min(PIPELINE_STAGES.length - 1, maxDone + 1);
      }
    }
    for (let i = 0; i < activeIdx; i += 1) {
      completed.add(i);
    }
    return { completedStageIndices: completed, activeStageIndex: activeIdx };
  }, [campaign]);

  const xSearchDegraded = Boolean(campaign.x_search_degraded);
  const grokLiveXActive = health?.x_search_backend === 'grok' && !xSearchDegraded;

  const visibleActivity = useMemo(
    () => activityLog.filter((item) => item.kind !== 'thinking_delta' && item.kind !== 'token_delta'),
    [activityLog],
  );

  const providerLabel = campaign.provider === 'gemini' ? 'Gemini' : 'OpenRouter';
  const shortModel = formatShortModelName(
    campaign.reasoning_model ?? campaign.config?.reasoning_model,
  );
  const shortThink = formatThinkingLabel(
    campaign.thinking_level ?? campaign.config?.thinking_level ?? 'max',
    true,
  );
  const displayCost = Math.max(liveCostUsd, campaign.cost?.total_usd ?? 0);

  return (
    <div
      className="flex-1 overflow-y-auto px-4 py-6 sm:px-8"
      data-testid="live-studio-console"
    >
      <div className="mx-auto max-w-[880px] space-y-5">
        {/* 1. Header, Live Clock, Model/Spend Telemetry & 8-Stage Stepper */}
        <section
          role="status"
          aria-live="polite"
          className="overflow-hidden rounded-2xl border border-[var(--border-strong)] bg-[var(--surface-panel)]"
        >
          <div className="h-[2px] w-full bg-gradient-to-r from-transparent via-[#D4AF37]/70 to-transparent" />
          <div className="p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2.5">
                  <span className="relative flex h-2.5 w-2.5 shrink-0" aria-hidden="true">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#D4AF37] opacity-75" />
                    <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-[#D4AF37]" />
                  </span>
                  <h1 className="truncate text-[16px] font-semibold tracking-tight text-[#F6F4EF]">
                    {campaign.selected_topic?.title || campaign.demand}
                  </h1>
                </div>
                <p className="mt-1 pl-5 text-[12.5px] text-[#A39E93]">
                  {humanizeNode(campaign.active_node)}…
                  <span className="ml-2 text-[11.5px] text-[#6E6A61]">
                    {wsConnected ? '· Streaming live' : '· Reconnecting stream'}
                  </span>
                </p>
              </div>

              {/* Telemetry Badges: Timer, Provider/Model/Thinking, Spend */}
              <div className="flex flex-wrap items-center gap-2">
                <span
                  data-testid="live-elapsed-timer"
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#D4AF37]/30 bg-[#15151B] px-3 py-1 font-mono text-[12px] font-medium text-[#F6F4EF] tabular-nums"
                  title="Elapsed run duration"
                >
                  <Clock className="h-3.5 w-3.5 text-[#D4AF37]" aria-hidden="true" />
                  <span>{formatElapsedClock(elapsedSeconds)}</span>
                </span>

                <span
                  data-testid="live-model-pill"
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#D4AF37]/28 bg-[#D4AF37]/12 px-3 py-1 text-[11.5px] font-medium text-[#E8C96D]"
                >
                  <Sparkles className="h-3 w-3" aria-hidden="true" />
                  <span>
                    {providerLabel} · {shortModel} · {shortThink}
                  </span>
                </span>

                <span
                  data-testid="live-spend-badge"
                  className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[#15151B] px-3 py-1 font-mono text-[12px] font-medium text-[#F6F4EF] tabular-nums"
                  title="Live campaign spend"
                >
                  <Coins className="h-3.5 w-3.5 text-[#E8C96D]" aria-hidden="true" />
                  <span>{formatUsd(displayCost, 4)}</span>
                </span>
              </div>
            </div>

            {/* Live X Search Status Indicator: Grok 4.7 Live X vs Degraded 401 Fallback */}
            {xSearchDegraded ? (
              <div
                data-testid="x-search-degraded-pill"
                className="mt-3.5 inline-flex items-center gap-2 rounded-full border border-[#F59E0B]/35 bg-[#F59E0B]/10 px-3 py-1 text-[11.5px] font-medium text-[#F59E0B]"
              >
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>X live search offline (401) · using model-estimated signals</span>
              </div>
            ) : grokLiveXActive ? (
              <div
                data-testid="live-grok-x-search-badge"
                className="mt-3.5 inline-flex items-center gap-2 rounded-full border border-[#D4AF37]/30 bg-[#D4AF37]/10 px-3 py-1 text-[11.5px] font-medium text-[#E8C96D]"
              >
                <Radio className="h-3.5 w-3.5 shrink-0 text-[#D4AF37]" aria-hidden="true" />
                <span>Grok 4.7 Live X</span>
              </div>
            ) : null}

            {/* 8-Stage Pipeline Stepper */}
            <ol
              aria-label="Pipeline stages"
              className="mt-5 grid grid-cols-4 gap-2 sm:grid-cols-8"
            >
              {PIPELINE_STAGES.map((stage, idx) => {
                const isActive = idx === activeStageIndex;
                const isDone = completedStageIndices.has(idx) && !isActive;
                return (
                  <li
                    key={stage.id}
                    data-testid={`live-stage-${stage.id}`}
                    aria-current={isActive ? 'step' : undefined}
                    className={`flex flex-col items-center gap-1.5 rounded-xl border px-2 py-2.5 text-center transition-all duration-200 ${
                      isActive
                        ? 'border-[#D4AF37]/60 bg-[#D4AF37]/12 shadow-[0_0_0_1px_rgba(212,175,55,0.2)]'
                        : isDone
                          ? 'border-[#34D399]/25 bg-[#15151B]/80'
                          : 'border-[var(--border-subtle)] bg-[#15151B]/40'
                    }`}
                  >
                    <span
                      className={`flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-semibold ${
                        isActive
                          ? 'bg-[#D4AF37] text-[#09090B] ring-4 ring-[#D4AF37]/20'
                          : isDone
                            ? 'bg-[#34D399]/18 text-[#34D399]'
                            : 'bg-[#1C1C24] text-[#6E6A61]'
                      }`}
                    >
                      {isDone ? (
                        <Check className="h-3 w-3" />
                      ) : isActive ? (
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#09090B]" />
                      ) : (
                        idx + 1
                      )}
                    </span>
                    <span
                      className={`text-[11px] font-medium ${
                        isActive
                          ? 'text-[#E8C96D]'
                          : isDone
                            ? 'text-[#F6F4EF]'
                            : 'text-[#6E6A61]'
                      }`}
                    >
                      {stage.label}
                    </span>
                  </li>
                );
              })}
            </ol>
          </div>
        </section>

        {/* 2. Live Model Thinking Stream Console */}
        <section
          data-testid="live-thinking-stream"
          className="overflow-hidden rounded-2xl border border-[#D4AF37]/28 bg-[#0D0D12]"
        >
          <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[#121218] px-4 py-2.5">
            <div className="flex min-w-0 items-center gap-2">
              <Brain className="h-4 w-4 shrink-0 text-[#E8C96D]" aria-hidden="true" />
              <span className="text-[12.5px] font-semibold tracking-tight text-[#E8C96D]">
                Model Thinking
              </span>
              {campaign.active_node && (
                <span className="rounded-full border border-[#D4AF37]/25 bg-[#D4AF37]/10 px-2 py-0.5 font-mono text-[10.5px] text-[#E8C96D]">
                  {campaign.active_node}
                </span>
              )}
              {liveThinking.length > 0 && (
                <span className="hidden font-mono text-[11px] text-[#6E6A61] tabular-nums sm:inline">
                  {liveThinking.length.toLocaleString()} chars
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              {thinkingPaused && thinkingExpanded && (
                <button
                  type="button"
                  onClick={jumpThinkingToLive}
                  className="rounded-full border border-[#D4AF37]/35 bg-[#D4AF37]/12 px-2.5 py-0.5 text-[11px] font-medium text-[#E8C96D] hover:bg-[#D4AF37]/20"
                >
                  Jump to live
                </button>
              )}
              <button
                type="button"
                data-testid="thinking-toggle-btn"
                aria-expanded={thinkingExpanded}
                onClick={() => setThinkingExpanded((v) => !v)}
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11.5px] font-medium text-[#A39E93] transition-colors hover:bg-[#1C1C24] hover:text-[#F6F4EF]"
              >
                <span>{thinkingExpanded ? 'Collapse' : 'Expand'}</span>
                {thinkingExpanded ? (
                  <ChevronUp className="h-3.5 w-3.5" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </button>
            </div>
          </div>

          {thinkingExpanded && (
            <div
              ref={thinkingScrollRef}
              onScroll={handleThinkingScroll}
              className="max-h-[250px] min-h-[96px] overflow-y-auto px-4 py-3.5 font-mono text-[12.5px] leading-[1.68] whitespace-pre-wrap break-words text-[#E8E4DA]"
            >
              {liveThinking ? (
                <>
                  <span>{liveThinking}</span>
                  <span
                    className="ml-1 inline-block h-3.5 w-1.5 animate-pulse rounded-[1px] bg-[#D4AF37] align-middle"
                    aria-hidden="true"
                  />
                </>
              ) : (
                <span className="text-[#6E6A61]">
                  Awaiting reasoning tokens from {shortModel} ({shortThink} thinking)…
                </span>
              )}
            </div>
          )}
        </section>

        {/* 3. Live Tool & Backend Activity Feed */}
        <section
          data-testid="live-activity-feed"
          className="overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)]"
        >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-2.5">
            <div className="flex items-center gap-2">
              <Activity className="h-3.5 w-3.5 text-[#D4AF37]" aria-hidden="true" />
              <h2 className="text-[12.5px] font-semibold text-[#F6F4EF]">
                Live Tool &amp; Pipeline Activity
              </h2>
            </div>
            <span className="rounded-full bg-[#15151B] px-2 py-0.5 font-mono text-[11px] text-[#A39E93] tabular-nums">
              {visibleActivity.length} event{visibleActivity.length === 1 ? '' : 's'}
            </span>
          </div>

          <div
            ref={feedScrollRef}
            onScroll={handleFeedScroll}
            className="max-h-[320px] overflow-y-auto divide-y divide-[var(--border-subtle)]"
          >
            {visibleActivity.length === 0 ? (
              <div className="px-4 py-7 text-center text-[12.5px] text-[#6E6A61]">
                Initializing pipeline nodes and tools…
              </div>
            ) : (
              visibleActivity.map((item, idx) => {
                const latencyLabel = formatLatency(item.meta?.latency_ms);
                const itemCost =
                  typeof item.meta?.cost_usd === 'number' && item.meta.cost_usd > 0
                    ? item.meta.cost_usd
                    : null;
                const isWarn =
                  item.kind === 'retry_notice' || item.meta?.x_search_degraded === true;

                return (
                  <div
                    key={`${item.timestamp ?? idx}-${idx}`}
                    data-testid="live-activity-item"
                    className={`flex items-start gap-3 px-4 py-2.5 text-[12.5px] ${
                      isWarn ? 'bg-[#F59E0B]/[0.04]' : ''
                    }`}
                  >
                    <span className="mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[#15151B]">
                      {renderActivityIcon(item)}
                    </span>

                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        {item.node && (
                          <span className="rounded bg-[#1C1C24] px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-[#A39E93]">
                            {item.node}
                          </span>
                        )}
                        <span className="font-medium text-[#F6F4EF]">{item.title}</span>
                      </div>
                      {item.detail && (
                        <p className="mt-0.5 text-[12px] leading-relaxed text-[#A39E93]">
                          {item.detail}
                        </p>
                      )}
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5 text-[11px] tabular-nums">
                      {latencyLabel && (
                        <span className="rounded-md bg-[#15151B] px-1.5 py-0.5 font-mono text-[#A39E93]">
                          {latencyLabel}
                        </span>
                      )}
                      {itemCost !== null && (
                        <span className="inline-flex items-center gap-1 rounded-md border border-[#D4AF37]/25 bg-[#D4AF37]/10 px-1.5 py-0.5 font-mono text-[#E8C96D]">
                          <Coins className="h-2.5 w-2.5" aria-hidden="true" />
                          {formatUsd(itemCost, 4)}
                        </span>
                      )}
                      {item.timestamp && (
                        <span className="font-mono text-[#6E6A61]">
                          {formatClockTime(item.timestamp)}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </section>

        {/* 4. Emerging Draft Preview when writer already finished during a running pipeline */}
        {posts.length > 0 && (
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)]/80 p-4">
            <p className="mb-2 text-[11.5px] font-medium tracking-wider text-[#A39E93] uppercase">
              Emerging X Thread ({posts.length} post{posts.length === 1 ? '' : 's'})
            </p>
            <div className="space-y-2">
              {posts.slice(0, 3).map((post, i) => (
                <p
                  key={i}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[#15151B] px-3 py-2 text-[13px] leading-relaxed text-[#F6F4EF]"
                >
                  <span className="mr-2 font-mono text-[11px] text-[#E8C96D]">{i + 1}.</span>
                  {post}
                </p>
              ))}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
