import {
  Activity,
  DollarSign,
  LayoutGrid,
  Moon,
  PanelLeft,
  PenLine,
  SlidersHorizontal,
  Sparkles,
  Sun,
} from 'lucide-react';
import { formatShortModelName, formatThinkingLabel, formatUsd, humanizeNode } from '../api';
import type {
  CampaignDetail,
  DrawerKind,
  HealthResponse,
  StudioModelPreferences,
  WorkspaceMode,
} from '../types';

interface TopBarProps {
  activeCampaign: CampaignDetail | null;
  health: HealthResponse | null;
  modelPrefs: StudioModelPreferences;
  onOpenModelSettings: () => void;
  workspaceMode: WorkspaceMode;
  onModeChange: (mode: WorkspaceMode) => void;
  showAnglePicker: boolean;
  onToggleAnglePicker: () => void;
  openDrawer: DrawerKind;
  onToggleDrawer: (drawer: Exclude<DrawerKind, null>) => void;
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
  globalSpendUsd: number;
  globalCapUsd: number;
  darkMode: boolean;
  onToggleTheme: () => void;
}

export function TopBar({
  activeCampaign,
  health,
  modelPrefs,
  onOpenModelSettings,
  workspaceMode,
  onModeChange,
  showAnglePicker,
  onToggleAnglePicker,
  openDrawer,
  onToggleDrawer,
  sidebarOpen,
  onToggleSidebar,
  globalSpendUsd,
  globalCapUsd,
  darkMode,
  onToggleTheme,
}: TopBarProps) {
  const isRunning = activeCampaign?.status === 'running';
  const hasDraftOrMedia =
    Boolean(activeCampaign?.x_thread?.posts?.length) ||
    Boolean(activeCampaign?.media?.length) ||
    activeCampaign?.status === 'awaiting_review' ||
    activeCampaign?.status === 'approved' ||
    activeCampaign?.status === 'published';
  const hasAngles = (activeCampaign?.topic_alternatives?.length ?? 0) > 0;

  const spendPct = globalCapUsd > 0 ? globalSpendUsd / globalCapUsd : 0;
  const budgetTone =
    spendPct >= 1
      ? 'border-rose-500/40 bg-rose-500/10 text-rose-400'
      : spendPct >= 0.8
        ? 'border-amber-500/40 bg-amber-500/10 text-amber-400'
        : 'border-[var(--border-subtle)] bg-[var(--surface-card)]/70 text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)]';

  const providerLabel = modelPrefs.provider === 'gemini' ? 'Gemini' : 'OpenRouter';
  const providerReady =
    modelPrefs.provider === 'gemini'
      ? (health?.providers?.gemini?.configured ?? health?.gemini_configured ?? false)
      : (health?.providers?.openrouter?.configured ?? health?.openrouter_configured ?? true);
  const shortModel = formatShortModelName(modelPrefs.reasoning_model);
  const shortThink = formatThinkingLabel(modelPrefs.thinking_level, true);

  const pipelineLabel = isRunning
    ? humanizeNode(activeCampaign?.active_node)
    : activeCampaign?.status === 'awaiting_topic'
      ? 'Pick angle'
      : activeCampaign?.status === 'awaiting_review'
        ? 'Ready to post'
        : activeCampaign?.status === 'published'
          ? 'Published'
          : activeCampaign?.status === 'failed'
            ? 'Needs attention'
            : activeCampaign?.status === 'capped'
              ? 'Budget reached'
              : 'Pipeline';

  return (
    <header
      className="flex h-[52px] shrink-0 items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--surface-panel)]/95 px-3 sm:px-4 backdrop-blur-md"
      role="banner"
    >
      {/* Left: Sidebar toggle + Minimal Brand Mark */}
      <div className="flex items-center gap-2.5">
        <button
          type="button"
          onClick={onToggleSidebar}
          data-testid="toggle-sidebar-btn"
          aria-label={sidebarOpen ? 'Collapse campaigns sidebar' : 'Expand campaigns sidebar'}
          aria-pressed={sidebarOpen}
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[var(--text-secondary)] transition-colors duration-150 hover:bg-[var(--surface-card)] hover:text-[var(--text-primary)]"
        >
          <PanelLeft className="h-4 w-4" />
        </button>

        <div className="flex items-center gap-2 select-none">
          <span
            className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-[var(--text-primary)] text-[13px] font-bold text-[var(--surface-canvas)]"
            aria-hidden="true"
          >
            𝕏
          </span>
          <span className="text-[14px] font-semibold tracking-tight text-[var(--text-primary)]">
            pred17ator
          </span>
        </div>
      </div>

      {/* Center: Hybrid A | B Mode Switcher + Optional Pick Angle Pill */}
      <div className="flex items-center gap-2">
        {hasDraftOrMedia && (
          <div
            role="tablist"
            aria-label="Workspace mode"
            className="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] p-0.5"
          >
            <button
              type="button"
              role="tab"
              data-testid="tab-composer"
              aria-selected={workspaceMode === 'composer' && !showAnglePicker}
              onClick={() => onModeChange('composer')}
              className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[12.5px] font-medium transition-all duration-150 ${
                workspaceMode === 'composer' && !showAnglePicker
                  ? 'bg-[var(--surface-panel)] text-[var(--text-primary)] shadow-xs'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <PenLine className="h-3.5 w-3.5" />
              <span>Composer</span>
            </button>
            <button
              type="button"
              role="tab"
              data-testid="tab-storyboard"
              aria-selected={workspaceMode === 'storyboard' && !showAnglePicker}
              onClick={() => onModeChange('storyboard')}
              className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[12.5px] font-medium transition-all duration-150 ${
                workspaceMode === 'storyboard' && !showAnglePicker
                  ? 'bg-[var(--surface-panel)] text-[var(--text-primary)] shadow-xs'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" />
              <span>Storyboard</span>
            </button>
          </div>
        )}

        {hasAngles && activeCampaign?.status !== 'awaiting_topic' && (
          <button
            type="button"
            onClick={onToggleAnglePicker}
            data-testid="pick-angle-pill"
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[12.5px] font-medium transition-colors duration-150 ${
              showAnglePicker
                ? 'border-[#1D9BF0]/50 bg-[#1D9BF0]/15 text-[#1D9BF0]'
                : 'border-[var(--border-subtle)] bg-[var(--surface-card)]/70 text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]'
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Pick Angle</span>
          </button>
        )}
      </div>

      {/* Right: Model/Provider Pill · Quiet Pipeline Pill · Quiet Budget Pill · Theme Toggle */}
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onOpenModelSettings}
          data-testid="model-settings-pill"
          title="Configure API provider, models, and thinking level"
          className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)]/70 px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] transition-colors duration-150 hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
        >
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${
              providerReady ? 'bg-emerald-500' : 'bg-amber-400'
            }`}
            aria-hidden="true"
          />
          <SlidersHorizontal className="hidden h-3 w-3 opacity-70 sm:inline" aria-hidden="true" />
          <span className="max-w-[175px] truncate">
            {providerLabel} · {shortModel} · {shortThink}
          </span>
        </button>

        <button
          type="button"
          onClick={() => onToggleDrawer('pipeline')}
          data-testid="pipeline-pill"
          aria-expanded={openDrawer === 'pipeline'}
          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[12px] font-medium transition-colors duration-150 ${
            openDrawer === 'pipeline'
              ? 'border-[#1D9BF0]/50 bg-[#1D9BF0]/10 text-[#1D9BF0]'
              : 'border-[var(--border-subtle)] bg-[var(--surface-card)]/70 text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]'
          }`}
        >
          <span className="relative flex h-2 w-2" aria-hidden="true">
            {isRunning && (
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#1D9BF0] opacity-75" />
            )}
            <span
              className={`relative inline-flex h-2 w-2 rounded-full ${
                isRunning
                  ? 'bg-[#1D9BF0]'
                  : activeCampaign?.status === 'failed' || activeCampaign?.status === 'capped'
                    ? 'bg-rose-500'
                    : activeCampaign?.status === 'awaiting_topic' ||
                        activeCampaign?.status === 'awaiting_review'
                      ? 'bg-amber-400'
                      : activeCampaign?.status === 'published'
                        ? 'bg-emerald-500'
                        : 'bg-zinc-500'
              }`}
            />
          </span>
          <Activity className="hidden h-3 w-3 sm:inline" aria-hidden="true" />
          <span className="hidden max-w-[120px] truncate md:inline">{pipelineLabel}</span>
        </button>

        <button
          type="button"
          onClick={() => onToggleDrawer('budget')}
          data-testid="budget-pill"
          aria-expanded={openDrawer === 'budget'}
          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[12px] font-medium tabular-nums transition-colors duration-150 ${
            openDrawer === 'budget' ? 'border-[#1D9BF0]/50 bg-[#1D9BF0]/10 text-[#1D9BF0]' : budgetTone
          }`}
          title="Cumulative AI spend & budget cap"
        >
          <DollarSign className="h-3 w-3 opacity-75" aria-hidden="true" />
          <span>
            {formatUsd(globalSpendUsd)} / {formatUsd(globalCapUsd)}
          </span>
        </button>

        <button
          type="button"
          onClick={onToggleTheme}
          data-testid="theme-toggle"
          aria-label={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-[var(--text-secondary)] transition-colors duration-150 hover:border-[var(--border-subtle)] hover:bg-[var(--surface-card)] hover:text-[var(--text-primary)]"
        >
          {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </button>
      </div>
    </header>
  );
}
