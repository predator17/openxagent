import { useCallback, useEffect, useRef, useState } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { connectCampaignStream, humanizeNode } from '../api';
import type {
  ActivityLogItem,
  CampaignDetail,
  CampaignStatus,
  StreamEventMessage,
  ToastNotice,
} from '../types';

const MAX_LIVE_THINKING_CHARS = 24_000;
const MAX_ACTIVITY_LOG_ITEMS = 150;
const WS_CONNECT_GRACE_MS = 3500;
const FALLBACK_POLL_INTERVAL_MS = 2500;
const RECONNECT_BASE_DELAY_MS = 1000;
const RECONNECT_MAX_DELAY_MS = 10_000;
const MAX_RECONNECT_ATTEMPTS = 8;

const LIVE_ACTIVITY_TYPES = new Set<string>([
  'tool_call',
  'tool_progress',
  'tool_result',
  'llm_start',
  'llm_done',
  'retry_notice',
  'activity',
]);

function asRecord(value: unknown): Record<string, unknown> | undefined {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return undefined;
}

function extractActivityItem(evt: StreamEventMessage): ActivityLogItem {
  const data = asRecord(evt.data);
  const meta = evt.meta ?? asRecord(data?.meta) ?? {};
  const node =
    (typeof evt.node === 'string' && evt.node) ||
    (typeof data?.node === 'string' && data.node) ||
    null;
  const title =
    (typeof evt.title === 'string' && evt.title.trim()) ||
    (typeof data?.title === 'string' && data.title.trim()) ||
    (typeof evt.message === 'string' && evt.message.trim()) ||
    humanizeNode(node);
  const detail =
    (typeof evt.detail === 'string' && evt.detail) ||
    (typeof data?.detail === 'string' && data.detail) ||
    '';

  return {
    kind: evt.kind ?? evt.type,
    node,
    title,
    detail,
    meta,
    timestamp: evt.timestamp || new Date().toISOString(),
  };
}

function extractCampaignCostUsd(
  evt: StreamEventMessage,
  data?: Record<string, unknown>,
): number | undefined {
  if (typeof data?.total_usd === 'number' && Number.isFinite(data.total_usd)) {
    return data.total_usd;
  }
  if (typeof evt.cost_usd === 'number' && Number.isFinite(evt.cost_usd)) {
    return evt.cost_usd;
  }
  if (typeof data?.cost_usd === 'number' && Number.isFinite(data.cost_usd)) {
    return data.cost_usd;
  }
  const costObj = asRecord(data?.cost);
  if (typeof costObj?.total_usd === 'number' && Number.isFinite(costObj.total_usd)) {
    return costObj.total_usd;
  }
  return undefined;
}

function extractErrorMessage(
  evt: StreamEventMessage,
  data?: Record<string, unknown>,
): string | null {
  const candidates = [evt.error, evt.message, data?.error, data?.message];
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim()) {
      return candidate.trim();
    }
  }
  return null;
}

export interface UseCampaignStreamOptions {
  activeThreadId: string | null;
  isRunning: boolean;
  setActiveCampaign: Dispatch<SetStateAction<CampaignDetail | null>>;
  setGlobalSpendUsd: Dispatch<SetStateAction<number>>;
  setGlobalCapUsd: Dispatch<SetStateAction<number>>;
  loadCampaign: (threadId: string, forcePosts?: boolean) => Promise<void>;
  refreshCampaignList: () => Promise<void>;
  pushToast: (kind: ToastNotice['kind'], message: string) => void;
}

export interface UseCampaignStreamResult {
  wsConnected: boolean;
  liveThinking: string;
  liveActivityLog: ActivityLogItem[];
  liveCostUsd: number;
  runStartedAtMs: number;
  hydrateLiveFromDetail: (detail: CampaignDetail, resetStream: boolean) => void;
  resetLiveStream: () => void;
  startLiveRun: (detail?: CampaignDetail | null, opts?: { clearThinking?: boolean }) => void;
}

export function useCampaignStream({
  activeThreadId,
  isRunning,
  setActiveCampaign,
  setGlobalSpendUsd,
  setGlobalCapUsd,
  loadCampaign,
  refreshCampaignList,
  pushToast,
}: UseCampaignStreamOptions): UseCampaignStreamResult {
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [liveThinking, setLiveThinking] = useState<string>('');
  const [liveActivityLog, setLiveActivityLog] = useState<ActivityLogItem[]>([]);
  const [liveCostUsd, setLiveCostUsd] = useState<number>(0);
  const [runStartedAtMs, setRunStartedAtMs] = useState<number>(() => Date.now());
  const thinkingNodeRef = useRef<string | null>(null);

  const resetLiveStream = useCallback(() => {
    thinkingNodeRef.current = null;
    setLiveThinking('');
    setLiveActivityLog([]);
    setLiveCostUsd(0);
  }, []);

  const startLiveRun = useCallback(
    (detail?: CampaignDetail | null, opts?: { clearThinking?: boolean }) => {
      thinkingNodeRef.current = null;
      setLiveThinking(opts?.clearThinking ? '' : (detail?.live_thinking ?? ''));
      setLiveActivityLog(detail?.activity_log ?? []);
      setLiveCostUsd(detail?.cost?.total_usd ?? 0);
      setRunStartedAtMs(Date.now());
    },
    [],
  );

  const hydrateLiveFromDetail = useCallback((detail: CampaignDetail, resetStream: boolean) => {
    if (resetStream) {
      thinkingNodeRef.current = detail.active_node ?? null;
      setLiveThinking(detail.live_thinking ?? '');
      setLiveActivityLog(detail.activity_log ?? []);
      setLiveCostUsd(detail.cost?.total_usd ?? 0);
      if (detail.status === 'running') {
        setRunStartedAtMs(Date.now());
      }
      return;
    }
    if (typeof detail.live_thinking === 'string' && detail.live_thinking.length > 0) {
      setLiveThinking((prev) =>
        detail.live_thinking!.length >= prev.length ? detail.live_thinking! : prev,
      );
    }
    if (Array.isArray(detail.activity_log) && detail.activity_log.length > 0) {
      setLiveActivityLog((prev) =>
        detail.activity_log!.length >= prev.length ? detail.activity_log! : prev,
      );
    }
    if (typeof detail.cost?.total_usd === 'number') {
      setLiveCostUsd((prev) => Math.max(prev, detail.cost!.total_usd));
    }
  }, []);

  // Real-time WebSocket stream with exponential-backoff reconnect and zero periodic HTTP
  // polling while WS is open. Fallback polling runs ONLY while !wsConnected.
  useEffect(() => {
    if (!activeThreadId || !isRunning) {
      setWsConnected(false);
      return;
    }

    let disposed = false;
    let terminalReceived = false;
    let isWsOpen = false;
    let socketGen = 0;
    let reconnectAttempt = 0;
    let currentDisconnect: (() => void) | null = null;
    let fallbackPollId: number | null = null;
    let connectGraceTimer: number | null = null;
    let reconnectTimer: number | null = null;

    const clearFallbackPolling = () => {
      if (fallbackPollId !== null) {
        window.clearInterval(fallbackPollId);
        fallbackPollId = null;
      }
    };

    const clearConnectGraceTimer = () => {
      if (connectGraceTimer !== null) {
        window.clearTimeout(connectGraceTimer);
        connectGraceTimer = null;
      }
    };

    const clearReconnectTimer = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
    };

    const startFallbackPolling = () => {
      if (disposed || terminalReceived || isWsOpen || fallbackPollId !== null) return;
      fallbackPollId = window.setInterval(() => {
        if (disposed || terminalReceived || isWsOpen) {
          clearFallbackPolling();
          return;
        }
        void loadCampaign(activeThreadId, false);
        void refreshCampaignList();
      }, FALLBACK_POLL_INTERVAL_MS);
    };

    const scheduleReconnect = () => {
      if (disposed || terminalReceived || reconnectTimer !== null) return;
      if (reconnectAttempt >= MAX_RECONNECT_ATTEMPTS) return;
      const delayMs = Math.min(
        RECONNECT_MAX_DELAY_MS,
        RECONNECT_BASE_DELAY_MS * 2 ** reconnectAttempt,
      );
      reconnectAttempt += 1;
      reconnectTimer = window.setTimeout(() => {
        reconnectTimer = null;
        if (!disposed && !terminalReceived && !isWsOpen) {
          openSocket();
        }
      }, delayMs);
    };

    const openSocket = () => {
      if (disposed || terminalReceived) return;
      if (currentDisconnect) {
        const prevCleanup = currentDisconnect;
        currentDisconnect = null;
        prevCleanup();
      }

      const myGen = ++socketGen;
      let dropHandled = false;

      clearConnectGraceTimer();
      if (fallbackPollId === null) {
        connectGraceTimer = window.setTimeout(() => {
          connectGraceTimer = null;
          if (!disposed && !terminalReceived && !isWsOpen && myGen === socketGen) {
            startFallbackPolling();
          }
        }, WS_CONNECT_GRACE_MS);
      }

      const handleDrop = () => {
        if (disposed || dropHandled || myGen !== socketGen) return;
        dropHandled = true;
        isWsOpen = false;
        setWsConnected(false);
        clearConnectGraceTimer();
        if (currentDisconnect) {
          const cleanup = currentDisconnect;
          currentDisconnect = null;
          cleanup();
        }
        if (!terminalReceived) {
          startFallbackPolling();
          scheduleReconnect();
        }
      };

      currentDisconnect = connectCampaignStream(activeThreadId, {
        onOpen: () => {
          if (disposed || myGen !== socketGen) return;
          isWsOpen = true;
          reconnectAttempt = 0;
          setWsConnected(true);
          clearConnectGraceTimer();
          clearReconnectTimer();
          clearFallbackPolling();
        },
        onEvent: (evt) => {
          if (disposed || myGen !== socketGen) return;
          const data = asRecord(evt.data);

          if (evt.type === 'snapshot' || evt.type === 'state_update') {
            const snapStatus = (evt.status ?? data?.status) as CampaignStatus | undefined;
            const snapActiveNode =
              (typeof evt.node === 'string' && evt.node) ||
              (typeof data?.active_node === 'string' && data.active_node) ||
              undefined;
            const snapLastDone =
              typeof data?.last_completed_node === 'string'
                ? data.last_completed_node
                : undefined;
            const snapDegraded =
              typeof data?.x_search_degraded === 'boolean' ? data.x_search_degraded : undefined;
            const snapThinking =
              typeof data?.live_thinking === 'string' ? data.live_thinking : undefined;
            const snapLog = Array.isArray(data?.activity_log)
              ? (data.activity_log as ActivityLogItem[])
              : undefined;
            const snapCostUsd = extractCampaignCostUsd(evt, data);

            if (snapThinking !== undefined) {
              setLiveThinking(snapThinking.slice(-MAX_LIVE_THINKING_CHARS));
            }
            if (snapLog !== undefined && snapLog.length > 0) {
              setLiveActivityLog(snapLog.slice(-MAX_ACTIVITY_LOG_ITEMS));
            }
            if (typeof snapCostUsd === 'number') {
              setLiveCostUsd((prev) => Math.max(prev, snapCostUsd));
            }

            setActiveCampaign((prev) => {
              if (!prev) return prev;
              return {
                ...prev,
                active_node: snapActiveNode ?? prev.active_node,
                last_completed_node: snapLastDone ?? prev.last_completed_node,
                x_search_degraded: snapDegraded ?? prev.x_search_degraded,
                cost:
                  typeof snapCostUsd === 'number'
                    ? {
                        total_usd: snapCostUsd,
                        cap_usd: prev.cost?.cap_usd ?? prev.config?.budget_cap_usd ?? 5.0,
                        call_count: prev.cost?.call_count,
                        by_modality: prev.cost?.by_modality,
                      }
                    : prev.cost,
              };
            });

            // If backend already transitioned away from 'running' before WS attached, hydrate once!
            if (snapStatus && snapStatus !== 'running') {
              terminalReceived = true;
              clearReconnectTimer();
              clearFallbackPolling();
              void loadCampaign(activeThreadId, true);
              void refreshCampaignList();
            }
            return;
          }

          if (evt.type === 'thinking_delta') {
            const delta =
              typeof evt.delta === 'string'
                ? evt.delta
                : typeof data?.delta === 'string'
                  ? data.delta
                  : '';
            const nextNode = typeof evt.node === 'string' && evt.node ? evt.node : null;
            const switchedNode =
              nextNode !== null &&
              thinkingNodeRef.current !== null &&
              thinkingNodeRef.current !== nextNode;
            if (nextNode !== null) {
              thinkingNodeRef.current = nextNode;
            }
            if (delta) {
              setLiveThinking((prev) =>
                ((switchedNode ? '' : prev) + delta).slice(-MAX_LIVE_THINKING_CHARS),
              );
            }
            if (nextNode) {
              setActiveCampaign((prev) =>
                prev && prev.active_node !== nextNode ? { ...prev, active_node: nextNode } : prev,
              );
            }
            return;
          }

          if (evt.type === 'token_delta') {
            return;
          }

          if (LIVE_ACTIVITY_TYPES.has(evt.type)) {
            const item = extractActivityItem(evt);
            setLiveActivityLog((prev) => [...prev.slice(-(MAX_ACTIVITY_LOG_ITEMS - 1)), item]);

            const degradedFlag =
              typeof item.meta?.x_search_degraded === 'boolean'
                ? item.meta.x_search_degraded
                : typeof data?.x_search_degraded === 'boolean'
                  ? data.x_search_degraded
                  : undefined;
            const callCost =
              typeof item.meta?.cost_usd === 'number' && item.meta.cost_usd > 0
                ? item.meta.cost_usd
                : null;

            if (callCost !== null && evt.type === 'llm_done') {
              setLiveCostUsd((prev) => Number((prev + callCost).toFixed(6)));
            }

            if (degradedFlag !== undefined || (item.node && item.node !== 'supervisor')) {
              setActiveCampaign((prev) => {
                if (!prev) return prev;
                return {
                  ...prev,
                  active_node:
                    item.node && item.node !== 'supervisor' ? item.node : prev.active_node,
                  x_search_degraded:
                    degradedFlag !== undefined ? degradedFlag : prev.x_search_degraded,
                };
              });
            }
            return;
          }

          if (evt.type === 'node_start' && evt.node) {
            const startedNode = evt.node;
            if (startedNode.toLowerCase() !== 'supervisor') {
              thinkingNodeRef.current = startedNode;
              setLiveThinking('');
            }
            setActiveCampaign((prev) =>
              prev
                ? {
                    ...prev,
                    active_node: startedNode,
                    pipeline_events: [
                      ...(prev.pipeline_events ?? []),
                      {
                        type: evt.type,
                        node: startedNode,
                        message: evt.message,
                        timestamp: evt.timestamp || new Date().toISOString(),
                      },
                    ],
                  }
                : prev,
            );
            return;
          }

          if (evt.type === 'cost_tick') {
            const tickGlobal =
              typeof evt.global_spend_usd === 'number'
                ? evt.global_spend_usd
                : typeof data?.global_spend_usd === 'number'
                  ? data.global_spend_usd
                  : undefined;
            const tickGlobalCap =
              typeof data?.global_cap_usd === 'number' ? data.global_cap_usd : undefined;
            const tickCampaign = extractCampaignCostUsd(evt, data);
            const tickCampaignCap =
              typeof data?.cap_usd === 'number' ? data.cap_usd : undefined;

            if (typeof tickGlobal === 'number') {
              setGlobalSpendUsd(tickGlobal);
            }
            if (typeof tickGlobalCap === 'number') {
              setGlobalCapUsd(tickGlobalCap);
            }
            if (typeof tickCampaign === 'number') {
              setLiveCostUsd(tickCampaign);
              setActiveCampaign((prev) =>
                prev
                  ? {
                      ...prev,
                      cost: {
                        total_usd: tickCampaign,
                        cap_usd:
                          tickCampaignCap ??
                          prev.cost?.cap_usd ??
                          prev.config?.budget_cap_usd ??
                          5.0,
                        call_count: prev.cost?.call_count,
                        by_modality: prev.cost?.by_modality,
                      },
                    }
                  : prev,
              );
            }
            return;
          }

          if (evt.type === 'node_end') {
            const finishedNode = evt.node ?? undefined;
            setActiveCampaign((prev) =>
              prev
                ? {
                    ...prev,
                    last_completed_node:
                      finishedNode && finishedNode.toLowerCase() !== 'supervisor'
                        ? finishedNode
                        : prev.last_completed_node,
                    pipeline_events: [
                      ...(prev.pipeline_events ?? []),
                      {
                        type: evt.type,
                        node: finishedNode,
                        message: evt.message,
                        timestamp: evt.timestamp || new Date().toISOString(),
                      },
                    ],
                  }
                : prev,
            );
            if (finishedNode && finishedNode.toLowerCase() !== 'supervisor') {
              void loadCampaign(activeThreadId, false);
            }
            return;
          }

          if (evt.type === 'interrupt' || evt.type === 'done' || evt.type === 'error') {
            terminalReceived = true;
            clearReconnectTimer();
            clearFallbackPolling();
            void loadCampaign(activeThreadId, true);
            void refreshCampaignList();
            if (evt.type === 'error') {
              const errMsg = extractErrorMessage(evt, data);
              if (errMsg) {
                pushToast('error', errMsg);
              }
            }
          }
        },
        onError: handleDrop,
        onClose: handleDrop,
      });
    };

    openSocket();

    return () => {
      disposed = true;
      socketGen += 1;
      isWsOpen = false;
      setWsConnected(false);
      clearConnectGraceTimer();
      clearReconnectTimer();
      clearFallbackPolling();
      if (currentDisconnect) {
        const cleanup = currentDisconnect;
        currentDisconnect = null;
        cleanup();
      }
    };
  }, [
    activeThreadId,
    isRunning,
    setActiveCampaign,
    setGlobalSpendUsd,
    setGlobalCapUsd,
    loadCampaign,
    refreshCampaignList,
    pushToast,
  ]);

  return {
    wsConnected,
    liveThinking,
    liveActivityLog,
    liveCostUsd,
    runStartedAtMs,
    hydrateLiveFromDetail,
    resetLiveStream,
    startLiveRun,
  };
}
