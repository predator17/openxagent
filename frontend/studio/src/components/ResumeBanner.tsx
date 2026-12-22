import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Coins,
  Cpu,
  History,
  Loader2,
  Play,
  SlidersHorizontal,
} from 'lucide-react';
import {
  formatShortModelName,
  formatThinkingLabel,
  formatUsd,
  humanizeNode,
  THINKING_LEVEL_OPTIONS,
} from '../api';
import type {
  BudgetResponse,
  CampaignDetail,
  ProviderName,
  ResumeCampaignRequest,
  StudioModelPreferences,
  ThinkingLevel,
} from '../types';

interface ResumeBannerProps {
  campaign: CampaignDetail;
  modelPrefs: StudioModelPreferences;
  budget: BudgetResponse | null;
  resuming: boolean;
  compact?: boolean;
  onResume: (payload: ResumeCampaignRequest) => Promise<void>;
}

export function ResumeBanner({
  campaign,
  modelPrefs,
  budget,
  resuming,
  compact = false,
  onResume,
}: ResumeBannerProps) {
  const spendUsd = campaign.cost?.total_usd ?? 0;
  const capUsd = campaign.cost?.cap_usd ?? campaign.config?.budget_cap_usd ?? 5.0;
  const globalSpendUsd = budget?.global_spend_usd ?? 0;
  const globalCapUsd = budget?.global_cap_usd ?? 5.0;

  const isInterrupted = campaign.status === 'interrupted';
  const isCapped = campaign.status === 'capped';
  const isGlobalCapped = Boolean(budget && globalSpendUsd >= globalCapUsd - 1e-6);
  const isCapBlocked = isCapped || isGlobalCapped;

  const initialProvider: ProviderName = campaign.provider ?? modelPrefs.provider;
  const initialThinking: ThinkingLevel =
    campaign.thinking_level ?? campaign.config?.thinking_level ?? modelPrefs.thinking_level;

  const suggestedGlobalCap = isCapBlocked
    ? Math.min(500, Math.max(globalCapUsd, Math.ceil(globalSpendUsd + 5)))
    : Number(globalCapUsd.toFixed(2)) || 5.0;
  const suggestedCampaignCap =
    isCapped && spendUsd >= capUsd - 1e-6
      ? Math.min(500, Math.max(capUsd, Math.ceil(spendUsd + 5)))
      : Number(capUsd.toFixed(2)) || 5.0;

  const [tweaksOpen, setTweaksOpen] = useState(isCapBlocked);
  const [tweaked, setTweaked] = useState(false);
  const [userEditedGlobalCap, setUserEditedGlobalCap] = useState(false);
  const [userEditedBudgetCap, setUserEditedBudgetCap] = useState(false);
  const [budgetCapStr, setBudgetCapStr] = useState<string>(() => suggestedCampaignCap.toFixed(2));
  const [globalCapStr, setGlobalCapStr] = useState<string>(() => suggestedGlobalCap.toFixed(2));
  const [provider, setProvider] = useState<ProviderName>(initialProvider);
  const [thinkingLevel, setThinkingLevel] = useState<ThinkingLevel>(initialThinking);

  const parsedBudgetCap = Number.parseFloat(budgetCapStr);
  const budgetCap = Number.isFinite(parsedBudgetCap)
    ? Math.min(500, Math.max(0.1, parsedBudgetCap))
    : suggestedCampaignCap;
  const parsedGlobalCap = Number.parseFloat(globalCapStr);
  const globalCap = Number.isFinite(parsedGlobalCap)
    ? Math.min(500, Math.max(0.5, parsedGlobalCap))
    : suggestedGlobalCap;

  // Sync suggested caps & auto-open controls when budget loads or campaign changes
  useEffect(() => {
    setUserEditedGlobalCap(false);
    setUserEditedBudgetCap(false);
    setTweaked(false);
  }, [campaign.thread_id]);

  useEffect(() => {
    if (isCapBlocked) {
      setTweaksOpen(true);
    }
    if (!userEditedGlobalCap) {
      setGlobalCapStr(suggestedGlobalCap.toFixed(2));
    }
    if (!userEditedBudgetCap) {
      setBudgetCapStr(suggestedCampaignCap.toFixed(2));
    }
  }, [
    isCapBlocked,
    suggestedGlobalCap,
    suggestedCampaignCap,
    userEditedGlobalCap,
    userEditedBudgetCap,
  ]);

  const statusBadge = isCapBlocked
    ? {
        label: isGlobalCapped
          ? 'Global Budget Cap Reached · Resumable'
          : 'Budget Cap Reached · Resumable',
        cls: 'border-[#F59E0B]/35 bg-[#F59E0B]/12 text-[#F59E0B]',
      }
    : isInterrupted
      ? {
          label: 'Interrupted · Resumable',
          cls: 'border-[#F59E0B]/35 bg-[#F59E0B]/12 text-[#F59E0B]',
        }
      : {
          label: 'Paused on Error · Resumable',
          cls: 'border-[#FB7185]/35 bg-[#FB7185]/12 text-[#FB7185]',
        };

  const lastStage = campaign.last_completed_node;
  const shortModel = formatShortModelName(
    campaign.reasoning_model ?? campaign.config?.reasoning_model ?? modelPrefs.reasoning_model,
  );
  const reasonText =
    campaign.error ||
    (isGlobalCapped
      ? `Studio global budget cap reached (${formatUsd(globalSpendUsd, 2)} / ${formatUsd(globalCapUsd, 2)}). Raise the Global Cap below and resume cleanly from your saved checkpoint.`
      : isCapped
        ? 'Budget cap reached. Raise the budget cap below to resume from the last checkpoint.'
        : isInterrupted
          ? 'Interrupted before completion — ready to resume seamlessly from the last saved checkpoint.'
          : 'Generation paused on an error — ready to resume from the last saved checkpoint.');

  const handleResumeClick = async () => {
    const payload: ResumeCampaignRequest = {};
    if (isCapBlocked || userEditedBudgetCap || tweaked) {
      payload.budget_cap_usd = budgetCap;
    }
    if (isCapBlocked || userEditedGlobalCap) {
      payload.global_cap_usd = globalCap;
    }
    if (tweaked) {
      payload.provider = provider;
      payload.thinking_level = thinkingLevel;
    }
    await onResume(payload);
  };

  const card = (
    <section
      data-testid="resume-banner"
      className="overflow-hidden rounded-2xl border border-[#D4AF37]/32 bg-[#15151B] shadow-lg"
    >
      {/* Subtle brushed-gold hairline inlay */}
      <div className="h-[2px] w-full bg-gradient-to-r from-transparent via-[#D4AF37]/75 to-transparent" />

      <div className="p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${statusBadge.cls}`}
            >
              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
              <span>{statusBadge.label}</span>
            </span>

            <h2 className="mt-2.5 text-[18px] font-semibold tracking-tight text-[#F6F4EF]">
              Resume from Checkpoint
            </h2>
            <p className="mt-1 truncate text-[13px] text-[#A39E93]">
              {campaign.selected_topic?.title || campaign.demand}
            </p>
          </div>

          <button
            type="button"
            disabled={resuming}
            data-testid="resume-campaign-btn"
            onClick={() => void handleResumeClick()}
            className="inline-flex shrink-0 items-center gap-2 rounded-full bg-[#D4AF37] px-5 py-2.5 text-[13px] font-semibold text-[#09090B] transition-all duration-150 hover:bg-[#E5C458] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {resuming ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Resuming…</span>
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5 fill-current" />
                <span>Resume from Checkpoint</span>
              </>
            )}
          </button>
        </div>

        {/* Interruption / Error / Cap Reason (single semantic alert on page) */}
        <div
          role="alert"
          className={`mt-4 rounded-xl border px-3.5 py-2.5 text-[12.5px] leading-relaxed ${
            isCapBlocked || isInterrupted
              ? 'border-[#F59E0B]/35 bg-[#F59E0B]/10 text-[#F6F4EF]'
              : 'border-[#FB7185]/30 bg-[#FB7185]/10 text-[#FDA4AF]'
          }`}
        >
          <p>{reasonText}</p>
          {isCapBlocked && (
            <p
              data-testid="resume-cap-breakdown"
              className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11.5px] text-[#E8C96D] tabular-nums"
            >
              <span>
                Campaign: {formatUsd(spendUsd, 4)} / {formatUsd(capUsd, 2)}
              </span>
              <span aria-hidden="true" className="text-[#6E6A61]">
                ·
              </span>
              <span>
                Global: {formatUsd(globalSpendUsd, 2)} / {formatUsd(globalCapUsd, 2)}
              </span>
            </p>
          )}
        </div>

        {/* Checkpoint Telemetry Tiles */}
        <div className="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0F0F13] px-3.5 py-2.5">
            <div className="flex items-center gap-1.5 text-[11px] font-medium tracking-wider text-[#6E6A61] uppercase">
              <History className="h-3 w-3 text-[#E8C96D]" aria-hidden="true" />
              <span>Last Completed Stage</span>
            </div>
            <p
              data-testid="resume-last-stage"
              className="mt-1 text-[13px] font-semibold text-[#F6F4EF]"
            >
              {lastStage ? humanizeNode(lastStage) : 'Initial stage'}
            </p>
            {lastStage && (
              <p className="mt-0.5 font-mono text-[11px] text-[#A39E93]">{lastStage}</p>
            )}
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0F0F13] px-3.5 py-2.5">
            <div className="flex items-center gap-1.5 text-[11px] font-medium tracking-wider text-[#6E6A61] uppercase">
              <Coins className="h-3 w-3 text-[#E8C96D]" aria-hidden="true" />
              <span>Spend So Far</span>
            </div>
            <p className="mt-1 font-mono text-[13px] font-semibold text-[#F6F4EF] tabular-nums">
              {formatUsd(spendUsd, 4)}{' '}
              <span className="font-normal text-[#A39E93]">/ {formatUsd(capUsd, 2)}</span>
            </p>
            <p className="mt-0.5 font-mono text-[11px] text-[#A39E93] tabular-nums">
              Global: {formatUsd(globalSpendUsd, 2)} / {formatUsd(globalCapUsd, 2)}
            </p>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0F0F13] px-3.5 py-2.5">
            <div className="flex items-center gap-1.5 text-[11px] font-medium tracking-wider text-[#6E6A61] uppercase">
              <Cpu className="h-3 w-3 text-[#E8C96D]" aria-hidden="true" />
              <span>Saved Model Stack</span>
            </div>
            <p className="mt-1 truncate text-[13px] font-semibold text-[#F6F4EF]">{shortModel}</p>
            <p className="mt-0.5 text-[11px] text-[#A39E93]">
              {provider === 'gemini' ? 'Gemini API' : 'OpenRouter'} ·{' '}
              {formatThinkingLabel(thinkingLevel, true)} thinking
            </p>
          </div>
        </div>

        {/* Inline Budget Cap (Campaign + Global) & Model Tweaks */}
        <div className="mt-4 border-t border-[var(--border-subtle)] pt-3">
          <button
            type="button"
            data-testid="resume-tweaks-toggle"
            aria-expanded={tweaksOpen}
            onClick={() => setTweaksOpen((v) => !v)}
            className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[#A39E93] transition-colors hover:text-[#E8C96D]"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Adjust budget caps or model settings before resuming</span>
            {tweaksOpen ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>

          {tweaksOpen && (
            <div className="mt-3 flex flex-wrap items-center gap-3 rounded-xl border border-[var(--border-subtle)] bg-[#0F0F13] p-3 text-[12px]">
              <label className="inline-flex items-center gap-1.5 text-[#A39E93]">
                <span>Campaign Cap ($)</span>
                <input
                  type="number"
                  min={0.1}
                  max={500}
                  step={0.01}
                  value={budgetCapStr}
                  data-testid="resume-budget-cap-input"
                  onChange={(e) => {
                    setBudgetCapStr(e.target.value);
                    setUserEditedBudgetCap(true);
                    setTweaked(true);
                  }}
                  onBlur={() => setBudgetCapStr(budgetCap.toFixed(2))}
                  className="w-20 rounded-lg border border-[var(--border-strong)] bg-[#15151B] px-2 py-1 text-right font-mono text-[#F6F4EF] tabular-nums focus:border-[#D4AF37]/60 focus:outline-none"
                />
              </label>

              <label className="inline-flex items-center gap-1.5 text-[#E8C96D]">
                <span>Global Cap ($)</span>
                <input
                  type="number"
                  min={0.5}
                  max={500}
                  step={0.5}
                  value={globalCapStr}
                  data-testid="resume-global-cap-input"
                  onChange={(e) => {
                    setGlobalCapStr(e.target.value);
                    setUserEditedGlobalCap(true);
                  }}
                  onBlur={() => setGlobalCapStr(globalCap.toFixed(2))}
                  className="w-24 rounded-lg border border-[#D4AF37]/45 bg-[#15151B] px-2 py-1 text-right font-mono text-[#F6F4EF] tabular-nums focus:border-[#D4AF37] focus:outline-none"
                />
              </label>

              <label className="inline-flex items-center gap-1.5 text-[#A39E93]">
                <span>Provider</span>
                <select
                  value={provider}
                  data-testid="resume-provider-select"
                  onChange={(e) => {
                    setProvider(e.target.value === 'gemini' ? 'gemini' : 'openrouter');
                    setTweaked(true);
                  }}
                  className="rounded-lg border border-[var(--border-strong)] bg-[#15151B] px-2 py-1 text-[#F6F4EF]"
                >
                  <option value="openrouter">OpenRouter</option>
                  <option value="gemini">Gemini API</option>
                </select>
              </label>

              <label className="inline-flex items-center gap-1.5 text-[#A39E93]">
                <span>Thinking</span>
                <select
                  value={thinkingLevel}
                  data-testid="resume-thinking-select"
                  onChange={(e) => {
                    setThinkingLevel(e.target.value as ThinkingLevel);
                    setTweaked(true);
                  }}
                  className="rounded-lg border border-[var(--border-strong)] bg-[#15151B] px-2 py-1 text-[#F6F4EF]"
                >
                  {THINKING_LEVEL_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
        </div>
      </div>
    </section>
  );

  if (compact) {
    return <div className="mb-5">{card}</div>;
  }

  return (
    <div className="flex flex-1 flex-col items-center overflow-y-auto px-4 py-10 sm:px-8">
      <div className="my-auto w-full max-w-[760px] space-y-4">
        {card}

        {campaign.x_search_degraded && (
          <div
            data-testid="x-search-degraded-pill"
            className="inline-flex items-center gap-2 rounded-full border border-[#F59E0B]/35 bg-[#F59E0B]/10 px-3 py-1 text-[11.5px] font-medium text-[#F59E0B]"
          >
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>X live search offline (401) · using model-estimated signals</span>
          </div>
        )}
      </div>
    </div>
  );
}
