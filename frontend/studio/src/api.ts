import type {
  BudgetResponse,
  CampaignDetail,
  CampaignListResponse,
  CreateCampaignRequest,
  CreateCampaignResponse,
  HealthResponse,
  MediaRegenerateResponse,
  StreamEventMessage,
} from './types';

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

export const api = {
  health: (): Promise<HealthResponse> => request<HealthResponse>('/api/health'),

  listCampaigns: (): Promise<CampaignListResponse> =>
    request<CampaignListResponse>('/api/campaigns'),

  createCampaign: (payload: CreateCampaignRequest): Promise<CreateCampaignResponse> =>
    request<CreateCampaignResponse>('/api/campaigns', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getCampaign: (threadId: string): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}`),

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
    payload: { instruction: string; tweet_index?: number | null },
  ): Promise<CampaignDetail> =>
    request<CampaignDetail>(`/api/campaigns/${encodeURIComponent(threadId)}/polish`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  regenerateMedia: (
    threadId: string,
    payload: {
      asset_id?: string;
      kind: 'image' | 'video';
      prompt: string;
      aspect_ratio?: string;
      style?: string;
      attached_tweet_index?: number | null;
    },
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
};

export function connectCampaignStream(
  threadId: string,
  handlers: {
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
