import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  api,
  ApiError,
  DEFAULT_PREFS_BY_PROVIDER,
  mapPrefsToProvider,
  THINKING_LEVEL_OPTIONS,
} from './api';
import { AnglePicker } from './components/AnglePicker';
import { CompanionRail } from './components/CompanionRail';
import { Drawers } from './components/Drawers';
import { LiveActivityFeed } from './components/LiveActivityFeed';
import { ModelSettingsModal } from './components/ModelSettingsModal';
import { PublishModal } from './components/PublishModal';
import { ResumeBanner } from './components/ResumeBanner';
import { Sidebar } from './components/Sidebar';
import { StoryboardCanvas } from './components/StoryboardCanvas';
import { TopBar } from './components/TopBar';
import { XConnectModal } from './components/XConnectModal';
import { XThreadComposer } from './components/XThreadComposer';
import { ZenLauncher } from './components/ZenLauncher';
import { useCampaignStream } from './hooks/useCampaignStream';
import {
  DEFAULT_MEDIA_PREFS,
  MEDIA_PREFS_STORAGE_KEY,
  readInitialMediaPrefs,
} from './mediaParams';
import type {
  BudgetResponse,
  CampaignDetail,
  CampaignSummary,
  CreateCampaignRequest,
  DrawerKind,
  HealthResponse,
  ImageOutputFormat,
  MediaAsset,
  MediaRegenerateRequest,
  ProviderModelsResponse,
  ProviderName,
  ResumeCampaignRequest,
  ReviewDecision,
  StudioMediaPreferences,
  StudioModelPreferences,
  ThinkingLevel,
  ToastNotice,
  VideoFps,
  VideoResolution,
  WorkspaceMode,
  XConnectionStatus,
  XOAuthStartOptions,
  XOAuthStartResponse,
  XSaveCredentialsRequest,
  XVerifyResponse,
} from './types';
import { computePublishGates } from './utils/publishGates';

const PREFS_STORAGE_KEY = 'openxagent-model-prefs';
const LEGACY_PREFS_STORAGE_KEY = 'pred17ator-model-prefs';

function readInitialModelPrefs(): StudioModelPreferences {
  const validLevels = new Set<string>(THINKING_LEVEL_OPTIONS.map((o) => o.value));
  try {
    const raw =
      window.localStorage.getItem(PREFS_STORAGE_KEY) ??
      window.localStorage.getItem(LEGACY_PREFS_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<StudioModelPreferences>;
      const provider: ProviderName = parsed.provider === 'gemini' ? 'gemini' : 'openrouter';
      const fallback = DEFAULT_PREFS_BY_PROVIDER[provider];
      const thinkingLevel: ThinkingLevel =
        typeof parsed.thinking_level === 'string' && validLevels.has(parsed.thinking_level)
          ? (parsed.thinking_level as ThinkingLevel)
          : 'max';
      return {
        provider,
        reasoning_model:
          typeof parsed.reasoning_model === 'string' && parsed.reasoning_model.trim()
            ? parsed.reasoning_model.trim()
            : fallback.reasoning_model,
        image_model:
          typeof parsed.image_model === 'string' && parsed.image_model.trim()
            ? parsed.image_model.trim()
            : fallback.image_model,
        video_model:
          typeof parsed.video_model === 'string' && parsed.video_model.trim()
            ? parsed.video_model.trim()
            : fallback.video_model,
        thinking_level: thinkingLevel,
      };
    }
  } catch {
    // Ignore storage access errors
  }
  return { ...DEFAULT_PREFS_BY_PROVIDER.openrouter };
}

function readInitialCampaignFromUrl(): string | null {
  try {
    const params = new URLSearchParams(window.location.search);
    const id = params.get('campaign')?.trim();
    return id || null;
  } catch {
    return null;
  }
}

function syncCampaignToUrl(threadId: string | null): void {
  try {
    const url = new URL(window.location.href);
    if (threadId) {
      url.searchParams.set('campaign', threadId);
    } else {
      url.searchParams.delete('campaign');
    }
    window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
  } catch {
    // Ignore History API errors in restricted contexts
  }
}

function isResumableCampaign(campaign: CampaignDetail | null): boolean {
  if (!campaign) return false;
  if (typeof campaign.resumable === 'boolean') return campaign.resumable;
  return (
    campaign.status === 'interrupted' ||
    campaign.status === 'failed' ||
    campaign.status === 'capped'
  );
}

function resolveVideoResolution(
  assetRes: string | null | undefined,
  configRes: VideoResolution | undefined,
  prefRes: VideoResolution,
): VideoResolution {
  if (
    assetRes === '360p' ||
    assetRes === '480p' ||
    assetRes === '720p' ||
    assetRes === '1080p' ||
    assetRes === '4K'
  ) {
    return assetRes;
  }
  return configRes ?? prefRes;
}

function resolveVideoFps(
  assetFps: number | null | undefined,
  configFps: VideoFps | undefined,
  prefFps: VideoFps,
): VideoFps {
  if (assetFps === 24 || assetFps === 30 || assetFps === 60) {
    return assetFps;
  }
  return configFps ?? prefFps;
}

function resolveImageOutputFormat(
  assetFmt: string | null | undefined,
  configFmt: ImageOutputFormat | undefined,
  prefFmt: ImageOutputFormat,
): ImageOutputFormat {
  if (assetFmt === 'png' || assetFmt === 'jpeg' || assetFmt === 'webp') {
    return assetFmt;
  }
  return configFmt ?? prefFmt;
}

export default function App() {
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(true);
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>('composer');
  const [showAnglePicker, setShowAnglePicker] = useState<boolean>(false);
  const [openDrawer, setOpenDrawer] = useState<DrawerKind>(null);
  const [modelSettingsOpen, setModelSettingsOpen] = useState<boolean>(false);

  const [modelPrefs, setModelPrefs] = useState<StudioModelPreferences>(readInitialModelPrefs);
  const [mediaPrefs, setMediaPrefs] = useState<StudioMediaPreferences>(readInitialMediaPrefs);
  const [catalogsByProvider, setCatalogsByProvider] = useState<
    Partial<Record<ProviderName, ProviderModelsResponse>>
  >({});
  const [loadingCatalog, setLoadingCatalog] = useState<boolean>(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [xStatus, setXStatus] = useState<XConnectionStatus | null>(null);
  const [xConnectModalOpen, setXConnectModalOpen] = useState<boolean>(false);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [globalSpendUsd, setGlobalSpendUsd] = useState<number>(0);
  const [globalCapUsd, setGlobalCapUsd] = useState<number>(5.0);

  const [activeThreadId, setActiveThreadId] = useState<string | null>(readInitialCampaignFromUrl);
  const activeThreadIdRef = useRef<string | null>(activeThreadId);
  activeThreadIdRef.current = activeThreadId;
  const [activeCampaign, setActiveCampaign] = useState<CampaignDetail | null>(null);
  const loadSeqRef = useRef<number>(0);

  const [resuming, setResuming] = useState<boolean>(false);

  // Local editable thread copy synced with backend via debounced PATCH
  const [posts, setPosts] = useState<string[]>([]);
  const [saveState, setSaveState] = useState<'saved' | 'saving' | 'dirty'>('saved');
  const dirtyRef = useRef(false);
  const saveTimerRef = useRef<number | null>(null);
  const latestPostsRef = useRef<string[]>([]);

  const [launching, setLaunching] = useState(false);
  const [launchError, setLaunchError] = useState<string | null>(null);
  const [selectingTopic, setSelectingTopic] = useState(false);
  const [polishing, setPolishing] = useState(false);
  const [polishTargetIndex, setPolishTargetIndex] = useState<number | null>(null);

  const [selectedAssetId, setSelectedAssetId] = useState<string | null>(null);
  const [regeneratingAssetId, setRegeneratingAssetId] = useState<string | null>(null);
  const [storyboardRegenerating, setStoryboardRegenerating] = useState(false);

  const [dryRun, setDryRun] = useState(true);
  const userToggledDryRunRef = useRef(false);
  const [reviewing, setReviewing] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [publishModalOpen, setPublishModalOpen] = useState(false);

  const [budget, setBudget] = useState<BudgetResponse | null>(null);
  const [loadingBudget, setLoadingBudget] = useState(false);
  const [updatingGlobalCap, setUpdatingGlobalCap] = useState(false);
  const [toasts, setToasts] = useState<ToastNotice[]>([]);

  const pushToast = useCallback((kind: ToastNotice['kind'], message: string) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setToasts((prev) => [...prev.slice(-3), { id, kind, message }]);
    if (kind !== 'error') {
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 5000);
    }
  }, []);

  // Ensure Obsidian dark-only root class is always active
  useEffect(() => {
    document.documentElement.classList.add('dark');
  }, []);

  // Persist user's model/provider/thinking & media preferences in localStorage
  useEffect(() => {
    try {
      window.localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(modelPrefs));
    } catch {
      // Ignore storage errors
    }
  }, [modelPrefs]);

  useEffect(() => {
    try {
      window.localStorage.setItem(MEDIA_PREFS_STORAGE_KEY, JSON.stringify(mediaPrefs));
    } catch {
      // Ignore storage errors
    }
  }, [mediaPrefs]);

  // Sync activeThreadId to URL query ?campaign=<id> cleanly
  useEffect(() => {
    syncCampaignToUrl(activeThreadId);
  }, [activeThreadId]);

  const fetchProviderCatalog = useCallback(
    async (provider: ProviderName, refresh = false): Promise<ProviderModelsResponse | null> => {
      setLoadingCatalog(true);
      try {
        const data = await api.getProviderModels(provider, refresh);
        setCatalogsByProvider((prev) => ({ ...prev, [provider]: data }));
        return data;
      } catch (err) {
        if (refresh) {
          const msg = err instanceof ApiError ? err.message : 'Could not refresh model catalog';
          pushToast('error', msg);
        }
        return null;
      } finally {
        setLoadingCatalog(false);
      }
    },
    [pushToast],
  );

  const handleChangeProvider = useCallback(
    (nextProvider: ProviderName) => {
      const existingCatalog = catalogsByProvider[nextProvider] ?? null;
      setModelPrefs((prev) => mapPrefsToProvider(prev, nextProvider, existingCatalog));
      if (!existingCatalog) {
        void fetchProviderCatalog(nextProvider, false).then((loaded) => {
          if (loaded) {
            setModelPrefs((prev) =>
              prev.provider === nextProvider ? mapPrefsToProvider(prev, nextProvider, loaded) : prev,
            );
          }
        });
      }
    },
    [catalogsByProvider, fetchProviderCatalog],
  );

  const handleUpdateModelPrefs = useCallback((patch: Partial<StudioModelPreferences>) => {
    setModelPrefs((prev) => ({ ...prev, ...patch }));
  }, []);

  const handleUpdateMediaPrefs = useCallback((patch: Partial<StudioMediaPreferences>) => {
    setMediaPrefs((prev) => ({ ...prev, ...patch }));
  }, []);

  const handleResetModelDefaults = useCallback(() => {
    const prov = modelPrefs.provider;
    const cat = catalogsByProvider[prov];
    const fallback = DEFAULT_PREFS_BY_PROVIDER[prov];
    setModelPrefs({
      provider: prov,
      reasoning_model: cat?.defaults.reasoning ?? fallback.reasoning_model,
      image_model: cat?.defaults.image ?? fallback.image_model,
      video_model: cat?.defaults.video ?? fallback.video_model,
      thinking_level: cat?.defaults.thinking_level ?? 'max',
    });
    setMediaPrefs({ ...DEFAULT_MEDIA_PREFS });
  }, [catalogsByProvider, modelPrefs.provider]);

  const refreshCampaignList = useCallback(async () => {
    try {
      const data = await api.listCampaigns();
      setCampaigns(data.campaigns ?? []);
      setGlobalSpendUsd(data.global_spend_usd ?? 0);
      setGlobalCapUsd(data.global_cap_usd ?? 5.0);
    } catch {
      // Non-fatal on initial offline check
    }
  }, []);

  const refreshBudget = useCallback(async () => {
    setLoadingBudget(true);
    try {
      const data = await api.budget();
      setBudget(data);
      setGlobalSpendUsd(data.global_spend_usd ?? 0);
      setGlobalCapUsd(data.global_cap_usd ?? 5.0);
    } catch {
      // Ignore transient error
    } finally {
      setLoadingBudget(false);
    }
  }, []);

  const refreshXStatus = useCallback(async (): Promise<XConnectionStatus | null> => {
    try {
      const status = await api.getXStatus();
      setXStatus(status);
      return status;
    } catch {
      // Gracefully ignore 404/network error on older mocks
      return null;
    }
  }, []);

  const handleVerifyX = useCallback(async (): Promise<XVerifyResponse> => {
    const result = await api.verifyXConnection();
    setXStatus((prev) =>
      prev
        ? {
            ...prev,
            connected: result.ok,
            auth_mode: result.auth_mode,
            username: result.ok ? (result.username ?? prev.username) : null,
            name: result.ok ? (result.name ?? prev.name) : null,
            user_id: result.ok ? (result.user_id ?? prev.user_id) : null,
          }
        : {
            connected: result.ok,
            auth_mode: result.auth_mode,
            username: result.username,
            name: result.name,
            user_id: result.user_id,
            oauth2_client_configured: result.auth_mode === 'oauth2',
            oauth1_configured: result.auth_mode === 'oauth1',
            callback_url: 'http://127.0.0.1:8000/api/x/oauth/callback',
            missing_env_vars: [],
          },
    );
    if (result.ok) {
      void api
        .getXStatus()
        .then((fresh) => {
          setXStatus({
            ...fresh,
            connected: fresh.connected || result.ok,
            auth_mode: fresh.auth_mode !== 'none' ? fresh.auth_mode : result.auth_mode,
            username: fresh.username ?? result.username,
            name: fresh.name ?? result.name,
            user_id: fresh.user_id ?? result.user_id,
          });
        })
        .catch(() => {});
    }
    return result;
  }, []);

  const handleStartXOAuth = useCallback(
    async (options?: XOAuthStartOptions): Promise<XOAuthStartResponse> => {
      return api.startXOAuth(options);
    },
    [],
  );

  const handleCompleteXOAuthCallback = useCallback(
    async (callbackUrl: string): Promise<XConnectionStatus> => {
      const status = await api.completeXOAuthCallback(callbackUrl);
      setXStatus(status);
      void api
        .health()
        .then(setHealth)
        .catch(() => {});
      const handle = status.username ? `@${status.username.replace(/^@/, '')}` : null;
      pushToast(
        'success',
        handle
          ? `Connected ${handle} — live X publishing ready`
          : 'X account connected — live publishing ready',
      );
      return status;
    },
    [pushToast],
  );

  const handleSaveXCredentials = useCallback(
    async (payload: XSaveCredentialsRequest): Promise<XConnectionStatus> => {
      const status = await api.saveXCredentials(payload);
      setXStatus(status);
      void api
        .health()
        .then(setHealth)
        .catch(() => {});
      const handle = status.username ? `@${status.username.replace(/^@/, '')}` : null;
      pushToast(
        'success',
        handle
          ? `Connected ${handle} — Live X API ready`
          : 'X account connected — Live X API ready',
      );
      return status;
    },
    [pushToast],
  );

  const handleDisconnectX = useCallback(async (): Promise<void> => {
    await api.disconnectX();
    await refreshXStatus();
    void api
      .health()
      .then(setHealth)
      .catch(() => {});
    pushToast('info', 'Disconnected X account');
  }, [pushToast, refreshXStatus]);

  const handleUpdateGlobalCap = useCallback(
    async (nextCapUsd: number) => {
      setUpdatingGlobalCap(true);
      try {
        const updated = await api.updateGlobalBudgetCap(nextCapUsd);
        setBudget(updated);
        setGlobalSpendUsd(updated.global_spend_usd ?? 0);
        setGlobalCapUsd(updated.global_cap_usd ?? nextCapUsd);
        pushToast('success', `Global budget cap updated to $${updated.global_cap_usd.toFixed(2)}`);
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Failed to update global budget cap';
        pushToast('error', msg);
      } finally {
        setUpdatingGlobalCap(false);
      }
    },
    [pushToast],
  );

  const syncLocalPostsFromCampaign = useCallback((detail: CampaignDetail, force = false) => {
    if (!force && dirtyRef.current) return;
    const incoming = detail.x_thread?.posts ?? [];
    setPosts(incoming);
    latestPostsRef.current = incoming;
    dirtyRef.current = false;
    setSaveState('saved');
  }, []);

  const loadCampaignRef = useRef<(threadId: string, forcePosts?: boolean) => Promise<void>>(
    async () => {},
  );

  const streamReloadCampaign = useCallback(
    (threadId: string, forcePosts?: boolean) => loadCampaignRef.current(threadId, forcePosts),
    [],
  );

  const {
    wsConnected,
    liveThinking,
    liveActivityLog,
    liveCostUsd,
    runStartedAtMs,
    hydrateLiveFromDetail,
    resetLiveStream,
    startLiveRun,
  } = useCampaignStream({
    activeThreadId,
    isRunning: activeCampaign?.status === 'running',
    setActiveCampaign,
    setGlobalSpendUsd,
    setGlobalCapUsd,
    loadCampaign: streamReloadCampaign,
    refreshCampaignList,
    pushToast,
  });

  const loadCampaign = useCallback(
    async (threadId: string, forcePosts = false) => {
      const reqSeq = ++loadSeqRef.current;
      try {
        const detail = await api.getCampaign(threadId);
        if (reqSeq !== loadSeqRef.current) return;
        setActiveCampaign(detail);
        syncLocalPostsFromCampaign(detail, forcePosts);
        hydrateLiveFromDetail(detail, forcePosts);
        if (detail.media && detail.media.length > 0) {
          setSelectedAssetId((prev) =>
            prev && detail.media?.some((m) => m.asset_id === prev)
              ? prev
              : (detail.media?.[0]?.asset_id ?? null),
          );
        } else if (forcePosts) {
          setSelectedAssetId(null);
        }
        if (detail.status === 'awaiting_topic') {
          setShowAnglePicker(true);
        } else if (forcePosts) {
          setShowAnglePicker(false);
        }
      } catch (err) {
        if (reqSeq !== loadSeqRef.current) return;
        if (err instanceof ApiError && err.status === 404) {
          setActiveThreadId(null);
          setActiveCampaign(null);
          syncCampaignToUrl(null);
          return;
        }
        const msg = err instanceof ApiError ? err.message : 'Could not load post';
        pushToast('error', msg);
      }
    },
    [hydrateLiveFromDetail, pushToast, syncLocalPostsFromCampaign],
  );
  loadCampaignRef.current = loadCampaign;

  // Initial boot: load health + X status + campaign list + budget + catalog + OAuth callback params
  useEffect(() => {
    void api
      .health()
      .then(setHealth)
      .catch(() => {});
    void refreshXStatus().then((status) => {
      try {
        const url = new URL(window.location.href);
        const xConnectedParam = url.searchParams.get('x_connected');
        const xErrorParam = url.searchParams.get('x_error');
        if (xConnectedParam === '1') {
          const handle = status?.username ? `@${status.username.replace(/^@/, '')}` : null;
          pushToast(
            'success',
            handle
              ? `Connected ${handle} — live X publishing ready`
              : 'X account connected — live publishing ready',
          );
          url.searchParams.delete('x_connected');
          url.searchParams.delete('x_error');
          window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
        } else if (xErrorParam) {
          pushToast('error', `X connection failed: ${xErrorParam}`);
          url.searchParams.delete('x_connected');
          url.searchParams.delete('x_error');
          window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
        }
      } catch {
        // Ignore URL parsing errors
      }
    });
    void refreshCampaignList();
    void refreshBudget();
    void fetchProviderCatalog(modelPrefs.provider, false);
    const initialCampaign = readInitialCampaignFromUrl();
    if (initialCampaign) {
      void loadCampaign(initialCampaign, true);
    }
  }, []);

  // Refresh X connection status whenever XConnectModal opens
  useEffect(() => {
    if (xConnectModalOpen) {
      void refreshXStatus();
    }
  }, [xConnectModalOpen, refreshXStatus]);

  // Smart live default: when X account is connected and the user has not explicitly
  // toggled Dry-Run, switch straight to live posting so Publish to X is immediately ready.
  useEffect(() => {
    if (userToggledDryRunRef.current) return;
    if (xStatus?.connected === true) {
      setDryRun(false);
    } else if (xStatus?.connected === false) {
      setDryRun(true);
    }
  }, [xStatus?.connected]);

  // Ensure catalog is loaded whenever ModelSettingsModal opens
  useEffect(() => {
    if (modelSettingsOpen && !catalogsByProvider[modelPrefs.provider]) {
      void fetchProviderCatalog(modelPrefs.provider, false);
    }
  }, [modelSettingsOpen, catalogsByProvider, modelPrefs.provider, fetchProviderCatalog]);

  // Refresh budget whenever budget drawer opens
  useEffect(() => {
    if (openDrawer === 'budget') {
      void refreshBudget();
    }
  }, [openDrawer, refreshBudget]);

  // Flush debounced inline thread edits
  const flushThreadSave = useCallback(
    async (
      threadId: string,
      postsToSave: string[],
      attachments?: Record<number, string[]>,
    ): Promise<CampaignDetail | null> => {
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
        saveTimerRef.current = null;
      }
      if (activeThreadIdRef.current === threadId) {
        setSaveState('saving');
      }
      try {
        const updated = await api.saveThread(threadId, {
          posts: postsToSave,
          ...(attachments ? { attachments } : {}),
        });
        if (activeThreadIdRef.current === threadId) {
          dirtyRef.current = false;
          setSaveState('saved');
          setActiveCampaign(updated);
        }
        void refreshCampaignList();
        return updated;
      } catch (err) {
        if (activeThreadIdRef.current === threadId) {
          setSaveState('dirty');
        }
        const msg = err instanceof ApiError ? err.message : 'Failed to save thread changes';
        pushToast('error', msg);
        return null;
      }
    },
    [pushToast, refreshCampaignList],
  );

  const scheduleThreadSave = useCallback(
    (nextPosts: string[]) => {
      latestPostsRef.current = nextPosts;
      setPosts(nextPosts);
      dirtyRef.current = true;
      setSaveState('dirty');

      if (!activeThreadId) return;
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
      const targetId = activeThreadId;
      saveTimerRef.current = window.setTimeout(() => {
        void flushThreadSave(targetId, latestPostsRef.current);
      }, 650);
    },
    [activeThreadId, flushThreadSave],
  );

  useEffect(() => {
    return () => {
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
    };
  }, []);

  // Handlers
  const handleSelectCampaign = useCallback(
    (threadId: string) => {
      if (saveTimerRef.current !== null && activeThreadId && dirtyRef.current) {
        void flushThreadSave(activeThreadId, latestPostsRef.current);
      }
      activeThreadIdRef.current = threadId;
      setActiveThreadId(threadId);
      setPolishTargetIndex(null);
      setWorkspaceMode('composer');
      setShowAnglePicker(false);
      resetLiveStream();
      void loadCampaign(threadId, true);
    },
    [activeThreadId, flushThreadSave, loadCampaign, resetLiveStream],
  );

  const handleNewPost = useCallback(() => {
    if (saveTimerRef.current !== null && activeThreadId && dirtyRef.current) {
      void flushThreadSave(activeThreadId, latestPostsRef.current);
    }
    loadSeqRef.current += 1;
    activeThreadIdRef.current = null;
    setActiveThreadId(null);
    setActiveCampaign(null);
    setPosts([]);
    latestPostsRef.current = [];
    dirtyRef.current = false;
    setSaveState('saved');
    setPolishTargetIndex(null);
    setShowAnglePicker(false);
    setWorkspaceMode('composer');
    setLaunchError(null);
    resetLiveStream();
  }, [activeThreadId, flushThreadSave, resetLiveStream]);

  const handleLaunch = useCallback(
    async (payload: CreateCampaignRequest) => {
      setLaunching(true);
      setLaunchError(null);
      try {
        const created = await api.createCampaign({
          ...payload,
          provider: payload.provider ?? modelPrefs.provider,
          reasoning_model: payload.reasoning_model ?? modelPrefs.reasoning_model,
          image_model: payload.image_model ?? modelPrefs.image_model,
          video_model: payload.video_model ?? modelPrefs.video_model,
          thinking_level: payload.thinking_level ?? modelPrefs.thinking_level,
        });
        startLiveRun(null, { clearThinking: true });
        activeThreadIdRef.current = created.thread_id;
        setActiveThreadId(created.thread_id);
        setWorkspaceMode('composer');
        setShowAnglePicker(false);
        await refreshCampaignList();
        await loadCampaign(created.thread_id, true);
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Failed to start campaign';
        setLaunchError(msg);
      } finally {
        setLaunching(false);
      }
    },
    [loadCampaign, modelPrefs, refreshCampaignList, startLiveRun],
  );

  const handleResumeCampaign = useCallback(
    async (payload: ResumeCampaignRequest) => {
      if (!activeThreadId) return;
      const targetThreadId = activeThreadId;
      setResuming(true);
      try {
        const updated = await api.resumeCampaign(targetThreadId, payload);
        if (activeThreadIdRef.current !== targetThreadId) return;
        loadSeqRef.current += 1;
        setActiveCampaign(updated);
        syncLocalPostsFromCampaign(updated, true);
        if (updated.status === 'running') {
          startLiveRun(updated);
          setShowAnglePicker(false);
          setWorkspaceMode('composer');
        } else {
          hydrateLiveFromDetail(updated, true);
          if (updated.status === 'awaiting_topic') {
            setShowAnglePicker(true);
          }
        }
        void refreshCampaignList();
        void refreshBudget();
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Could not resume campaign';
        pushToast('error', msg);
      } finally {
        setResuming(false);
      }
    },
    [
      activeThreadId,
      hydrateLiveFromDetail,
      pushToast,
      refreshBudget,
      refreshCampaignList,
      startLiveRun,
      syncLocalPostsFromCampaign,
    ],
  );

  const handleSelectAngle = useCallback(
    async (payload: { index: number; custom_title?: string; custom_angle?: string }) => {
      if (!activeThreadId) return;
      const targetThreadId = activeThreadId;
      setSelectingTopic(true);
      try {
        const updated = await api.selectTopic(targetThreadId, payload);
        if (activeThreadIdRef.current !== targetThreadId) return;
        loadSeqRef.current += 1;
        setActiveCampaign(updated);
        syncLocalPostsFromCampaign(updated, true);
        if (updated.status === 'running') {
          startLiveRun(updated);
        }
        setShowAnglePicker(false);
        void refreshCampaignList();
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Could not apply angle';
        pushToast('error', msg);
      } finally {
        setSelectingTopic(false);
      }
    },
    [activeThreadId, pushToast, refreshCampaignList, startLiveRun, syncLocalPostsFromCampaign],
  );

  const handleUpdatePost = useCallback(
    (index: number, value: string) => {
      const next = [...latestPostsRef.current];
      next[index] = value;
      scheduleThreadSave(next);
    },
    [scheduleThreadSave],
  );

  const handleAddPost = useCallback(() => {
    const next = [...latestPostsRef.current, ''];
    scheduleThreadSave(next);
  }, [scheduleThreadSave]);

  const handleRemovePost = useCallback(
    (index: number) => {
      if (latestPostsRef.current.length <= 1) return;
      const next = latestPostsRef.current.filter((_, i) => i !== index);
      scheduleThreadSave(next);
    },
    [scheduleThreadSave],
  );

  const handleMovePost = useCallback(
    (index: number, direction: -1 | 1) => {
      const target = index + direction;
      const curr = latestPostsRef.current;
      if (target < 0 || target >= curr.length) return;
      const next = [...curr];
      const temp = next[index]!;
      next[index] = next[target]!;
      next[target] = temp;
      scheduleThreadSave(next);
    },
    [scheduleThreadSave],
  );

  const handlePolish = useCallback(
    async (instruction: string, tweetIndex: number | null) => {
      if (!activeThreadId) return;
      const targetThreadId = activeThreadId;
      setPolishing(true);
      try {
        if (dirtyRef.current) {
          await flushThreadSave(targetThreadId, latestPostsRef.current);
        }
        const updated = await api.polishThread(targetThreadId, {
          instruction,
          tweet_index: tweetIndex,
          provider: modelPrefs.provider,
          reasoning_model: modelPrefs.reasoning_model,
          thinking_level: modelPrefs.thinking_level,
        });
        if (activeThreadIdRef.current !== targetThreadId) return;
        loadSeqRef.current += 1;
        setActiveCampaign(updated);
        syncLocalPostsFromCampaign(updated, true);
        setPolishTargetIndex(null);
        void refreshCampaignList();
        pushToast(
          'success',
          tweetIndex !== null ? `Polished tweet #${tweetIndex + 1}` : 'Polished thread',
        );
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'AI polish failed';
        pushToast('error', msg);
      } finally {
        setPolishing(false);
      }
    },
    [
      activeThreadId,
      flushThreadSave,
      modelPrefs.provider,
      modelPrefs.reasoning_model,
      modelPrefs.thinking_level,
      pushToast,
      refreshCampaignList,
      syncLocalPostsFromCampaign,
    ],
  );

  const handleExpandMedia = useCallback((assetId: string) => {
    setSelectedAssetId(assetId);
    setShowAnglePicker(false);
    setWorkspaceMode('storyboard');
  }, []);

  const handleRegenerateInlineAsset = useCallback(
    async (asset: MediaAsset) => {
      if (!activeThreadId) return;
      const targetThreadId = activeThreadId;
      setRegeneratingAssetId(asset.asset_id);
      try {
        const cfg = activeCampaign?.config;
        const aspectRatio =
          asset.aspect_ratio ||
          (asset.kind === 'video'
            ? cfg?.video_aspect_ratio || mediaPrefs.video_aspect_ratio
            : cfg?.image_aspect_ratio || mediaPrefs.image_aspect_ratio) ||
          '16:9';

        let mediaSpecificPayload: Partial<MediaRegenerateRequest>;
        if (asset.kind === 'video') {
          const videoResolution = resolveVideoResolution(
            asset.resolution,
            cfg?.video_resolution,
            mediaPrefs.video_resolution,
          );
          const rawDuration =
            typeof asset.duration_s === 'number' &&
            Number.isFinite(asset.duration_s) &&
            asset.duration_s > 0
              ? asset.duration_s
              : (cfg?.video_duration_s ?? mediaPrefs.video_duration_s);
          const videoDurationS = Math.max(3, Math.min(30, Math.round(rawDuration)));
          const videoFps = resolveVideoFps(asset.fps, cfg?.video_fps, mediaPrefs.video_fps);
          const videoGenerateAudio =
            typeof asset.has_audio === 'boolean'
              ? asset.has_audio
              : (cfg?.video_generate_audio ?? mediaPrefs.video_generate_audio);

          mediaSpecificPayload = {
            resolution: videoResolution,
            duration_s: videoDurationS,
            video_resolution: videoResolution,
            video_aspect_ratio: aspectRatio,
            video_duration_s: videoDurationS,
            video_fps: videoFps,
            video_generate_audio: videoGenerateAudio,
            video_audio_prompt: cfg?.video_audio_prompt ?? (mediaPrefs.video_audio_prompt || null),
            video_camera_motion:
              cfg?.video_camera_motion ?? (mediaPrefs.video_camera_motion || null),
            video_negative_prompt:
              cfg?.video_negative_prompt ?? (mediaPrefs.video_negative_prompt || null),
            video_seed: asset.seed ?? cfg?.video_seed ?? mediaPrefs.video_seed ?? null,
          };
        } else {
          const imageOutputFormat = resolveImageOutputFormat(
            asset.output_format,
            cfg?.image_output_format,
            mediaPrefs.image_output_format,
          );
          mediaSpecificPayload = {
            image_resolution:
              asset.resolution || cfg?.image_resolution || mediaPrefs.image_resolution,
            image_aspect_ratio: aspectRatio,
            image_background: cfg?.image_background ?? mediaPrefs.image_background,
            image_output_format: imageOutputFormat,
            image_output_quality: cfg?.image_output_quality ?? mediaPrefs.image_output_quality,
            image_negative_prompt:
              cfg?.image_negative_prompt ?? (mediaPrefs.image_negative_prompt || null),
            image_seed: asset.seed ?? cfg?.image_seed ?? mediaPrefs.image_seed ?? null,
          };
        }

        const resp = await api.regenerateMedia(targetThreadId, {
          asset_id: asset.asset_id,
          kind: asset.kind,
          prompt:
            asset.prompt || activeCampaign?.selected_topic?.title || activeCampaign?.demand || '',
          aspect_ratio: aspectRatio,
          style: asset.style || 'Editorial',
          attached_tweet_index: asset.attached_tweet_index ?? 0,
          provider: modelPrefs.provider,
          model: asset.kind === 'video' ? modelPrefs.video_model : modelPrefs.image_model,
          thinking_level: modelPrefs.thinking_level,
          ...mediaSpecificPayload,
        });
        if (activeThreadIdRef.current !== targetThreadId) return;
        setActiveCampaign((prev) =>
          prev
            ? {
                ...prev,
                media: resp.media ?? prev.media,
                cost: resp.cost ?? prev.cost,
              }
            : prev,
        );
        void refreshCampaignList();
        pushToast('success', 'Visual regenerated');
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Visual regeneration failed';
        pushToast('error', msg);
      } finally {
        setRegeneratingAssetId(null);
      }
    },
    [activeThreadId, activeCampaign, mediaPrefs, modelPrefs, pushToast, refreshCampaignList],
  );

  const handleStoryboardRegenerate = useCallback(
    async (payload: MediaRegenerateRequest) => {
      if (!activeThreadId) return;
      const targetThreadId = activeThreadId;
      setStoryboardRegenerating(true);
      try {
        const resp = await api.regenerateMedia(targetThreadId, {
          ...payload,
          provider: payload.provider ?? modelPrefs.provider,
          model:
            payload.model ??
            (payload.kind === 'video' ? modelPrefs.video_model : modelPrefs.image_model),
          thinking_level: payload.thinking_level ?? modelPrefs.thinking_level,
        });
        if (activeThreadIdRef.current !== targetThreadId) return;
        setActiveCampaign((prev) =>
          prev
            ? {
                ...prev,
                media: resp.media ?? prev.media,
                cost: resp.cost ?? prev.cost,
              }
            : prev,
        );
        if (resp.asset?.asset_id) {
          setSelectedAssetId(resp.asset.asset_id);
        }
        void refreshCampaignList();
        pushToast(
          'success',
          payload.kind === 'video'
            ? 'Google Omni 1.2 Flash video ready'
            : 'Nano Banana 3 image ready',
        );
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Media generation failed';
        pushToast('error', msg);
      } finally {
        setStoryboardRegenerating(false);
      }
    },
    [activeThreadId, modelPrefs, pushToast, refreshCampaignList],
  );

  const handleAttachAssetToTweet = useCallback(
    (assetId: string, tweetIndex: number) => {
      if (!activeThreadId || !activeCampaign) return;
      const updatedMedia = (activeCampaign.media ?? []).map((m) =>
        m.asset_id === assetId ? { ...m, attached_tweet_index: tweetIndex } : m,
      );
      setActiveCampaign({ ...activeCampaign, media: updatedMedia });

      const attachmentsMap: Record<number, string[]> = {};
      for (const m of updatedMedia) {
        const idx = m.attached_tweet_index ?? 0;
        attachmentsMap[idx] = [...(attachmentsMap[idx] ?? []), m.asset_id];
      }
      void flushThreadSave(activeThreadId, latestPostsRef.current, attachmentsMap);
    },
    [activeThreadId, activeCampaign, flushThreadSave],
  );

  const handleSubmitReview = useCallback(
    async (decision: ReviewDecision, feedback?: string) => {
      if (!activeThreadId || !activeCampaign) return;
      const targetThreadId = activeThreadId;
      setReviewing(true);
      try {
        if (dirtyRef.current) {
          await flushThreadSave(targetThreadId, latestPostsRef.current);
        }

        const trimmedFeedback = feedback?.trim();
        const updated = await api.submitReview(targetThreadId, {
          decision,
          ...(trimmedFeedback ? { feedback: trimmedFeedback } : {}),
          ...(latestPostsRef.current.length > 0
            ? { edited_posts: latestPostsRef.current }
            : {}),
        });
        if (activeThreadIdRef.current !== targetThreadId) return;
        loadSeqRef.current += 1;
        setActiveCampaign(updated);
        syncLocalPostsFromCampaign(updated, true);
        void refreshCampaignList();
        void refreshBudget();

        if (decision === 'approve') {
          pushToast('success', 'Draft approved — ready to publish to X');
        } else if (decision === 'revise') {
          startLiveRun(updated, { clearThinking: true });
          setShowAnglePicker(false);
          setWorkspaceMode('composer');
          pushToast('info', 'Revision requested — Editor refining draft');
        } else {
          pushToast('info', 'Draft rejected');
        }
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Review submission failed';
        pushToast('error', msg);
        if (err instanceof ApiError && activeThreadIdRef.current === targetThreadId) {
          void loadCampaign(targetThreadId, false);
          void refreshCampaignList();
          void refreshBudget();
        }
      } finally {
        setReviewing(false);
      }
    },
    [
      activeThreadId,
      activeCampaign,
      flushThreadSave,
      loadCampaign,
      pushToast,
      refreshBudget,
      refreshCampaignList,
      startLiveRun,
      syncLocalPostsFromCampaign,
    ],
  );

  const executePublish = useCallback(
    async (isDryRun: boolean) => {
      if (!activeThreadId || !activeCampaign) return;
      const targetThreadId = activeThreadId;
      setPublishing(true);
      try {
        if (dirtyRef.current) {
          await flushThreadSave(targetThreadId, latestPostsRef.current);
        }

        if (activeCampaign.status === 'awaiting_review' && !activeCampaign.human_approved) {
          const approved = await api.submitReview(targetThreadId, {
            decision: 'approve',
            edited_posts: latestPostsRef.current,
          });
          if (activeThreadIdRef.current !== targetThreadId) return;
          setActiveCampaign(approved);
        }

        const published = await api.publishCampaign(targetThreadId, { dry_run: isDryRun });
        if (activeThreadIdRef.current !== targetThreadId) return;
        loadSeqRef.current += 1;
        setActiveCampaign(published);
        setPublishModalOpen(false);
        void refreshCampaignList();

        if (published.publish_receipt?.status === 'failed') {
          pushToast('error', published.publish_receipt.error || 'X publish failed');
        } else if (isDryRun) {
          pushToast('success', 'Dry-Run verified — ready for live X publish');
        } else {
          pushToast('success', 'Published live to X');
        }
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Publish failed';
        pushToast('error', msg);
      } finally {
        setPublishing(false);
      }
    },
    [activeThreadId, activeCampaign, flushThreadSave, pushToast, refreshCampaignList],
  );

  const { canPublish } = useMemo(
    () => computePublishGates(activeCampaign, posts, publishing, reviewing),
    [activeCampaign, posts, publishing, reviewing],
  );

  const { imageCount, videoCount } = useMemo(() => {
    const assets = activeCampaign?.media ?? [];
    let images = 0;
    let videos = 0;
    for (const asset of assets) {
      if (asset.kind === 'video') {
        videos += 1;
      } else {
        images += 1;
      }
    }
    return { imageCount: images, videoCount: videos };
  }, [activeCampaign?.media]);

  const handleToggleDryRun = useCallback((next: boolean) => {
    userToggledDryRunRef.current = true;
    setDryRun(next);
  }, []);

  const handleOpenLivePublishModal = useCallback(() => {
    if (!canPublish) return;
    setPublishModalOpen(true);
  }, [canPublish]);

  const handlePublishClick = useCallback(() => {
    if (dryRun) {
      void executePublish(true);
    } else {
      setPublishModalOpen(true);
    }
  }, [dryRun, executePublish]);

  const handleDeleteCampaign = useCallback(
    async (threadId: string) => {
      try {
        await api.deleteCampaign(threadId);
        setCampaigns((prev) => prev.filter((c) => c.thread_id !== threadId));
        if (activeThreadId === threadId) {
          handleNewPost();
        }
        pushToast('info', 'Post deleted');
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Failed to delete post';
        pushToast('error', msg);
      }
    },
    [activeThreadId, handleNewPost, pushToast],
  );

  const remainingBudgetUsd = useMemo(
    () => Math.max(0, globalCapUsd - globalSpendUsd),
    [globalCapUsd, globalSpendUsd],
  );

  const effectiveBudget: BudgetResponse = useMemo(
    () =>
      budget ?? {
        global_spend_usd: globalSpendUsd,
        global_cap_usd: globalCapUsd,
      },
    [budget, globalSpendUsd, globalCapUsd],
  );

  const activeCatalog = catalogsByProvider[modelPrefs.provider] ?? null;

  const isAnglePickerActive =
    Boolean(activeCampaign) &&
    (activeCampaign?.status === 'awaiting_topic' || showAnglePicker);

  const isRunning = activeCampaign?.status === 'running';
  const resumable = isResumableCampaign(activeCampaign);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[var(--surface-canvas)] text-[var(--text-primary)]">
      {/* Minimal Obsidian & Gold Top Utility Bar (52px, Dark-Only) */}
      <TopBar
        activeCampaign={activeCampaign}
        postsCount={posts.length}
        xStatus={xStatus}
        canPublish={canPublish}
        publishing={publishing}
        onOpenLivePublish={handleOpenLivePublishModal}
        health={health}
        modelPrefs={modelPrefs}
        onOpenModelSettings={() => setModelSettingsOpen(true)}
        workspaceMode={workspaceMode}
        onModeChange={(mode) => {
          setShowAnglePicker(false);
          setWorkspaceMode(mode);
        }}
        showAnglePicker={showAnglePicker}
        onToggleAnglePicker={() => setShowAnglePicker((v) => !v)}
        openDrawer={openDrawer}
        onToggleDrawer={(drawer) => setOpenDrawer((prev) => (prev === drawer ? null : drawer))}
        sidebarOpen={sidebarOpen}
        onToggleSidebar={() => setSidebarOpen((v) => !v)}
        globalSpendUsd={globalSpendUsd}
        globalCapUsd={globalCapUsd}
      />

      {/* Main Workspace Shell */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Left Slim Collapsible Sidebar (240px) */}
        <Sidebar
          open={sidebarOpen}
          campaigns={campaigns}
          activeThreadId={activeThreadId}
          health={health}
          modelPrefs={modelPrefs}
          xStatus={xStatus}
          onOpenXConnect={() => setXConnectModalOpen(true)}
          onNewPost={handleNewPost}
          onSelectCampaign={handleSelectCampaign}
          onDeleteCampaign={handleDeleteCampaign}
        />

        {/* Main Center + Right Companion Area */}
        <main className="flex min-w-0 flex-1 overflow-hidden">
          {!activeCampaign ? (
            <ZenLauncher
              health={health}
              modelPrefs={modelPrefs}
              mediaPrefs={mediaPrefs}
              catalog={activeCatalog}
              onChangeProvider={handleChangeProvider}
              onUpdateMediaPrefs={handleUpdateMediaPrefs}
              onOpenModelSettings={() => setModelSettingsOpen(true)}
              remainingBudgetUsd={remainingBudgetUsd}
              globalCapUsd={globalCapUsd}
              submitting={launching}
              error={launchError}
              onLaunch={handleLaunch}
            />
          ) : isAnglePickerActive ? (
            <AnglePicker
              demand={activeCampaign.demand}
              signals={activeCampaign.scout_signals ?? []}
              alternatives={activeCampaign.topic_alternatives ?? []}
              selectedTopic={activeCampaign.selected_topic}
              submitting={selectingTopic}
              onSelectAngle={handleSelectAngle}
              onDismiss={
                activeCampaign.status !== 'awaiting_topic'
                  ? () => setShowAnglePicker(false)
                  : undefined
              }
            />
          ) : isRunning ? (
            <LiveActivityFeed
              campaign={activeCampaign}
              health={health}
              liveThinking={liveThinking}
              activityLog={liveActivityLog}
              wsConnected={wsConnected}
              liveCostUsd={liveCostUsd}
              runStartedAtMs={runStartedAtMs}
              posts={posts}
            />
          ) : resumable && posts.length === 0 ? (
            <ResumeBanner
              campaign={activeCampaign}
              modelPrefs={modelPrefs}
              budget={effectiveBudget}
              resuming={resuming}
              onResume={handleResumeCampaign}
            />
          ) : workspaceMode === 'storyboard' ? (
            <StoryboardCanvas
              campaign={activeCampaign}
              modelPrefs={modelPrefs}
              mediaPrefs={mediaPrefs}
              catalog={activeCatalog}
              posts={posts}
              selectedAssetId={selectedAssetId}
              onSelectAsset={setSelectedAssetId}
              regenerating={storyboardRegenerating}
              dryRun={dryRun}
              onToggleDryRun={handleToggleDryRun}
              reviewing={reviewing}
              onSubmitReview={handleSubmitReview}
              publishing={publishing}
              xStatus={xStatus}
              onUpdatePost={handleUpdatePost}
              onAttachAssetToTweet={handleAttachAssetToTweet}
              onRegenerateMedia={handleStoryboardRegenerate}
              onPublishClick={handlePublishClick}
              onOpenLivePublish={handleOpenLivePublishModal}
            />
          ) : (
            <div className="flex min-w-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
              <XThreadComposer
                campaign={activeCampaign}
                posts={posts}
                xStatus={xStatus}
                saveState={saveState}
                regeneratingAssetId={regeneratingAssetId}
                resumeBanner={
                  resumable ? (
                    <ResumeBanner
                      campaign={activeCampaign}
                      modelPrefs={modelPrefs}
                      budget={effectiveBudget}
                      resuming={resuming}
                      compact
                      onResume={handleResumeCampaign}
                    />
                  ) : undefined
                }
                onUpdatePost={handleUpdatePost}
                onAddPost={handleAddPost}
                onRemovePost={handleRemovePost}
                onMovePost={handleMovePost}
                onPolishTweet={(idx) => setPolishTargetIndex(idx)}
                onExpandMedia={handleExpandMedia}
                onRegenerateAsset={handleRegenerateInlineAsset}
              />

              <CompanionRail
                campaign={activeCampaign}
                posts={posts}
                polishTargetIndex={polishTargetIndex}
                onClearPolishTarget={() => setPolishTargetIndex(null)}
                polishing={polishing}
                onPolish={handlePolish}
                dryRun={dryRun}
                onToggleDryRun={handleToggleDryRun}
                reviewing={reviewing}
                onSubmitReview={handleSubmitReview}
                publishing={publishing}
                onPublishClick={handlePublishClick}
                onOpenLivePublish={handleOpenLivePublishModal}
                xStatus={xStatus}
                onOpenXConnect={() => setXConnectModalOpen(true)}
                onNotify={pushToast}
              />
            </div>
          )}
        </main>
      </div>

      {/* Model, Provider & Thinking Level Settings Modal */}
      <ModelSettingsModal
        open={modelSettingsOpen}
        health={health}
        prefs={modelPrefs}
        mediaPrefs={mediaPrefs}
        catalog={activeCatalog}
        loadingCatalog={loadingCatalog}
        onClose={() => setModelSettingsOpen(false)}
        onChangeProvider={handleChangeProvider}
        onUpdatePrefs={handleUpdateModelPrefs}
        onUpdateMediaPrefs={handleUpdateMediaPrefs}
        onResetDefaults={handleResetModelDefaults}
        onRefreshCatalog={async () => {
          await fetchProviderCatalog(modelPrefs.provider, true);
        }}
      />

      {/* Slide-Over Drawers: Pipeline Inspector & Cost Ledger */}
      <Drawers
        openDrawer={openDrawer}
        onClose={() => setOpenDrawer(null)}
        campaign={activeCampaign}
        provider={modelPrefs.provider}
        liveThinking={liveThinking}
        liveActivityLog={liveActivityLog}
        budget={effectiveBudget}
        loadingBudget={loadingBudget}
        onUpdateGlobalCap={handleUpdateGlobalCap}
        updatingGlobalCap={updatingGlobalCap}
      />

      {/* Deliberate Live Publish Confirmation Modal */}
      <PublishModal
        open={publishModalOpen}
        posts={posts}
        mediaCount={activeCampaign?.media?.length ?? 0}
        imageCount={imageCount}
        videoCount={videoCount}
        publishing={publishing}
        xStatus={xStatus}
        onOpenXConnect={() => {
          setPublishModalOpen(false);
          setXConnectModalOpen(true);
        }}
        onCancel={() => setPublishModalOpen(false)}
        onConfirmLivePublish={() => executePublish(false)}
      />

      {/* Obsidian & Brushed Gold X Account Connection Modal */}
      <XConnectModal
        open={xConnectModalOpen}
        xStatus={xStatus}
        onClose={() => setXConnectModalOpen(false)}
        onVerify={handleVerifyX}
        onSaveCredentials={handleSaveXCredentials}
        onStartOAuth={handleStartXOAuth}
        onCompleteOAuthCallback={handleCompleteXOAuthCallback}
        onDisconnect={handleDisconnectX}
      />

      {/* Calm Toast Stack */}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="pointer-events-none fixed bottom-4 left-1/2 z-50 flex -translate-x-1/2 flex-col gap-2"
        >
          {toasts.map((toast) => (
            <div
              key={toast.id}
              data-testid={`toast-${toast.kind}`}
              className={`pointer-events-auto flex items-center gap-3 rounded-full border px-4 py-2 text-[12.5px] font-medium shadow-lg backdrop-blur-md ${
                toast.kind === 'error'
                  ? 'border-[#FB7185]/40 bg-[#1F0D12]/95 text-[#FDA4AF]'
                  : toast.kind === 'success'
                    ? 'border-[#34D399]/40 bg-[#0F1A16]/95 text-[#34D399]'
                    : 'border-[var(--border-strong)] bg-[var(--surface-panel)]/95 text-[var(--text-primary)]'
              }`}
            >
              <span>{toast.message}</span>
              <button
                type="button"
                onClick={() => setToasts((prev) => prev.filter((t) => t.id !== toast.id))}
                className="text-xs opacity-60 hover:opacity-100"
                aria-label="Dismiss notification"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
