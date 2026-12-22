import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  api,
  ApiError,
  connectCampaignStream,
  DEFAULT_PREFS_BY_PROVIDER,
  mapPrefsToProvider,
  THINKING_LEVEL_OPTIONS,
} from './api';
import { AnglePicker } from './components/AnglePicker';
import { CompanionRail } from './components/CompanionRail';
import { Drawers } from './components/Drawers';
import { ModelSettingsModal } from './components/ModelSettingsModal';
import { PublishModal } from './components/PublishModal';
import { Sidebar } from './components/Sidebar';
import { StoryboardCanvas } from './components/StoryboardCanvas';
import { TopBar } from './components/TopBar';
import { XThreadComposer } from './components/XThreadComposer';
import { ZenLauncher } from './components/ZenLauncher';
import type {
  BudgetResponse,
  CampaignDetail,
  CampaignSummary,
  CreateCampaignRequest,
  DrawerKind,
  HealthResponse,
  MediaAsset,
  ProviderModelsResponse,
  ProviderName,
  StudioModelPreferences,
  ThinkingLevel,
  ToastNotice,
  VideoResolution,
  WorkspaceMode,
} from './types';

const PREFS_STORAGE_KEY = 'pred17ator-model-prefs';

function readInitialDarkMode(): boolean {
  try {
    const stored = window.localStorage.getItem('pred17ator-theme');
    if (stored === 'light') return false;
    if (stored === 'dark') return true;
  } catch {
    // Ignore storage access errors
  }
  return true;
}

function readInitialModelPrefs(): StudioModelPreferences {
  const validLevels = new Set<string>(THINKING_LEVEL_OPTIONS.map((o) => o.value));
  try {
    const raw = window.localStorage.getItem(PREFS_STORAGE_KEY);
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

export default function App() {
  const [darkMode, setDarkMode] = useState<boolean>(readInitialDarkMode);
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(true);
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>('composer');
  const [showAnglePicker, setShowAnglePicker] = useState<boolean>(false);
  const [openDrawer, setOpenDrawer] = useState<DrawerKind>(null);
  const [modelSettingsOpen, setModelSettingsOpen] = useState<boolean>(false);

  const [modelPrefs, setModelPrefs] = useState<StudioModelPreferences>(readInitialModelPrefs);
  const [catalogsByProvider, setCatalogsByProvider] = useState<
    Partial<Record<ProviderName, ProviderModelsResponse>>
  >({});
  const [loadingCatalog, setLoadingCatalog] = useState<boolean>(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [globalSpendUsd, setGlobalSpendUsd] = useState<number>(0);
  const [globalCapUsd, setGlobalCapUsd] = useState<number>(5.0);

  const [activeThreadId, setActiveThreadId] = useState<string | null>(readInitialCampaignFromUrl);
  const [activeCampaign, setActiveCampaign] = useState<CampaignDetail | null>(null);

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
  const [publishing, setPublishing] = useState(false);
  const [publishModalOpen, setPublishModalOpen] = useState(false);

  const [budget, setBudget] = useState<BudgetResponse | null>(null);
  const [loadingBudget, setLoadingBudget] = useState(false);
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

  // Apply Dark / Light class on <html>
  useEffect(() => {
    const root = document.documentElement;
    if (darkMode) {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
    try {
      window.localStorage.setItem('pred17ator-theme', darkMode ? 'dark' : 'light');
    } catch {
      // Ignore storage errors
    }
  }, [darkMode]);

  // Persist user's model/provider/thinking preferences in localStorage
  useEffect(() => {
    try {
      window.localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(modelPrefs));
    } catch {
      // Ignore storage errors
    }
  }, [modelPrefs]);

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

  const syncLocalPostsFromCampaign = useCallback((detail: CampaignDetail, force = false) => {
    if (!force && dirtyRef.current) return;
    const incoming = detail.x_thread?.posts ?? [];
    setPosts(incoming);
    latestPostsRef.current = incoming;
    dirtyRef.current = false;
    setSaveState('saved');
  }, []);

  const loadCampaign = useCallback(
    async (threadId: string, forcePosts = false) => {
      try {
        const detail = await api.getCampaign(threadId);
        setActiveCampaign(detail);
        syncLocalPostsFromCampaign(detail, forcePosts);
        if (detail.media && detail.media.length > 0) {
          setSelectedAssetId((prev) =>
            prev && detail.media?.some((m) => m.asset_id === prev)
              ? prev
              : (detail.media?.[0]?.asset_id ?? null),
          );
        }
        if (detail.status === 'awaiting_topic') {
          setShowAnglePicker(true);
        } else if (forcePosts) {
          setShowAnglePicker(false);
        }
      } catch (err) {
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
    [pushToast, syncLocalPostsFromCampaign],
  );

  // Initial boot: load health + campaign list + active provider catalog + deep-linked ?campaign=
  useEffect(() => {
    void api
      .health()
      .then(setHealth)
      .catch(() => {});
    void refreshCampaignList();
    void fetchProviderCatalog(modelPrefs.provider, false);
    const initialCampaign = readInitialCampaignFromUrl();
    if (initialCampaign) {
      void loadCampaign(initialCampaign, true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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

  // Live WebSocket subscription + polling fallback while active campaign is running
  useEffect(() => {
    if (!activeThreadId || activeCampaign?.status !== 'running') return;

    let pollId: number | null = null;
    const startPolling = () => {
      if (pollId !== null) return;
      pollId = window.setInterval(() => {
        void loadCampaign(activeThreadId, false);
        void refreshCampaignList();
      }, 2500);
    };

    const disconnect = connectCampaignStream(activeThreadId, {
      onEvent: (evt) => {
        if (evt.type === 'node_start' && evt.node) {
          setActiveCampaign((prev) =>
            prev
              ? {
                  ...prev,
                  active_node: evt.node ?? prev.active_node,
                  pipeline_events: [
                    ...(prev.pipeline_events ?? []),
                    {
                      type: evt.type,
                      node: evt.node,
                      message: evt.message,
                      timestamp: evt.timestamp || new Date().toISOString(),
                    },
                  ],
                }
              : prev,
          );
        } else if (evt.type === 'cost_tick') {
          const tickGlobal =
            evt.global_spend_usd ??
            (typeof (evt.data as Record<string, unknown> | undefined)?.global_spend_usd === 'number'
              ? ((evt.data as Record<string, unknown>).global_spend_usd as number)
              : undefined);
          if (typeof tickGlobal === 'number') {
            setGlobalSpendUsd(tickGlobal);
          }
        } else if (
          evt.type === 'node_end' ||
          evt.type === 'state_update' ||
          evt.type === 'interrupt' ||
          evt.type === 'done' ||
          evt.type === 'error'
        ) {
          void loadCampaign(activeThreadId, evt.type === 'interrupt' || evt.type === 'done');
          void refreshCampaignList();
          if (evt.type === 'error' && evt.error) {
            pushToast('error', evt.error);
          }
        }
      },
      onError: startPolling,
      onClose: startPolling,
    });

    // Backup safety poll in case backend completes before WS attaches
    const safetyPoll = window.setInterval(() => {
      void loadCampaign(activeThreadId, false);
      void refreshCampaignList();
    }, 4000);

    return () => {
      disconnect();
      if (pollId !== null) window.clearInterval(pollId);
      window.clearInterval(safetyPoll);
    };
  }, [activeThreadId, activeCampaign?.status, loadCampaign, refreshCampaignList, pushToast]);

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
      setSaveState('saving');
      try {
        const updated = await api.saveThread(threadId, {
          posts: postsToSave,
          ...(attachments ? { attachments } : {}),
        });
        dirtyRef.current = false;
        setSaveState('saved');
        setActiveCampaign(updated);
        void refreshCampaignList();
        return updated;
      } catch (err) {
        setSaveState('dirty');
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
      setActiveThreadId(threadId);
      setPolishTargetIndex(null);
      setWorkspaceMode('composer');
      setShowAnglePicker(false);
      void loadCampaign(threadId, true);
    },
    [activeThreadId, flushThreadSave, loadCampaign],
  );

  const handleNewPost = useCallback(() => {
    if (saveTimerRef.current !== null && activeThreadId && dirtyRef.current) {
      void flushThreadSave(activeThreadId, latestPostsRef.current);
    }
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
  }, [activeThreadId, flushThreadSave]);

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
    [loadCampaign, modelPrefs, refreshCampaignList],
  );

  const handleSelectAngle = useCallback(
    async (payload: { index: number; custom_title?: string; custom_angle?: string }) => {
      if (!activeThreadId) return;
      setSelectingTopic(true);
      try {
        const updated = await api.selectTopic(activeThreadId, payload);
        setActiveCampaign(updated);
        syncLocalPostsFromCampaign(updated, true);
        setShowAnglePicker(false);
        void refreshCampaignList();
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Could not apply angle';
        pushToast('error', msg);
      } finally {
        setSelectingTopic(false);
      }
    },
    [activeThreadId, pushToast, refreshCampaignList, syncLocalPostsFromCampaign],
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
      setPolishing(true);
      try {
        if (dirtyRef.current) {
          await flushThreadSave(activeThreadId, latestPostsRef.current);
        }
        const updated = await api.polishThread(activeThreadId, {
          instruction,
          tweet_index: tweetIndex,
          provider: modelPrefs.provider,
          reasoning_model: modelPrefs.reasoning_model,
          thinking_level: modelPrefs.thinking_level,
        });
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
      setRegeneratingAssetId(asset.asset_id);
      try {
        const resp = await api.regenerateMedia(activeThreadId, {
          asset_id: asset.asset_id,
          kind: asset.kind,
          prompt: asset.prompt || activeCampaign?.selected_topic?.title || activeCampaign?.demand || '',
          aspect_ratio: asset.aspect_ratio || '16:9',
          style: asset.style || 'Editorial',
          attached_tweet_index: asset.attached_tweet_index ?? 0,
          provider: modelPrefs.provider,
          model: asset.kind === 'video' ? modelPrefs.video_model : modelPrefs.image_model,
          thinking_level: modelPrefs.thinking_level,
          ...(asset.kind === 'video' ? { resolution: '720p' as VideoResolution, duration_s: 4 } : {}),
        });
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
    [activeThreadId, activeCampaign, modelPrefs, pushToast, refreshCampaignList],
  );

  const handleStoryboardRegenerate = useCallback(
    async (payload: {
      asset_id?: string;
      kind: 'image' | 'video';
      prompt: string;
      aspect_ratio: string;
      style: string;
      attached_tweet_index: number;
      resolution?: VideoResolution;
      duration_s?: number;
    }) => {
      if (!activeThreadId) return;
      setStoryboardRegenerating(true);
      try {
        const resp = await api.regenerateMedia(activeThreadId, {
          ...payload,
          provider: modelPrefs.provider,
          model: payload.kind === 'video' ? modelPrefs.video_model : modelPrefs.image_model,
          thinking_level: modelPrefs.thinking_level,
        });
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

  const executePublish = useCallback(
    async (isDryRun: boolean) => {
      if (!activeThreadId || !activeCampaign) return;
      setPublishing(true);
      try {
        if (dirtyRef.current) {
          await flushThreadSave(activeThreadId, latestPostsRef.current);
        }

        // If campaign is paused at review checkpoint, submit deliberate human approval first
        if (activeCampaign.status === 'awaiting_review' && !activeCampaign.human_approved) {
          const approved = await api.submitReview(activeThreadId, {
            decision: 'approve',
            edited_posts: latestPostsRef.current,
          });
          setActiveCampaign(approved);
        }

        const published = await api.publishCampaign(activeThreadId, { dry_run: isDryRun });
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

  const isAnglePickerActive =
    Boolean(activeCampaign) &&
    (activeCampaign?.status === 'awaiting_topic' || showAnglePicker);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[var(--surface-canvas)] text-[var(--text-primary)]">
      {/* Minimal Top Utility Bar (52px) */}
      <TopBar
        activeCampaign={activeCampaign}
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
        darkMode={darkMode}
        onToggleTheme={() => setDarkMode((v) => !v)}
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
              onChangeProvider={handleChangeProvider}
              onOpenModelSettings={() => setModelSettingsOpen(true)}
              remainingBudgetUsd={remainingBudgetUsd}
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
          ) : workspaceMode === 'storyboard' ? (
            <StoryboardCanvas
              campaign={activeCampaign}
              modelPrefs={modelPrefs}
              posts={posts}
              selectedAssetId={selectedAssetId}
              onSelectAsset={setSelectedAssetId}
              regenerating={storyboardRegenerating}
              dryRun={dryRun}
              onToggleDryRun={setDryRun}
              publishing={publishing}
              onUpdatePost={handleUpdatePost}
              onAttachAssetToTweet={handleAttachAssetToTweet}
              onRegenerateMedia={handleStoryboardRegenerate}
              onPublishClick={handlePublishClick}
            />
          ) : (
            <div className="flex min-w-0 flex-1 flex-col overflow-hidden lg:flex-row">
              <XThreadComposer
                campaign={activeCampaign}
                posts={posts}
                saveState={saveState}
                regeneratingAssetId={regeneratingAssetId}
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
                onToggleDryRun={setDryRun}
                publishing={publishing}
                onPublishClick={handlePublishClick}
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
        catalog={catalogsByProvider[modelPrefs.provider] ?? null}
        loadingCatalog={loadingCatalog}
        onClose={() => setModelSettingsOpen(false)}
        onChangeProvider={handleChangeProvider}
        onUpdatePrefs={handleUpdateModelPrefs}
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
        budget={budget}
        loadingBudget={loadingBudget}
      />

      {/* Deliberate Live Publish Confirmation Modal */}
      <PublishModal
        open={publishModalOpen}
        posts={posts}
        mediaCount={activeCampaign?.media?.length ?? 0}
        publishing={publishing}
        onCancel={() => setPublishModalOpen(false)}
        onConfirmLivePublish={() => executePublish(false)}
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
                  ? 'border-rose-500/40 bg-rose-950/90 text-rose-200'
                  : toast.kind === 'success'
                    ? 'border-emerald-500/40 bg-zinc-900/95 text-emerald-300'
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
