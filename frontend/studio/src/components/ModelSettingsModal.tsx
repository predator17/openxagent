import { useEffect, useMemo, useState } from 'react';
import {
  Brain,
  Check,
  ChevronDown,
  ChevronUp,
  Film,
  Image as ImageIcon,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Volume2,
  X,
} from 'lucide-react';
import {
  formatContextLength,
  formatShortModelName,
  formatThinkingLabel,
  resolveEffectiveThinkingEffort,
  THINKING_LEVEL_OPTIONS,
} from '../api';
import {
  ALL_IMAGE_ASPECT_RATIOS,
  ALL_VIDEO_ASPECT_RATIOS,
  IMAGE_BACKGROUND_OPTIONS,
  IMAGE_OUTPUT_FORMAT_OPTIONS,
  IMAGE_RESOLUTIONS,
  IMAGE_STYLE_PRESET_OPTIONS,
  VIDEO_CAMERA_MOTION_OPTIONS,
  VIDEO_FPS_OPTIONS,
  VIDEO_RESOLUTIONS_ALL,
} from '../mediaParams';
import type {
  CatalogModelItem,
  HealthResponse,
  ImageBackground,
  ImageOutputFormat,
  ImageResolution,
  ProviderModelsResponse,
  ProviderName,
  StudioMediaPreferences,
  StudioModelPreferences,
  ThinkingLevel,
  VideoFps,
  VideoResolution,
} from '../types';

type PickerSlot = 'reasoning' | 'image' | 'video';

interface ModelSettingsModalProps {
  open: boolean;
  health: HealthResponse | null;
  prefs: StudioModelPreferences;
  mediaPrefs: StudioMediaPreferences;
  catalog: ProviderModelsResponse | null;
  loadingCatalog: boolean;
  onClose: () => void;
  onChangeProvider: (provider: ProviderName) => void;
  onUpdatePrefs: (patch: Partial<StudioModelPreferences>) => void;
  onUpdateMediaPrefs: (patch: Partial<StudioMediaPreferences>) => void;
  onResetDefaults: () => void;
  onRefreshCatalog: () => Promise<void>;
}

const MAX_RENDERED_OPTIONS = 60;

function formatItemPricing(item: CatalogModelItem): string | null {
  if (item.pricing_summary) return item.pricing_summary;
  if (
    typeof item.input_cost_per_1m === 'number' &&
    typeof item.output_cost_per_1m === 'number'
  ) {
    return `$${item.input_cost_per_1m.toFixed(2)} / $${item.output_cost_per_1m.toFixed(2)} / 1M`;
  }
  return null;
}

interface ModelPickerRowProps {
  slot: PickerSlot;
  label: string;
  icon: React.ReactNode;
  selectedId: string;
  items: CatalogModelItem[];
  expanded: boolean;
  onToggleExpand: () => void;
  onSelect: (id: string) => void;
}

function ModelPickerRow({
  slot,
  label,
  icon,
  selectedId,
  items,
  expanded,
  onToggleExpand,
  onSelect,
}: ModelPickerRowProps) {
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (!expanded) setQuery('');
  }, [expanded]);

  const selectedItem = useMemo(
    () => items.find((m) => m.id === selectedId) ?? null,
    [items, selectedId],
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matched = q
      ? items.filter(
          (m) =>
            m.id.toLowerCase().includes(q) ||
            m.name.toLowerCase().includes(q) ||
            (m.description ?? '').toLowerCase().includes(q),
        )
      : items;
    return [...matched].sort((a, b) => {
      if (a.recommended !== b.recommended) return a.recommended ? -1 : 1;
      if (a.id === selectedId) return -1;
      if (b.id === selectedId) return 1;
      return 0;
    });
  }, [items, query, selectedId]);

  const visibleItems = filtered.slice(0, MAX_RENDERED_OPTIONS);
  const selectedPricing = selectedItem ? formatItemPricing(selectedItem) : null;
  const selectedCtx = formatContextLength(selectedItem?.context_length);

  return (
    <div
      data-testid={`model-picker-${slot}`}
      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)]"
    >
      <button
        type="button"
        onClick={onToggleExpand}
        aria-expanded={expanded}
        data-testid={`model-picker-${slot}-trigger`}
        className="flex w-full items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-left transition-colors hover:bg-[var(--surface-elevated)]"
      >
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[var(--surface-card)] text-[#D4AF37]">
            {icon}
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-[11.5px] font-medium text-[var(--text-muted)]">{label}</span>
              {selectedItem?.recommended && (
                <span className="rounded-full border border-[#D4AF37]/25 bg-[#D4AF37]/12 px-1.5 py-0.2 text-[10px] font-medium text-[#E8C96D]">
                  Recommended
                </span>
              )}
              {selectedItem?.has_native_audio && (
                <span className="inline-flex items-center gap-0.5 rounded-full bg-[#34D399]/12 px-1.5 py-0.2 text-[10px] font-medium text-[#34D399]">
                  <Volume2 className="h-2.5 w-2.5" />
                  Audio
                </span>
              )}
            </div>
            <p className="truncate text-[13px] font-medium text-[var(--text-primary)]">
              {selectedItem?.name || formatShortModelName(selectedId)}
            </p>
            <p className="truncate font-mono text-[11px] text-[var(--text-muted)]">{selectedId}</p>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <div className="hidden text-right sm:block">
            {selectedPricing && (
              <p className="text-[11px] text-[var(--text-secondary)] tabular-nums">
                {selectedPricing}
              </p>
            )}
            {selectedCtx && (
              <p className="text-[10.5px] text-[var(--text-muted)] tabular-nums">{selectedCtx}</p>
            )}
          </div>
          {expanded ? (
            <ChevronUp className="h-4 w-4 text-[var(--text-muted)]" />
          ) : (
            <ChevronDown className="h-4 w-4 text-[var(--text-muted)]" />
          )}
        </div>
      </button>

      {expanded && (
        <div className="border-t border-[var(--border-subtle)] p-2.5">
          <div className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1.5 focus-within:border-[#D4AF37]/55">
            <Search className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              data-testid="model-picker-search"
              placeholder={`Search ${items.length} ${label.toLowerCase()} models by name or ID…`}
              autoFocus
              className="min-w-0 flex-1 bg-transparent text-[12.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                aria-label="Clear model search"
                className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>

          <div className="mt-1.5 flex items-center justify-between px-1 text-[11px] text-[var(--text-muted)] tabular-nums">
            <span>
              {filtered.length === items.length
                ? `${items.length} available`
                : `${filtered.length} matching of ${items.length}`}
            </span>
            {filtered.length > MAX_RENDERED_OPTIONS && (
              <span>Showing top {MAX_RENDERED_OPTIONS} — refine search</span>
            )}
          </div>

          <ul
            role="listbox"
            aria-label={`${label} models`}
            className="mt-1.5 max-h-[220px] space-y-1 overflow-y-auto pr-0.5"
          >
            {visibleItems.length === 0 ? (
              <li className="px-3 py-4 text-center text-[12px] text-[var(--text-muted)]">
                No models match &ldquo;{query}&rdquo;.
              </li>
            ) : (
              visibleItems.map((item) => {
                const isSelected = item.id === selectedId;
                const price = formatItemPricing(item);
                const ctx = formatContextLength(item.context_length);
                const resChip =
                  item.supported_resolutions && item.supported_resolutions.length > 0
                    ? item.supported_resolutions.join(' · ')
                    : null;
                const durChip =
                  item.supported_durations && item.supported_durations.length > 0
                    ? `${Math.min(...item.supported_durations)}–${Math.max(...item.supported_durations)}s`
                    : null;

                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      data-testid={`model-option-${item.id}`}
                      onClick={() => {
                        onSelect(item.id);
                        onToggleExpand();
                      }}
                      className={`flex w-full items-start justify-between gap-2.5 rounded-lg border px-2.5 py-2 text-left transition-colors ${
                        isSelected
                          ? 'border-[#D4AF37]/45 bg-[#D4AF37]/12'
                          : 'border-transparent hover:border-[var(--border-subtle)] hover:bg-[var(--surface-card)]'
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate text-[12.5px] font-medium text-[var(--text-primary)]">
                            {item.name}
                          </span>
                          {item.recommended && (
                            <span className="rounded-full bg-[#D4AF37]/15 px-1.5 py-0.2 text-[10px] font-medium text-[#E8C96D]">
                              Recommended
                            </span>
                          )}
                          {item.has_native_audio && (
                            <span className="rounded-full bg-[#34D399]/12 px-1.5 py-0.2 text-[10px] font-medium text-[#34D399]">
                              {item.supports_audio_toggle ? 'Audio Toggle' : 'Native Audio'}
                            </span>
                          )}
                          {item.supported_backgrounds && item.supported_backgrounds.length > 0 && (
                            <span className="rounded-full bg-[#D4AF37]/12 px-1.5 py-0.2 text-[10px] font-medium text-[#E8C96D]">
                              Alpha BG
                            </span>
                          )}
                        </div>
                        <p className="truncate font-mono text-[10.5px] text-[var(--text-muted)]">
                          {item.id}
                        </p>
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10.5px] text-[var(--text-secondary)] tabular-nums">
                          {price && (
                            <span className="rounded bg-[var(--surface-elevated)] px-1.5 py-0.5">
                              {price}
                            </span>
                          )}
                          {ctx && (
                            <span className="rounded bg-[var(--surface-elevated)] px-1.5 py-0.5">
                              {ctx}
                            </span>
                          )}
                          {item.max_effort && (
                            <span className="rounded bg-[var(--surface-elevated)] px-1.5 py-0.5">
                              max: {item.max_effort}
                            </span>
                          )}
                          {resChip && (
                            <span className="rounded bg-[var(--surface-elevated)] px-1.5 py-0.5">
                              {resChip}
                            </span>
                          )}
                          {durChip && (
                            <span className="rounded bg-[var(--surface-elevated)] px-1.5 py-0.5">
                              {durChip}
                            </span>
                          )}
                        </div>
                      </div>

                      {isSelected && <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#D4AF37]" />}
                    </button>
                  </li>
                );
              })
            )}
          </ul>
        </div>
      )}
    </div>
  );
}

export function ModelSettingsModal({
  open,
  health,
  prefs,
  mediaPrefs,
  catalog,
  loadingCatalog,
  onClose,
  onChangeProvider,
  onUpdatePrefs,
  onUpdateMediaPrefs,
  onResetDefaults,
  onRefreshCatalog,
}: ModelSettingsModalProps) {
  const [expandedSlot, setExpandedSlot] = useState<PickerSlot | null>(null);

  useEffect(() => {
    if (!open) {
      setExpandedSlot(null);
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const reasoningItem = useMemo(
    () => catalog?.reasoning.find((m) => m.id === prefs.reasoning_model) ?? null,
    [catalog, prefs.reasoning_model],
  );

  if (!open) return null;

  const openrouterConfigured =
    health?.providers?.openrouter?.configured ?? health?.openrouter_configured ?? true;
  const geminiConfigured =
    health?.providers?.gemini?.configured ?? health?.gemini_configured ?? false;

  const effectiveEffort = resolveEffectiveThinkingEffort(
    prefs.thinking_level,
    reasoningItem,
    prefs.provider,
  );
  const selectedThinkingLabel = formatThinkingLabel(prefs.thinking_level, false);
  const totalModelsCount =
    (catalog?.reasoning.length ?? 0) +
    (catalog?.image.length ?? 0) +
    (catalog?.video.length ?? 0);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="presentation"
    >
      <div
        className="fixed inset-0 bg-black/70 backdrop-blur-[2px]"
        onClick={onClose}
        aria-hidden="true"
      />

      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="model-settings-title"
        data-testid="model-settings-modal"
        className="relative z-10 flex max-h-[88vh] w-full max-w-[580px] flex-col overflow-hidden rounded-2xl border border-[#D4AF37]/30 bg-[var(--surface-card)] shadow-2xl"
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <Sparkles className="h-4 w-4 text-[#D4AF37]" />
            <div>
              <h2
                id="model-settings-title"
                className="text-[15px] font-semibold text-[var(--text-primary)]"
              >
                Models &amp; Thinking
              </h2>
              <p className="text-[11.5px] text-[var(--text-muted)]">
                {catalog?.live
                  ? `Live catalog · ${totalModelsCount} models`
                  : catalog
                    ? `Curated defaults · ${totalModelsCount} models`
                    : 'Loading provider catalog…'}
                {catalog?.from_cache ? ' (cached)' : ''}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={loadingCatalog}
              onClick={() => void onRefreshCatalog()}
              data-testid="refresh-models-btn"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[#D4AF37]/40 hover:text-[var(--text-primary)] disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingCatalog ? 'animate-spin' : ''}`} />
              <span>Refresh models</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              data-testid="close-model-settings-btn"
              aria-label="Close model settings"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--surface-elevated)] hover:text-[var(--text-primary)]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {/* 1. API Provider Toggle */}
          <section>
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[12px] font-medium text-[var(--text-secondary)]">
                API Provider
              </span>
            </div>
            <div
              role="group"
              aria-label="API Provider"
              data-testid="provider-toggle"
              className="grid grid-cols-2 gap-2"
            >
              <button
                type="button"
                aria-pressed={prefs.provider === 'openrouter'}
                data-testid="provider-openrouter-btn"
                onClick={() => onChangeProvider('openrouter')}
                className={`flex items-start gap-2.5 rounded-xl border p-3 text-left transition-all ${
                  prefs.provider === 'openrouter'
                    ? 'border-[#D4AF37]/55 bg-[#D4AF37]/12'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-panel)] hover:border-[var(--border-strong)]'
                }`}
              >
                <span
                  className={`mt-1 h-2 w-2 shrink-0 rounded-full ${
                    openrouterConfigured ? 'bg-[#34D399]' : 'bg-[#F59E0B]'
                  }`}
                  title={
                    openrouterConfigured ? 'OpenRouter key configured' : 'OpenRouter key missing'
                  }
                />
                <div className="min-w-0">
                  <p className="text-[13px] font-semibold text-[var(--text-primary)]">OpenRouter</p>
                  <p className="mt-0.5 text-[11.5px] text-[var(--text-muted)]">
                    {openrouterConfigured ? 'All live frontier models' : 'Key missing in .env'}
                  </p>
                </div>
              </button>

              <button
                type="button"
                aria-pressed={prefs.provider === 'gemini'}
                data-testid="provider-gemini-btn"
                onClick={() => onChangeProvider('gemini')}
                className={`flex items-start gap-2.5 rounded-xl border p-3 text-left transition-all ${
                  prefs.provider === 'gemini'
                    ? 'border-[#D4AF37]/55 bg-[#D4AF37]/12'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-panel)] hover:border-[var(--border-strong)]'
                }`}
              >
                <span
                  className={`mt-1 h-2 w-2 shrink-0 rounded-full ${
                    geminiConfigured ? 'bg-[#34D399]' : 'bg-[#F59E0B]'
                  }`}
                  title={geminiConfigured ? 'Gemini API key configured' : 'Gemini API key missing'}
                />
                <div className="min-w-0">
                  <p className="text-[13px] font-semibold text-[var(--text-primary)]">
                    Google Gemini API
                  </p>
                  <p className="mt-0.5 text-[11.5px] text-[var(--text-muted)]">
                    {geminiConfigured ? 'Direct AI Studio models' : 'Key missing in .env'}
                  </p>
                </div>
              </button>
            </div>
          </section>

          {/* 2. Thinking Level Selector */}
          <section>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-[12px] font-medium text-[var(--text-secondary)]">
                Thinking Level
              </span>
              <span
                data-testid="effective-thinking-badge"
                className="rounded-full border border-[#D4AF37]/30 bg-[#D4AF37]/12 px-2.5 py-0.5 text-[11.5px] font-medium text-[#E8C96D]"
              >
                {selectedThinkingLabel} &rarr; {effectiveEffort}
              </span>
            </div>
            <div
              role="radiogroup"
              aria-label="Thinking level"
              data-testid="thinking-level-select"
              className="grid grid-cols-3 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-1 sm:grid-cols-6"
            >
              {THINKING_LEVEL_OPTIONS.map((opt) => {
                const active = prefs.thinking_level === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    data-testid={`thinking-level-${opt.value}`}
                    onClick={() => onUpdatePrefs({ thinking_level: opt.value as ThinkingLevel })}
                    className={`rounded-lg px-2 py-1.5 text-[12px] font-semibold transition-all ${
                      active
                        ? 'bg-[#D4AF37] text-[#09090B] shadow-2xs'
                        : 'text-[var(--text-secondary)] hover:bg-[var(--surface-elevated)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
            <p className="mt-1.5 text-[11.5px] text-[var(--text-muted)]">
              Default is Maximum across OpenRouter and Direct Gemini API (auto-resolves to the
              highest effort supported by the active reasoning model).
            </p>
          </section>

          {/* 3. Dynamic Searchable Model Pickers */}
          <section className="space-y-2.5">
            <span className="block text-[12px] font-medium text-[var(--text-secondary)]">
              Active Models
            </span>

            <ModelPickerRow
              slot="reasoning"
              label="Reasoning & Writing"
              icon={<Brain className="h-3.5 w-3.5" />}
              selectedId={prefs.reasoning_model}
              items={catalog?.reasoning ?? []}
              expanded={expandedSlot === 'reasoning'}
              onToggleExpand={() =>
                setExpandedSlot((prev) => (prev === 'reasoning' ? null : 'reasoning'))
              }
              onSelect={(id) => onUpdatePrefs({ reasoning_model: id })}
            />

            <ModelPickerRow
              slot="image"
              label="Image Generation"
              icon={<ImageIcon className="h-3.5 w-3.5" />}
              selectedId={prefs.image_model}
              items={catalog?.image ?? []}
              expanded={expandedSlot === 'image'}
              onToggleExpand={() =>
                setExpandedSlot((prev) => (prev === 'image' ? null : 'image'))
              }
              onSelect={(id) => onUpdatePrefs({ image_model: id })}
            />

            <ModelPickerRow
              slot="video"
              label="Video Generation"
              icon={<Film className="h-3.5 w-3.5" />}
              selectedId={prefs.video_model}
              items={catalog?.video ?? []}
              expanded={expandedSlot === 'video'}
              onToggleExpand={() =>
                setExpandedSlot((prev) => (prev === 'video' ? null : 'video'))
              }
              onSelect={(id) => onUpdatePrefs({ video_model: id })}
            />
          </section>

          {/* 4. Default Media Parameters (persisted in localStorage) */}
          <section
            data-testid="settings-media-defaults"
            className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5"
          >
            <div className="flex items-center justify-between">
              <span className="text-[12px] font-medium text-[var(--text-secondary)]">
                Default Media Parameters
              </span>
              <span className="text-[10.5px] text-[var(--text-muted)]">Saved locally</span>
            </div>

            <div className="grid grid-cols-2 gap-2.5 text-[11.5px] sm:grid-cols-3">
              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Image Count
                </span>
                <select
                  value={mediaPrefs.image_count}
                  data-testid="settings-image-count"
                  onChange={(e) =>
                    onUpdateMediaPrefs({
                      image_count: Number.parseInt(e.target.value, 10) || 0,
                    })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {[0, 1, 2, 3, 4].map((n) => (
                    <option key={n} value={n}>
                      {n === 0 ? '0 (Off)' : `${n} image${n > 1 ? 's' : ''}`}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Image Resolution
                </span>
                <select
                  value={mediaPrefs.image_resolution}
                  data-testid="settings-image-resolution"
                  onChange={(e) =>
                    onUpdateMediaPrefs({ image_resolution: e.target.value as ImageResolution })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {IMAGE_RESOLUTIONS.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Image Ratio
                </span>
                <select
                  value={mediaPrefs.image_aspect_ratio}
                  data-testid="settings-image-ratio"
                  onChange={(e) => onUpdateMediaPrefs({ image_aspect_ratio: e.target.value })}
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 font-mono text-[var(--text-primary)]"
                >
                  {ALL_IMAGE_ASPECT_RATIOS.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Image Format
                </span>
                <select
                  value={mediaPrefs.image_output_format}
                  data-testid="settings-image-format"
                  onChange={(e) =>
                    onUpdateMediaPrefs({
                      image_output_format: e.target.value as ImageOutputFormat,
                    })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {IMAGE_OUTPUT_FORMAT_OPTIONS.map((f) => (
                    <option key={f.value} value={f.value}>
                      {f.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Background
                </span>
                <select
                  value={mediaPrefs.image_background}
                  data-testid="settings-image-background"
                  onChange={(e) =>
                    onUpdateMediaPrefs({ image_background: e.target.value as ImageBackground })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {IMAGE_BACKGROUND_OPTIONS.map((bg) => (
                    <option key={bg.value} value={bg.value}>
                      {bg.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Style Preset
                </span>
                <select
                  value={mediaPrefs.image_style_preset}
                  data-testid="settings-image-style"
                  onChange={(e) => onUpdateMediaPrefs({ image_style_preset: e.target.value })}
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {IMAGE_STYLE_PRESET_OPTIONS.map((st) => (
                    <option key={st.value || 'auto'} value={st.value}>
                      {st.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Video Resolution
                </span>
                <select
                  value={mediaPrefs.video_resolution}
                  data-testid="settings-video-resolution"
                  onChange={(e) =>
                    onUpdateMediaPrefs({ video_resolution: e.target.value as VideoResolution })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {VIDEO_RESOLUTIONS_ALL.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Video Ratio
                </span>
                <select
                  value={mediaPrefs.video_aspect_ratio}
                  data-testid="settings-video-ratio"
                  onChange={(e) => onUpdateMediaPrefs({ video_aspect_ratio: e.target.value })}
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 font-mono text-[var(--text-primary)]"
                >
                  {ALL_VIDEO_ASPECT_RATIOS.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Video FPS
                </span>
                <select
                  value={mediaPrefs.video_fps}
                  data-testid="settings-video-fps"
                  onChange={(e) =>
                    onUpdateMediaPrefs({
                      video_fps: (Number.parseInt(e.target.value, 10) || 24) as VideoFps,
                    })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {VIDEO_FPS_OPTIONS.map((f) => (
                    <option key={f.value} value={f.value}>
                      {f.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-[10.5px] text-[var(--text-muted)]">
                  Camera Motion
                </span>
                <select
                  value={mediaPrefs.video_camera_motion}
                  data-testid="settings-video-camera-motion"
                  onChange={(e) => onUpdateMediaPrefs({ video_camera_motion: e.target.value })}
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[var(--text-primary)]"
                >
                  {VIDEO_CAMERA_MOTION_OPTIONS.map((m) => (
                    <option key={m.value || 'auto'} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="col-span-2 flex items-center gap-2 pt-3 text-[11.5px] text-[var(--text-secondary)]">
                <input
                  type="checkbox"
                  checked={mediaPrefs.video_generate_audio}
                  data-testid="settings-video-audio"
                  onChange={(e) => onUpdateMediaPrefs({ video_generate_audio: e.target.checked })}
                  className="h-3.5 w-3.5 accent-[#D4AF37]"
                />
                <span>Generate video with Sound &amp; Music</span>
              </label>
            </div>
          </section>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] px-5 py-3.5">
          <button
            type="button"
            onClick={onResetDefaults}
            data-testid="reset-model-defaults-btn"
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--surface-card)] hover:text-[var(--text-primary)]"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span>Reset defaults</span>
          </button>

          <button
            type="button"
            onClick={onClose}
            data-testid="model-settings-done-btn"
            className="rounded-full bg-[#D4AF37] px-4 py-1.5 text-[12.5px] font-semibold text-[#09090B] transition-colors hover:bg-[#E5C458]"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
