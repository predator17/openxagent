import {
  Activity,
  DollarSign,
  LayoutGrid,
  PanelLeft,
  PenLine,
  Radio,
  SlidersHorizontal,
  Sparkles,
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
      ? 'border-[#FB7185]/40 bg-[#FB7185]/10 text-[#FB7185]'
      : spendPct >= 0.8
        ? 'border-[#F59E0B]/40 bg-[#F59E0B]/10 text-[#F59E0B]'
        : 'border-[var(--border-subtle)] bg-[var(--surface-card)]/80 text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)]';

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
        : activeCampaign?.status === 'approved'
          ? 'Approved'
          : activeCampaign?.status === 'published'
            ? 'Published'
          : activeCampaign?.status === 'interrupted'
            ? 'Interrupted'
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
      {/* Left: Sidebar toggle + Minimal Obsidian-Gold Brand Mark */}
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
            className="inline-flex h-6 w-6 items-center justify-center rounded-md border border-[#D4AF37]/45 bg-[#15151B] text-[13px] font-bold text-[#E8C96D] shadow-[inset_0_1px_0_rgba(232,201,109,0.2)]"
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
                  ? 'border border-[#D4AF37]/30 bg-[#1C1C24] text-[#E8C96D] shadow-xs'
                  : 'border border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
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
                  ? 'border border-[#D4AF37]/30 bg-[#1C1C24] text-[#E8C96D] shadow-xs'
                  : 'border border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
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
                ? 'border-[#D4AF37]/45 bg-[#D4AF37]/12 text-[#E8C96D]'
                : 'border-[var(--border-subtle)] bg-[var(--surface-card)]/80 text-[var(--text-secondary)] hover:border-[#D4AF37]/30 hover:text-[var(--text-primary)]'
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Pick Angle</span>
          </button>
        )}
      </div>

      {/* Right: Grok Live X Badge · Model/Provider Pill · Quiet Pipeline Pill · Quiet Budget Pill */}
      <div className="flex items-center gap-2">
        {health?.x_search_backend === 'grok' && (
          <span
            data-testid="grok-x-search-badge"
            title={`Live X search powered by ${health.grok_x_search_model || 'x-ai/grok-4.7'}`}
            className="hidden items-center gap-1.5 rounded-full border border-[#D4AF37]/30 bg-[#D4AF37]/10 px-2.5 py-1 text-[11.5px] font-medium text-[#E8C96D] lg:inline-flex"
          >
            <Radio className="h-3 w-3 text-[#D4AF37]" aria-hidden="true" />
            <span>Grok 4.7 Live X</span>
          </span>
        )}

        <button
          type="button"
          onClick={onOpenModelSettings}
          data-testid="model-settings-pill"
          title="Configure API provider, models, and thinking level"
          className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-card)]/80 px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] transition-colors duration-150 hover:border-[#D4AF37]/35 hover:text-[var(--text-primary)]"
        >
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${
              providerReady ? 'bg-[#34D399]' : 'bg-[#F59E0B]'
            }`}
            aria-hidden="true"
          />
          <SlidersHorizontal
            className="hidden h-3 w-3 text-[#D4AF37]/80 sm:inline"
            aria-hidden="true"
          />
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
              ? 'border-[#D4AF37]/45 bg-[#D4AF37]/12 text-[#E8C96D]'
              : 'border-[var(--border-subtle)] bg-[var(--surface-card)]/80 text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]'
          }`}
        >
          <span className="relative flex h-2 w-2" aria-hidden="true">
            {isRunning && (
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#D4AF37] opacity-75" />
            )}
            <span
              className={`relative inline-flex h-2 w-2 rounded-full ${
                isRunning
                  ? 'bg-[#D4AF37]'
                  : activeCampaign?.status === 'failed' || activeCampaign?.status === 'capped'
                    ? 'bg-[#FB7185]'
                    : activeCampaign?.status === 'interrupted' ||
                        activeCampaign?.status === 'awaiting_topic' ||
                        activeCampaign?.status === 'awaiting_review'
                      ? 'bg-[#F59E0B]'
                      : activeCampaign?.status === 'approved' ||
                          activeCampaign?.status === 'published'
                        ? 'bg-[#34D399]'
                        : 'bg-[#6E6A61]'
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
            openDrawer === 'budget'
              ? 'border-[#D4AF37]/45 bg-[#D4AF37]/12 text-[#E8C96D]'
              : budgetTone
          }`}
          title="Cumulative AI spend & budget cap"
        >
          <DollarSign className="h-3 w-3 opacity-80" aria-hidden="true" />
          <span>
            {formatUsd(globalSpendUsd)} / {formatUsd(globalCapUsd)}
          </span>
        </button>
      </div>
    </header>
  );
}
