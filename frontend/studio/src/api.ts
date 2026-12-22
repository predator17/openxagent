import type {
  BudgetResponse,
  CampaignDetail,
  CampaignListResponse,
  CatalogModelItem,
  CreateCampaignRequest,
  CreateCampaignResponse,
  HealthResponse,
  MediaRegenerateRequest,
  MediaRegenerateResponse,
  ProviderModelsResponse,
  ProviderName,
  ResumeCampaignRequest,
  StreamEventMessage,
  StudioModelPreferences,
  ThinkingLevel,
  VideoResolution,
  XConnectionStatus,
  XDisconnectResponse,
  XOAuthStartOptions,
  XOAuthStartResponse,
  XSaveCredentialsRequest,
  XVerifyResponse,
} from './types';

export const DEFAULT_PREFS_BY_PROVIDER: Record<ProviderName, StudioModelPreferences> = {
  openrouter: {
    provider: 'openrouter',
    reasoning_model: 'google/gemini-4-neon',
    image_model: 'google/gemini-nano-banana-3',
    video_model: 'google/gemini-omni-1.2-flash',
    thinking_level: 'max',
  },
  gemini: {
    provider: 'gemini',
    reasoning_model: 'gemini-4-neon',
    image_model: 'gemini-nano-banana-3',
    video_model: 'gemini-omni-1.2-flash',
    thinking_level: 'max',
  },
};

export const THINKING_LEVEL_OPTIONS: ReadonlyArray<{
  value: ThinkingLevel;
  label: string;
  shortLabel: string;
}> = [
  { value: 'minimal', label: 'Minimal', shortLabel: 'Min' },
  { value: 'low', label: 'Low', shortLabel: 'Low' },
  { value: 'medium', label: 'Medium', shortLabel: 'Med' },
  { value: 'high', label: 'High', shortLabel: 'High' },
  { value: 'xhigh', label: 'XHigh', shortLabel: 'XHigh' },
  { value: 'max', label: 'Maximum', shortLabel: 'Max' },
];

export const OMNI_VIDEO_RATES_PER_SEC: Record<VideoResolution, number> = {
  '360p': 0.023172,
  '480p': 0.034752,
  '720p': 0.069504,
  '1080p': 0.104256,
  '4K': 0.208512,
};

export function estimateOmniVideoUsd(durationS: number, resolution: VideoResolution): number {
  const rate = OMNI_VIDEO_RATES_PER_SEC[resolution] ?? OMNI_VIDEO_RATES_PER_SEC['720p'];
  const clamped = Math.max(3, Math.min(30, Math.round(durationS)));
  return Number((rate * clamped).toFixed(4));
}

export function formatThinkingLabel(level: ThinkingLevel, short = false): string {
  const match = THINKING_LEVEL_OPTIONS.find((o) => o.value === level);
  if (!match) return short ? 'Max' : 'Maximum';
  return short ? match.shortLabel : match.label;
}

export function formatShortModelName(modelId: string | undefined | null): string {
  if (!modelId) return 'Neon';
  const bare = modelId.replace(/^google\//, '').replace(/^openrouter\//, '');
  const known: Record<string, string> = {
    'gemini-4-neon': 'Neon',
    'gemini-4-hydrogen': 'Hydrogen',
    'gemini-4-carbon': 'Carbon',
    'gemini-4-argon': 'Argon',
    'gemini-4-helium': 'Helium',
    'gemini-helium': 'Helium',
    'gemini-nano-banana-3': 'Nano Banana 3',
    'gemini-nano-banana-2.1': 'Nano Banana 2.1',
    'gemini-omni-1.2-flash': 'Omni 1.2 Flash',
    'gemini-omni-1.1-flash': 'Omni 1.1 Flash',
  };
  if (known[bare]) return known[bare]!;
  const tail = modelId.includes('/') ? modelId.split('/').slice(-1)[0]! : modelId;
  return tail.length > 22 ? `${tail.slice(0, 21)}…` : tail;
}

export function formatContextLength(tokens?: number | null): string | null {
  if (!tokens || !Number.isFinite(tokens) || tokens <= 0) return null;
  if (tokens >= 1_000_000) {
    const m = tokens / 1_000_000;
    return `${m >= 10 ? Math.round(m) : Number(m.toFixed(1))}M ctx`;
  }
  if (tokens >= 1_000) {
    return `${Math.round(tokens / 1_000)}K ctx`;
  }
  return `${tokens} ctx`;
}

const EFFORT_RANK: Record<string, number> = {
  none: 0,
  minimal: 1,
  low: 2,
  medium: 3,
  high: 4,
  xhigh: 5,
  max: 6,
};

export function resolveEffectiveThinkingEffort(
  requested: ThinkingLevel,
  model?: CatalogModelItem | null,
  provider: ProviderName = 'openrouter',
): string {
  const supported = (model?.supported_efforts ?? []).map((e) => e.toLowerCase());
  const effectiveSupported =
    provider === 'gemini' ? supported.filter((e) => e !== 'max') : supported;

  if (effectiveSupported.length > 0) {
    if (effectiveSupported.includes(requested)) {
      return requested;
    }
    const reqRank = EFFORT_RANK[requested] ?? 6;
    const sorted = [...effectiveSupported].sort(
      (a, b) => (EFFORT_RANK[b] ?? -1) - (EFFORT_RANK[a] ?? -1),
    );
    const lowerOrEq = sorted.find((e) => (EFFORT_RANK[e] ?? -1) <= reqRank);
    return lowerOrEq ?? sorted[sorted.length - 1] ?? 'high';
  }

  const bare = (model?.id ?? '').replace(/^google\//, '').toLowerCase();
  if (requested === 'max') {
    if (model?.max_effort) return model.max_effort;
    if (
      bare.includes('gemini-4-neon') ||
      bare.includes('gemini-4-hydrogen') ||
      bare.includes('helium')
    ) {
      return 'xhigh';
    }
    if (
      bare.includes('gemini-4-carbon') ||
      bare.includes('gemini-4-argon') ||
      bare.includes('gemini-3')
    ) {
      return 'high';
    }
    return provider === 'gemini' ? 'xhigh' : 'max';
  }
  return requested;
}

export function mapPrefsToProvider(
  prefs: StudioModelPreferences,
  targetProvider: ProviderName,
  catalog?: ProviderModelsResponse | null,
): StudioModelPreferences {
  const defaults = DEFAULT_PREFS_BY_PROVIDER[targetProvider];
  const mapOne = (
    currentId: string,
    list: CatalogModelItem[] | undefined,
    fallback: string,
  ): string => {
    const bare = currentId.replace(/^google\//, '');
    const candidate =
      targetProvider === 'gemini' ? bare : currentId.includes('/') ? currentId : `google/${bare}`;
    if (list && list.length > 0) {
      const exact = list.find((m) => m.id === candidate);
      if (exact) return exact.id;
      const byBare = list.find((m) => m.id.replace(/^google\//, '') === bare);
      if (byBare) return byBare.id;
      return fallback;
    }
    if (targetProvider === 'gemini') {
      return currentId.startsWith('google/') || !currentId.includes('/') ? bare : fallback;
    }
    return candidate;
  };

  return {
    provider: targetProvider,
    reasoning_model: mapOne(
      prefs.reasoning_model,
      catalog?.reasoning,
      catalog?.defaults.reasoning ?? defaults.reasoning_model,
    ),
    image_model: mapOne(
      prefs.image_model,
      catalog?.image,
      catalog?.defaults.image ?? defaults.image_model,
    ),
    video_model: mapOne(
      prefs.video_model,
      catalog?.video,
      catalog?.defaults.video ?? defaults.video_model,
    ),
    thinking_level: prefs.thinking_level || 'max',
  };
}

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    let detail: unknown;
    try {
      const body = (await res.json()) as { detail?: unknown; message?: string; error?: string };
      detail = body;
      if (typeof body.detail === 'string') {
        message = body.detail;
      } else if (typeof body.message === 'string') {
        message = body.message;
      } else if (typeof body.error === 'string') {
        message = body.error;
      } else if (body.detail && typeof body.detail === 'object') {
        const detailObj = body.detail as { message?: unknown };
        message =
          typeof detailObj.message === 'string'
            ? detailObj.message
            : JSON.stringify(body.detail);
      }
    } catch {
      const text = await res.text().catch(() => '');
      if (text) message = text.slice(0, 200);
    }
    throw new ApiError(message, res.status, detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

// Defect #7 fix: Deduplicate concurrent in-flight provider model catalog requests.
const inFlightProviderModels = new Map<string, Promise<ProviderModelsResponse>>();

export function fetchProviderModels(
  provider: ProviderName = 'openrouter',
  refresh = false,
): Promise<ProviderModelsResponse> {
  const cacheKey = `${provider}:${refresh ? 'refresh' : 'cached'}`;
  const existing = inFlightProviderModels.get(cacheKey);
  if (existing) {
    return existing;
  }
  const pending = request<ProviderModelsResponse>(
    `/api/providers/models?provider=${encodeURIComponent(provider)}&refresh=${refresh ? 'true' : 'false'}`,
  ).finally(() => {
    inFlightProviderModels.delete(cacheKey);
  });
  inFlightProviderModels.set(cacheKey, pending);
  return pending;
}

export const api = {
  health: (): Promise<HealthResponse> => request<HealthResponse>('/api/health'),

  getProviderModels: (
    provider: ProviderName = 'openrouter',
    refresh = false,
  ): Promise<ProviderModelsResponse> => fetchProviderModels(provider, refresh),

  listCampaigns: (): Promise<CampaignListResponse> =>
    request<CampaignListResponse>('/api/campaigns'),

  createCampaign: (payload: CreateCampaignRequest): Promise<CreateCampaignResponse> =>
    request<CreateCampaignResponse>('/api/campaigns', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getCampaign: (threadId: string): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}`),

  resumeCampaign: (
    threadId: string,
    payload: ResumeCampaignRequest = {},
  ): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}/resume`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  selectTopic: (
    threadId: string,
    payload: { index: number; custom_title?: string; custom_angle?: string },
  ): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}/select-topic`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  saveThread: (
    threadId: string,
    payload: { posts: string[]; attachments?: Record<number, string[]> },
  ): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}/thread`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  polishThread: (
    threadId: string,
    payload: {
      instruction: string;
      tweet_index?: number | null;
      provider?: ProviderName;
      reasoning_model?: string;
      thinking_level?: ThinkingLevel;
    },
  ): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}/polish`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  regenerateMedia: (
    threadId: string,
    payload: MediaRegenerateRequest,
  ): Promise<MediaRegenerateResponse> =>
    request<MediaRegenerateResponse>(
      `/api/campaigns/${encodeURIComponent(threadId)}/media/regenerate`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),

  submitReview: (
    threadId: string,
    payload: {
      decision: 'approve' | 'revise' | 'reject';
      feedback?: string;
      edited_posts?: string[];
    },
  ): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}/review`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  publishCampaign: (
    threadId: string,
    payload: { dry_run: boolean },
  ): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}/publish`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  deleteCampaign: (threadId: string): Promise<{ deleted?: boolean; thread_id?: string } | void> =>
    request<{ deleted?: boolean; thread_id?: string } | void>(
      `/api/campaigns/${encodeURIComponent(threadId)}`,
      {
        method: 'DELETE',
      },
    ),

  budget: (): Promise<BudgetResponse> => request<BudgetResponse>('/api/budget'),

  updateGlobalBudgetCap: (globalCapUsd: number): Promise<BudgetResponse> =>
    request<BudgetResponse>('/api/budget/cap', {
      method: 'PATCH',
      body: JSON.stringify({ global_cap_usd: globalCapUsd }),
    }),

  getXStatus: (): Promise<XConnectionStatus> => request<XConnectionStatus>('/api/x/status'),

  verifyXConnection: (): Promise<XVerifyResponse> =>
    request<XVerifyResponse>('/api/x/verify', {
      method: 'POST',
    }),

  startXOAuth: (options?: XOAuthStartOptions): Promise<XOAuthStartResponse> => {
    const params = new URLSearchParams();
    if (options?.redirect_uri && options.redirect_uri.trim()) {
      params.set('redirect_uri', options.redirect_uri.trim());
    }
    if (typeof options?.include_media_scope === 'boolean') {
      params.set('include_media_scope', options.include_media_scope ? 'true' : 'false');
    }
    if (options?.auth_host) {
      params.set('auth_host', options.auth_host);
    }
    const qs = params.toString();
    return request<XOAuthStartResponse>(qs ? `/api/x/oauth/start?${qs}` : '/api/x/oauth/start');
  },

  completeXOAuthCallback: (callbackUrl: string): Promise<XConnectionStatus> =>
    request<XConnectionStatus>('/api/x/oauth/complete', {
      method: 'POST',
      body: JSON.stringify({ callback_url: callbackUrl }),
    }),

  saveXCredentials: (payload: XSaveCredentialsRequest): Promise<XConnectionStatus> =>
    request<XConnectionStatus>('/api/x/credentials', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  disconnectX: (): Promise<XDisconnectResponse> =>
    request<XDisconnectResponse>('/api/x/disconnect', {
      method: 'POST',
    }),
};

export async function copyTextToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall back to execCommand when Clipboard API permission is restricted
    }
  }
  if (typeof document === 'undefined') return false;
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-9999px';
    ta.style.left = '-9999px';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export function updateGlobalBudgetCap(globalCapUsd: number): Promise<BudgetResponse> {
  return api.updateGlobalBudgetCap(globalCapUsd);
}

export function connectCampaignStream(
  threadId: string,
  handlers: {
    onOpen?: () => void;
    onEvent: (event: StreamEventMessage) => void;
    onClose?: () => void;
    onError?: () => void;
  },
): () => void {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const url = `${protocol}//${window.location.host}/api/campaigns/${encodeURIComponent(threadId)}/stream`;
  let closed = false;
  let ws: WebSocket | null = null;

  try {
    ws = new WebSocket(url);
    ws.onopen = () => {
      if (!closed) handlers.onOpen?.();
    };
    ws.onmessage = (evt) => {
      if (closed) return;
      try {
        const parsed = JSON.parse(String(evt.data)) as StreamEventMessage;
        handlers.onEvent(parsed);
      } catch {
        // Ignore non-JSON heartbeat frames
      }
    };
    ws.onerror = () => {
      if (!closed) handlers.onError?.();
    };
    ws.onclose = () => {
      if (!closed) handlers.onClose?.();
    };
  } catch {
    handlers.onError?.();
  }

  return () => {
    closed = true;
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      ws.close();
    }
  };
}

export function formatUsd(amount: number | undefined | null, decimals = 2): string {
  const val = Number.isFinite(amount) ? Number(amount) : 0;
  return `$${val.toFixed(decimals)}`;
}

export function formatMicroUsd(amount: number | undefined | null): string {
  const val = Number.isFinite(amount) ? Number(amount) : 0;
  if (val === 0) return '$0.00';
  if (val < 0.01) return `$${val.toFixed(4)}`;
  return `$${val.toFixed(2)}`;
}

export function formatRelativeTime(iso?: string | null): string {
  if (!iso) return 'just now';
  const ms = Date.now() - new Date(iso).getTime();
  if (!Number.isFinite(ms) || ms < 45_000) return 'just now';
  const mins = Math.floor(ms / 60_000);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

export function formatClockTime(iso?: string | null): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleTimeString([], {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function formatElapsedClock(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function humanizeNode(node?: string | null): string {
  if (!node) return 'Starting';
  const map: Record<string, string> = {
    guard: 'Checking input',
    supervisor: 'Coordinating',
    scout: 'Scanning X trends',
    topic: 'Finding 3 angles',
    topic_selector: 'Finding 3 angles',
    topic_checkpoint: 'Waiting for angle pick',
    researcher: 'Gathering facts',
    writer: 'Writing X thread',
    visual: 'Generating visuals',
    visual_artist: 'Generating visuals',
    editor: 'Refining copy',
    critic: 'Scoring quality',
    safety: 'Checking safety',
    human: 'Ready for review',
    human_checkpoint: 'Ready for review',
    publisher: 'Publishing to X',
    analyst: 'Reviewing metrics',
    end: 'Ready',
  };
  return map[node.toLowerCase()] ?? node.replace(/_/g, ' ');
}

export interface DiffToken {
  kind: 'same' | 'added' | 'removed';
  text: string;
}

export function computeWordDiff(beforeText: string, afterText: string): DiffToken[] {
  const a = beforeText.trim() ? beforeText.split(/(\s+)/) : [];
  const b = afterText.trim() ? afterText.split(/(\s+)/) : [];

  const n = a.length;
  const m = b.length;

  // Guard against giant inputs
  if (n * m > 120_000) {
    return [
      ...(beforeText ? [{ kind: 'removed' as const, text: beforeText }] : []),
      ...(afterText ? [{ kind: 'added' as const, text: afterText }] : []),
    ];
  }

  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i -= 1) {
    const row = dp[i]!;
    const nextRow = dp[i + 1]!;
    for (let j = m - 1; j >= 0; j -= 1) {
      if (a[i] === b[j]) {
        row[j] = (nextRow[j + 1] ?? 0) + 1;
      } else {
        row[j] = Math.max(nextRow[j] ?? 0, row[j + 1] ?? 0);
      }
    }
  }

  const tokens: DiffToken[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      tokens.push({ kind: 'same', text: a[i]! });
      i += 1;
      j += 1;
    } else if ((dp[i + 1]?.[j] ?? 0) >= (dp[i]?.[j + 1] ?? 0)) {
      tokens.push({ kind: 'removed', text: a[i]! });
      i += 1;
    } else {
      tokens.push({ kind: 'added', text: b[j]! });
      j += 1;
    }
  }
  while (i < n) {
    tokens.push({ kind: 'removed', text: a[i]! });
    i += 1;
  }
  while (j < m) {
    tokens.push({ kind: 'added', text: b[j]! });
    j += 1;
  }

  // Merge contiguous tokens of same kind
  const merged: DiffToken[] = [];
  for (const tok of tokens) {
    const last = merged[merged.length - 1];
    if (last && last.kind === tok.kind) {
      last.text += tok.text;
    } else {
      merged.push({ ...tok });
    }
  }
  return merged;
}
