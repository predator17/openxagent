import { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Download,
  Film,
  Image as ImageIcon,
  Loader2,
  Plus,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { estimateOmniVideoUsd, formatShortModelName } from '../api';
import {
  getSupportedImageAspectRatios,
  getSupportedImageBackgrounds,
  getSupportedImageOutputFormats,
  getSupportedImageResolutions,
  getSupportedVideoAspectRatios,
  getSupportedVideoDurations,
  getSupportedVideoResolutions,
  IMAGE_BACKGROUND_OPTIONS,
  IMAGE_OUTPUT_FORMAT_OPTIONS,
  VIDEO_CAMERA_MOTION_OPTIONS,
  VIDEO_FPS_OPTIONS,
} from '../mediaParams';
import type {
  CampaignDetail,
  ImageBackground,
  ImageOutputFormat,
  ImageResolution,
  MediaAsset,
  MediaRegenerateRequest,
  ProviderModelsResponse,
  ReviewDecision,
  StudioMediaPreferences,
  StudioModelPreferences,
  VideoFps,
  VideoResolution,
  XConnectionStatus,
} from '../types';
import { AutoTextarea, CharRing } from './XThreadComposer';

const QUICK_ASPECT_RATIOS = ['16:9', '1:1', '9:16'] as const;
const STYLE_PRESETS = ['Editorial', 'Minimal 3D', 'Data Graphic', 'Cinematic'] as const;

function slugify(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, '-');
}

function normalizeStyleToPresetKey(styleLabel: string): string {
  const lower = styleLabel.trim().toLowerCase();
  const map: Record<string, string> = {
    editorial: 'editorial',
    'minimal 3d': '3d_render',
    '3d render': '3d_render',
    'data graphic': 'minimalist',
    minimalist: 'minimalist',
    cinematic: 'cinematic',
    photoreal: 'photoreal',
    'cyber noir': 'cyber_noir',
  };
  return map[lower] ?? lower.replace(/\s+/g, '_');
}

function buildAssetSpecChips(asset: MediaAsset): string[] {
  const chips: string[] = [];
  if (asset.kind === 'image') {
    if (asset.width_px && asset.height_px) {
      chips.push(`${asset.width_px}×${asset.height_px}`);
    }
    if (asset.resolution) {
      chips.push(asset.resolution);
    }
    if (asset.aspect_ratio) {
      chips.push(asset.aspect_ratio);
    }
    const fmt = (asset.output_format || asset.mime_type?.split('/')[1] || 'png').toUpperCase();
    chips.push(fmt);
    if (typeof asset.seed === 'number') {
      chips.push(`Seed ${asset.seed}`);
    }
  } else {
    const res = asset.resolution || (asset.height_px ? `${asset.height_px}p` : null);
    if (res) chips.push(res);
    if (asset.duration_s) chips.push(`${asset.duration_s}s`);
    if (asset.aspect_ratio) chips.push(asset.aspect_ratio);
    chips.push(`${asset.fps ?? 24}fps`);
    chips.push(asset.has_audio === false ? 'Muted' : 'Audio ON');
    if (typeof asset.seed === 'number') {
      chips.push(`Seed ${asset.seed}`);
    }
  }
  return chips;
}

interface StoryboardCanvasProps {
  campaign: CampaignDetail;
  modelPrefs: StudioModelPreferences;
  mediaPrefs: StudioMediaPreferences;
  catalog: ProviderModelsResponse | null;
  posts: string[];
  selectedAssetId: string | null;
  onSelectAsset: (assetId: string) => void;
  regenerating: boolean;
  dryRun: boolean;
  onToggleDryRun: (v: boolean) => void;
  reviewing: boolean;
  onSubmitReview: (decision: ReviewDecision, feedback?: string) => Promise<void>;
  publishing: boolean;
  xStatus: XConnectionStatus | null;
  onUpdatePost: (index: number, value: string) => void;
  onAttachAssetToTweet: (assetId: string, tweetIndex: number) => void;
  onRegenerateMedia: (payload: MediaRegenerateRequest) => Promise<void>;
  onPublishClick: () => void;
  onOpenLivePublish: () => void;
}

export function StoryboardCanvas({
  campaign,
  modelPrefs,
  mediaPrefs,
  catalog,
  posts,
  selectedAssetId,
  onSelectAsset,
  regenerating,
  dryRun,
  onToggleDryRun,
  reviewing,
  onSubmitReview,
  publishing,
  xStatus,
  onUpdatePost,
  onAttachAssetToTweet,
  onRegenerateMedia,
  onPublishClick,
  onOpenLivePublish,
}: StoryboardCanvasProps) {
  const media = campaign.media ?? [];
  const activeAsset: MediaAsset | null =
    media.find((m) => m.asset_id === selectedAssetId) ?? media[0] ?? null;

  const selectedImageModel = useMemo(
    () => catalog?.image.find((m) => m.id === modelPrefs.image_model) ?? null,
    [catalog, modelPrefs.image_model],
  );
  const selectedVideoModel = useMemo(
    () => catalog?.video.find((m) => m.id === modelPrefs.video_model) ?? null,
    [catalog, modelPrefs.video_model],
  );

  const supportedImageResolutions = useMemo(
    () => getSupportedImageResolutions(selectedImageModel),
    [selectedImageModel],
  );
  const supportedImageRatios = useMemo(
    () => getSupportedImageAspectRatios(selectedImageModel),
    [selectedImageModel],
  );
  const supportedImageBackgrounds = useMemo(
    () => getSupportedImageBackgrounds(selectedImageModel, modelPrefs.image_model),
    [selectedImageModel, modelPrefs.image_model],
  );
  const supportedImageFormats = useMemo(
    () => getSupportedImageOutputFormats(selectedImageModel),
    [selectedImageModel],
  );
  const supportedVideoResolutions = useMemo(
    () => getSupportedVideoResolutions(selectedVideoModel),
    [selectedVideoModel],
  );
  const supportedVideoRatios = useMemo(
    () => getSupportedVideoAspectRatios(selectedVideoModel),
    [selectedVideoModel],
  );
  const supportedVideoDurations = useMemo(
    () => getSupportedVideoDurations(selectedVideoModel),
    [selectedVideoModel],
  );

  const [kind, setKind] = useState<'image' | 'video'>(activeAsset?.kind ?? 'image');
  const [prompt, setPrompt] = useState(
    activeAsset?.prompt || campaign.selected_topic?.title || campaign.demand || '',
  );
  const [aspectRatio, setAspectRatio] = useState<string>(
    activeAsset?.aspect_ratio ||
      campaign.config?.image_aspect_ratio ||
      mediaPrefs.image_aspect_ratio ||
      '16:9',
  );
  const [style, setStyle] = useState<string>(activeAsset?.style || 'Editorial');
  const [imageResolution, setImageResolution] = useState<ImageResolution>(
    (activeAsset?.resolution as ImageResolution) ||
      (campaign.config?.image_resolution as ImageResolution) ||
      mediaPrefs.image_resolution ||
      '1K',
  );
  const [imageBackground, setImageBackground] = useState<ImageBackground>(
    campaign.config?.image_background ?? mediaPrefs.image_background ?? 'opaque',
  );
  const [imageOutputFormat, setImageOutputFormat] = useState<ImageOutputFormat>(
    (activeAsset?.output_format as ImageOutputFormat) ||
      campaign.config?.image_output_format ||
      mediaPrefs.image_output_format ||
      'png',
  );
  const [imageOutputQuality, setImageOutputQuality] = useState<number>(
    campaign.config?.image_output_quality ?? mediaPrefs.image_output_quality ?? 92,
  );

  const [resolution, setResolution] = useState<VideoResolution>(
    campaign.config?.video_resolution ?? mediaPrefs.video_resolution ?? '720p',
  );
  const [durationS, setDurationS] = useState<number>(
    campaign.config?.video_duration_s ?? mediaPrefs.video_duration_s ?? 4,
  );
  const [videoGenerateAudio, setVideoGenerateAudio] = useState<boolean>(
    activeAsset?.has_audio ??
      campaign.config?.video_generate_audio ??
      mediaPrefs.video_generate_audio ??
      true,
  );
  const [videoAudioPrompt, setVideoAudioPrompt] = useState<string>(
    campaign.config?.video_audio_prompt ?? mediaPrefs.video_audio_prompt ?? '',
  );
  const [videoFps, setVideoFps] = useState<VideoFps>(
    ((activeAsset?.fps as VideoFps | undefined) ??
      campaign.config?.video_fps ??
      mediaPrefs.video_fps ??
      24) as VideoFps,
  );
  const [videoCameraMotion, setVideoCameraMotion] = useState<string>(
    campaign.config?.video_camera_motion ?? mediaPrefs.video_camera_motion ?? '',
  );
  const [negativePrompt, setNegativePrompt] = useState<string>(
    campaign.config?.image_negative_prompt ?? mediaPrefs.image_negative_prompt ?? '',
  );
  const [seed, setSeed] = useState<number | null>(
    activeAsset?.seed ?? campaign.config?.image_seed ?? null,
  );

  const [tweetIndex, setTweetIndex] = useState<number>(activeAsset?.attached_tweet_index ?? 0);
  const [creatingNew, setCreatingNew] = useState(false);
  const [paramsOpen, setParamsOpen] = useState(false);

  useEffect(() => {
    if (!creatingNew && activeAsset) {
      setKind(activeAsset.kind);
      setPrompt(activeAsset.prompt || campaign.selected_topic?.title || campaign.demand);
      setAspectRatio(
        activeAsset.aspect_ratio ||
          (activeAsset.kind === 'video'
            ? campaign.config?.video_aspect_ratio
            : campaign.config?.image_aspect_ratio) ||
          '16:9',
      );
      setStyle(activeAsset.style || 'Editorial');
      if (activeAsset.kind === 'image') {
        if (activeAsset.resolution) {
          setImageResolution(activeAsset.resolution as ImageResolution);
        }
        if (activeAsset.output_format) {
          setImageOutputFormat(activeAsset.output_format as ImageOutputFormat);
        }
        setNegativePrompt(campaign.config?.image_negative_prompt ?? '');
        setSeed(activeAsset.seed ?? campaign.config?.image_seed ?? null);
      } else {
        if (activeAsset.duration_s) {
          setDurationS(Math.max(3, Math.min(30, Math.round(activeAsset.duration_s))));
        }
        if (activeAsset.resolution) {
          setResolution(activeAsset.resolution as VideoResolution);
        }
        if (typeof activeAsset.has_audio === 'boolean') {
          setVideoGenerateAudio(activeAsset.has_audio);
        }
        if (activeAsset.fps === 24 || activeAsset.fps === 30 || activeAsset.fps === 60) {
          setVideoFps(activeAsset.fps);
        }
        setNegativePrompt(campaign.config?.video_negative_prompt ?? '');
        setSeed(activeAsset.seed ?? campaign.config?.video_seed ?? null);
      }
      setTweetIndex(activeAsset.attached_tweet_index ?? 0);
    }
  }, [
    activeAsset?.asset_id,
    creatingNew,
    campaign.selected_topic?.title,
    campaign.demand,
    campaign.config,
    activeAsset,
  ]);

  const handleStartNew = (newKind: 'image' | 'video') => {
    setCreatingNew(true);
    setKind(newKind);
    setPrompt(
      newKind === 'video'
        ? `${durationS}-second smooth editorial motion graphic with synchronized sound illustrating: ${campaign.selected_topic?.title || campaign.demand}`
        : `Clean editorial illustration for X post about: ${campaign.selected_topic?.title || campaign.demand}`,
    );
    setAspectRatio(
      newKind === 'video'
        ? (campaign.config?.video_aspect_ratio ?? mediaPrefs.video_aspect_ratio ?? '16:9')
        : (campaign.config?.image_aspect_ratio ?? mediaPrefs.image_aspect_ratio ?? '16:9'),
    );
    setNegativePrompt(
      newKind === 'video'
        ? (campaign.config?.video_negative_prompt ?? mediaPrefs.video_negative_prompt ?? '')
        : (campaign.config?.image_negative_prompt ?? mediaPrefs.image_negative_prompt ?? ''),
    );
    setSeed(
      newKind === 'video'
        ? (campaign.config?.video_seed ?? mediaPrefs.video_seed ?? null)
        : (campaign.config?.image_seed ?? mediaPrefs.image_seed ?? null),
    );
    setTweetIndex(0);
  };

  const handleRunGenerate = async () => {
    if (!prompt.trim() || regenerating) return;
    if (kind === 'video') {
      await onRegenerateMedia({
        asset_id: creatingNew ? undefined : activeAsset?.asset_id,
        kind: 'video',
        prompt: prompt.trim(),
        aspect_ratio: aspectRatio,
        style,
        attached_tweet_index: tweetIndex,
        resolution,
        duration_s: durationS,
        video_resolution: resolution,
        video_aspect_ratio: aspectRatio,
        video_duration_s: durationS,
        video_generate_audio: videoGenerateAudio,
        video_audio_prompt: videoAudioPrompt.trim() || null,
        video_fps: videoFps,
        video_camera_motion: videoCameraMotion.trim() || null,
        video_negative_prompt: negativePrompt.trim() || null,
        video_seed: seed,
      });
    } else {
      await onRegenerateMedia({
        asset_id: creatingNew ? undefined : activeAsset?.asset_id,
        kind: 'image',
        prompt: prompt.trim(),
        aspect_ratio: aspectRatio,
        style,
        attached_tweet_index: tweetIndex,
        image_resolution: imageResolution,
        image_aspect_ratio: aspectRatio,
        image_background: imageBackground,
        image_output_format: imageOutputFormat,
        image_output_quality: imageOutputQuality,
        image_style_preset: normalizeStyleToPresetKey(style) || null,
        image_negative_prompt: negativePrompt.trim() || null,
        image_seed: seed,
      });
    }
    setCreatingNew(false);
  };

  const overLimit = posts.some((p) => p.length > 280);
  const safety = campaign.safety;
  const safetyBlocked = safety?.recommended_action === 'block';
  const safetyPassed = Boolean(safety?.passed);
  const isHumanApproved = Boolean(campaign.human_approved);
  const isReadyToPublish = Boolean(isHumanApproved && safetyPassed);
  const canAutoApproveOnPublish = Boolean(
    campaign.status === 'awaiting_review' && safetyPassed,
  );
  const canPublish =
    posts.length > 0 &&
    !overLimit &&
    !safetyBlocked &&
    !publishing &&
    !reviewing &&
    campaign.status !== 'running' &&
    (isReadyToPublish || canAutoApproveOnPublish);
  const showApprovalBar =
    posts.length > 0 &&
    campaign.status !== 'running' &&
    campaign.status !== 'awaiting_topic';
  const showPublishGateHint =
    !canPublish &&
    !publishing &&
    !reviewing &&
    posts.length > 0 &&
    !safetyBlocked &&
    !overLimit &&
    campaign.status !== 'running';
  const videoEstimateUsd = estimateOmniVideoUsd(durationS, resolution);
  const videoModelLabel = modelPrefs.video_model.includes('omni-1.2-flash')
    ? 'Google Omni 1.2 Flash'
    : formatShortModelName(modelPrefs.video_model);
  const imageModelLabel = modelPrefs.image_model.includes('nano-banana-3')
    ? 'Google Nano Banana 3'
    : formatShortModelName(modelPrefs.image_model);

  const activeSpecChips = !creatingNew && activeAsset ? buildAssetSpecChips(activeAsset) : [];
  const quickParamSummary =
    kind === 'video'
      ? `${resolution} · ${durationS}s · ${aspectRatio} · ${videoFps}fps · ${videoGenerateAudio ? 'Audio ON' : 'Muted'}`
      : `${imageResolution} · ${aspectRatio} · ${imageOutputFormat.toUpperCase()} · ${imageBackground}`;

  const ratioSelectOptions = kind === 'video' ? supportedVideoRatios : supportedImageRatios;
  const durationSelectOptions = useMemo(() => {
    const base = new Set(supportedVideoDurations);
    base.add(durationS);
    return Array.from(base).sort((a, b) => a - b);
  }, [supportedVideoDurations, durationS]);

  const videoResButtons = useMemo(() => {
    const list = supportedVideoResolutions.filter((r) => r !== '480p');
    return list.length > 0 ? list : (['360p', '720p', '1080p', '4K'] as VideoResolution[]);
  }, [supportedVideoResolutions]);

  const supportsAudioToggle = Boolean(selectedVideoModel?.supports_audio_toggle);
  const showImageQualitySlider = imageOutputFormat === 'jpeg' || imageOutputFormat === 'webp';
  const xHandle =
    xStatus?.connected && xStatus.username ? `@${xStatus.username.replace(/^@/, '')}` : null;

  return (
    <div
      className="flex flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden"
      data-testid="storyboard-canvas"
    >
      {/* Left 55%: Large Visual Hero Canvas & Creative Controls */}
      <section className="flex shrink-0 flex-col border-b border-[var(--border-subtle)] p-4 sm:p-6 lg:w-[55%] lg:flex-none lg:overflow-y-auto lg:border-r lg:border-b-0">
        {/* Hero Media Stage */}
        <div className="relative flex min-h-[300px] items-center justify-center overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[#050507] sm:min-h-[360px]">
          {regenerating ? (
            <div className="flex flex-col items-center gap-3 text-center">
              <Loader2 className="h-7 w-7 animate-spin text-[#D4AF37]" />
              <p className="text-[13.5px] font-medium text-[#F6F4EF]">
                {kind === 'video'
                  ? `Rendering ${durationS}s ${resolution} clip with ${videoModelLabel}…`
                  : `Generating ${imageResolution} visual with ${imageModelLabel}…`}
              </p>
            </div>
          ) : !creatingNew && activeAsset ? (
            activeAsset.kind === 'video' ? (
              <video
                key={activeAsset.url}
                src={activeAsset.url}
                controls
                playsInline
                className="max-h-[420px] w-full object-contain"
              />
            ) : (
              <img
                src={activeAsset.url}
                alt={activeAsset.prompt || 'Visual preview'}
                className="max-h-[420px] w-full object-contain"
              />
            )
          ) : (
            <div className="flex flex-col items-center gap-2 px-6 text-center text-[#A39E93]">
              {kind === 'video' ? (
                <Film className="h-8 w-8 text-[#D4AF37]/70" />
              ) : (
                <ImageIcon className="h-8 w-8 text-[#D4AF37]/70" />
              )}
              <p className="text-[13.5px] font-medium text-[#F6F4EF]">
                {creatingNew
                  ? kind === 'video'
                    ? `New ${durationS}s ${videoModelLabel} video`
                    : `New ${imageModelLabel} image`
                  : 'No visuals yet'}
              </p>
              <p className="max-w-sm text-[12px] text-[#6E6A61]">
                Tune the prompt, aspect ratio, and media parameters below to generate media for your
                X thread.
              </p>
            </div>
          )}

          {/* Obsidian-Gold Model & Spec Chips Overlay + 1-Click Media Download */}
          {!creatingNew && activeAsset && (
            <>
              <div
                data-testid="storyboard-asset-specs"
                className="absolute top-3 left-3 flex max-w-[calc(100%-124px)] flex-wrap items-center gap-1.5"
              >
                <span className="rounded-full border border-[#D4AF37]/30 bg-[#08080A]/85 px-2.5 py-1 text-[11px] font-medium text-[#E8C96D] backdrop-blur-sm">
                  {activeAsset.kind === 'video' ? `${videoModelLabel} · MP4` : 'Nano Banana 3'}
                </span>
                {activeSpecChips.map((chip) => (
                  <span
                    key={chip}
                    className={`rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-medium backdrop-blur-sm tabular-nums ${
                      chip === 'Audio ON'
                        ? 'border-[#34D399]/35 bg-[#08080A]/85 text-[#34D399]'
                        : chip === 'Muted'
                          ? 'border-[#F59E0B]/35 bg-[#08080A]/85 text-[#F59E0B]'
                          : 'border-[var(--border-strong)] bg-[#08080A]/85 text-[#F6F4EF]'
                    }`}
                  >
                    {chip}
                  </span>
                ))}
              </div>

              <a
                href={activeAsset.url}
                download={
                  activeAsset.filename ||
                  `pred17ator-${activeAsset.asset_id}.${
                    activeAsset.kind === 'video' ? 'mp4' : activeAsset.output_format || 'png'
                  }`
                }
                data-testid="storyboard-download-asset-btn"
                title="Download media for manual X posting"
                className="absolute top-3 right-3 inline-flex items-center gap-1 rounded-full border border-[#D4AF37]/35 bg-[#08080A]/85 px-2.5 py-1 text-[11px] font-medium text-[#E8C96D] backdrop-blur-sm transition-colors hover:border-[#D4AF37]/70 hover:bg-[#15151B]/95"
              >
                <Download className="h-3 w-3" aria-hidden="true" />
                <span>Download</span>
              </a>
            </>
          )}
        </div>

        {/* Thumbnail Strip + Add Buttons */}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {media.map((item, idx) => {
            const selected = !creatingNew && activeAsset?.asset_id === item.asset_id;
            return (
              <button
                key={item.asset_id}
                type="button"
                data-testid={`storyboard-thumb-${idx}`}
                onClick={() => {
                  setCreatingNew(false);
                  onSelectAsset(item.asset_id);
                }}
                aria-label={`Select visual ${idx + 1}`}
                className={`relative h-14 w-20 overflow-hidden rounded-xl border transition-all ${
                  selected
                    ? 'border-[#D4AF37] ring-2 ring-[#D4AF37]/30'
                    : 'border-[var(--border-subtle)] opacity-75 hover:opacity-100'
                }`}
              >
                {item.kind === 'video' ? (
                  <div className="flex h-full w-full items-center justify-center bg-[#15151B] text-[#E8C96D]">
                    <Film className="h-4 w-4" />
                  </div>
                ) : (
                  <img src={item.url} alt="" className="h-full w-full object-cover" />
                )}
                <span className="absolute right-1 bottom-1 rounded bg-black/75 px-1 text-[10px] font-medium text-[#F6F4EF] tabular-nums">
                  #{(item.attached_tweet_index ?? 0) + 1}
                </span>
              </button>
            );
          })}

          <button
            type="button"
            data-testid="storyboard-add-image-btn"
            onClick={() => handleStartNew('image')}
            className={`inline-flex h-14 items-center gap-1.5 rounded-xl border border-dashed px-3 text-[12px] font-medium transition-colors ${
              creatingNew && kind === 'image'
                ? 'border-[#D4AF37] bg-[#D4AF37]/12 text-[#E8C96D]'
                : 'border-[var(--border-strong)] text-[var(--text-secondary)] hover:border-[#D4AF37]/45 hover:text-[var(--text-primary)]'
            }`}
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Add Image</span>
          </button>

          <button
            type="button"
            data-testid="storyboard-add-video-btn"
            onClick={() => handleStartNew('video')}
            className={`inline-flex h-14 items-center gap-1.5 rounded-xl border border-dashed px-3 text-[12px] font-medium transition-colors ${
              creatingNew && kind === 'video'
                ? 'border-[#D4AF37] bg-[#D4AF37]/12 text-[#E8C96D]'
                : 'border-[var(--border-strong)] text-[var(--text-secondary)] hover:border-[#D4AF37]/45 hover:text-[var(--text-primary)]'
            }`}
          >
            <Film className="h-3.5 w-3.5" />
            <span>Omni 1.2 Video</span>
            <span className="text-[10.5px] opacity-75 tabular-nums">
              ~${videoEstimateUsd.toFixed(2)}
            </span>
          </button>
        </div>

        {/* Prompt + Aspect Ratio + Resolution/Duration (Video) + Style + Inline Parameters Drawer */}
        <div className="mt-5 space-y-4 rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Aspect Ratio Pills */}
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11.5px] text-[var(--text-muted)]">Ratio</span>
              {QUICK_ASPECT_RATIOS.map((r) => (
                <button
                  key={r}
                  type="button"
                  data-testid={`aspect-ratio-${r}`}
                  onClick={() => setAspectRatio(r)}
                  className={`rounded-lg border px-2 py-1 text-[11.5px] font-medium tabular-nums transition-colors ${
                    aspectRatio === r
                      ? 'border-[#D4AF37]/45 bg-[#D4AF37]/12 text-[#E8C96D]'
                      : 'border-[var(--border-subtle)] bg-[var(--surface-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {r}
                </button>
              ))}
            </div>

            {/* Attach to Tweet Selector */}
            <label className="flex items-center gap-2 text-[12px] text-[var(--text-secondary)]">
              <span className="text-[11.5px] text-[var(--text-muted)]">Attach to</span>
              <select
                value={tweetIndex}
                data-testid="attach-tweet-select"
                onChange={(e) => {
                  const nextIdx = Number.parseInt(e.target.value, 10);
                  setTweetIndex(nextIdx);
                  if (!creatingNew && activeAsset) {
                    onAttachAssetToTweet(activeAsset.asset_id, nextIdx);
                  }
                }}
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2 py-1 text-[12px] font-medium text-[var(--text-primary)]"
              >
                {posts.map((_, idx) => (
                  <option key={idx} value={idx}>
                    Tweet #{idx + 1}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {/* Omni 1.2 Flash Video Quick Controls */}
          {kind === 'video' && (
            <div
              data-testid="omni-video-controls"
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] px-3 py-2"
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11.5px] text-[var(--text-muted)]">Resolution</span>
                {videoResButtons.map((res) => (
                  <button
                    key={res}
                    type="button"
                    data-testid={`video-resolution-${res}`}
                    onClick={() => setResolution(res)}
                    className={`rounded-md border px-2 py-0.5 text-[11.5px] font-medium tabular-nums transition-colors ${
                      resolution === res
                        ? 'border-[#D4AF37]/45 bg-[#D4AF37]/12 text-[#E8C96D]'
                        : 'border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    {res}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2.5">
                <label className="flex items-center gap-1.5 text-[11.5px] text-[var(--text-muted)]">
                  <span>Duration</span>
                  <select
                    value={durationS}
                    data-testid="video-duration-select"
                    onChange={(e) => setDurationS(Number.parseInt(e.target.value, 10) || 4)}
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2 py-0.5 text-[11.5px] font-medium text-[var(--text-primary)] tabular-nums"
                  >
                    {durationSelectOptions.map((d) => (
                      <option key={d} value={d}>
                        {d}s
                      </option>
                    ))}
                  </select>
                </label>

                <span
                  data-testid="omni-audio-badge"
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                    videoGenerateAudio
                      ? 'bg-[#34D399]/12 text-[#34D399]'
                      : 'bg-[#F59E0B]/12 text-[#F59E0B]'
                  }`}
                >
                  {videoGenerateAudio ? (
                    <>
                      <Volume2 className="h-3 w-3" />
                      <span>Native audio</span>
                    </>
                  ) : (
                    <>
                      <VolumeX className="h-3 w-3" />
                      <span>Muted</span>
                    </>
                  )}
                </span>
              </div>
            </div>
          )}

          {/* Style Presets */}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11.5px] text-[var(--text-muted)]">Style</span>
            {STYLE_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
                data-testid={`style-preset-${slugify(preset)}`}
                onClick={() => setStyle(preset)}
                className={`rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition-colors ${
                  style === preset
                    ? 'border-[#D4AF37] bg-[#D4AF37] text-[#09090B]'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {preset}
              </button>
            ))}
          </div>

          {/* Collapsible Per-Asset Granular Parameters Drawer */}
          <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[#0E0E13]">
            <button
              type="button"
              data-testid="storyboard-params-toggle"
              aria-expanded={paramsOpen}
              onClick={() => setParamsOpen((v) => !v)}
              className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition-colors hover:bg-[#15151B]"
            >
              <div className="flex min-w-0 items-center gap-2">
                <Sliders className="h-3.5 w-3.5 shrink-0 text-[#D4AF37]" />
                <span className="text-[12px] font-semibold text-[#E8C96D]">Parameters</span>
                <span className="truncate font-mono text-[11px] text-[#A39E93] tabular-nums">
                  {quickParamSummary}
                </span>
              </div>
              {paramsOpen ? (
                <ChevronUp className="h-3.5 w-3.5 shrink-0 text-[#D4AF37]" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[#A39E93]" />
              )}
            </button>

            {paramsOpen && (
              <div
                data-testid="storyboard-params-panel"
                className="space-y-3 border-t border-[var(--border-subtle)] p-3 text-[11.5px]"
              >
                {kind === 'image' ? (
                  <>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {/* Image Resolution */}
                      <div>
                        <span className="mb-1 block text-[11px] text-[#A39E93]">Resolution</span>
                        <div className="flex flex-wrap gap-1">
                          {supportedImageResolutions.map((res) => (
                            <button
                              key={res}
                              type="button"
                              data-testid={`storyboard-image-resolution-${res}`}
                              onClick={() => setImageResolution(res)}
                              className={`rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium ${
                                imageResolution === res
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {res}
                            </button>
                          ))}
                        </div>
                      </div>

                      {/* Extended Aspect Ratio */}
                      <label className="block">
                        <span className="mb-1 block text-[11px] text-[#A39E93]">
                          Aspect Ratio (All)
                        </span>
                        <select
                          value={aspectRatio}
                          data-testid="storyboard-ratio-select"
                          onChange={(e) => setAspectRatio(e.target.value)}
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2 py-1 font-mono text-[11.5px] text-[#F6F4EF]"
                        >
                          {ratioSelectOptions.map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>

                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {/* Output Format */}
                      <div>
                        <span className="mb-1 block text-[11px] text-[#A39E93]">Output Format</span>
                        <div className="grid grid-cols-3 gap-1">
                          {IMAGE_OUTPUT_FORMAT_OPTIONS.filter((f) =>
                            supportedImageFormats.includes(f.value),
                          ).map((fmt) => (
                            <button
                              key={fmt.value}
                              type="button"
                              data-testid={`storyboard-image-format-${fmt.value}`}
                              onClick={() => setImageOutputFormat(fmt.value)}
                              className={`rounded-md border py-1 text-[11px] font-medium ${
                                imageOutputFormat === fmt.value
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {fmt.label}
                            </button>
                          ))}
                        </div>
                      </div>

                      {/* Background */}
                      <div>
                        <span className="mb-1 block text-[11px] text-[#A39E93]">Background</span>
                        {supportedImageBackgrounds.length > 0 ? (
                          <div className="grid grid-cols-3 gap-1">
                            {IMAGE_BACKGROUND_OPTIONS.filter((b) =>
                              supportedImageBackgrounds.includes(b.value),
                            ).map((bg) => (
                              <button
                                key={bg.value}
                                type="button"
                                data-testid={`storyboard-image-background-${bg.value}`}
                                onClick={() => setImageBackground(bg.value)}
                                className={`rounded-md border py-1 text-[11px] font-medium ${
                                  imageBackground === bg.value
                                    ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                    : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                                }`}
                              >
                                {bg.label}
                              </button>
                            ))}
                          </div>
                        ) : (
                          <p className="text-[11px] text-[#6E6A61]">Opaque only</p>
                        )}
                      </div>
                    </div>

                    {showImageQualitySlider && (
                      <div>
                        <div className="flex items-center justify-between text-[11px] text-[#A39E93]">
                          <span>Output Quality</span>
                          <span className="font-mono text-[#E8C96D] tabular-nums">
                            {imageOutputQuality}%
                          </span>
                        </div>
                        <input
                          type="range"
                          min={50}
                          max={100}
                          step={1}
                          value={imageOutputQuality}
                          data-testid="storyboard-image-quality-slider"
                          onChange={(e) =>
                            setImageOutputQuality(Number.parseInt(e.target.value, 10) || 92)
                          }
                          className="mt-1 h-1.5 w-full cursor-pointer accent-[#D4AF37]"
                        />
                      </div>
                    )}
                  </>
                ) : (
                  <>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {/* Video Audio Toggle */}
                      <div>
                        <span className="mb-1 block text-[11px] text-[#A39E93]">
                          Sound &amp; Music
                        </span>
                        <button
                          type="button"
                          role="switch"
                          aria-checked={videoGenerateAudio}
                          data-testid="storyboard-video-audio-toggle"
                          onClick={() => setVideoGenerateAudio((v) => !v)}
                          className={`inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11.5px] font-medium transition-colors ${
                            videoGenerateAudio
                              ? 'border-[#34D399]/35 bg-[#34D399]/12 text-[#34D399]'
                              : 'border-[var(--border-strong)] bg-[#15151B] text-[#A39E93]'
                          }`}
                        >
                          {videoGenerateAudio ? (
                            <>
                              <Volume2 className="h-3.5 w-3.5" />
                              <span>With Sound &amp; Music</span>
                            </>
                          ) : (
                            <>
                              <VolumeX className="h-3.5 w-3.5" />
                              <span>Muted / Silent</span>
                            </>
                          )}
                        </button>
                        <p className="mt-1 text-[10.5px] text-[#6E6A61]">
                          {supportsAudioToggle
                            ? 'Native toggle supported'
                            : 'Silent cue appended when muted'}
                        </p>
                      </div>

                      {/* Video FPS */}
                      <div>
                        <span className="mb-1 block text-[11px] text-[#A39E93]">
                          Framerate (FPS)
                        </span>
                        <div className="grid grid-cols-3 gap-1">
                          {VIDEO_FPS_OPTIONS.map((opt) => (
                            <button
                              key={opt.value}
                              type="button"
                              data-testid={`storyboard-video-fps-${opt.value}`}
                              onClick={() => setVideoFps(opt.value)}
                              className={`rounded-md border py-1.5 font-mono text-[11px] font-medium ${
                                videoFps === opt.value
                                  ? 'border-[#D4AF37]/60 bg-[#D4AF37]/18 text-[#E8C96D]'
                                  : 'border-[var(--border-subtle)] bg-[#15151B] text-[#A39E93] hover:text-[#F6F4EF]'
                              }`}
                            >
                              {opt.shortLabel}
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {/* Audio Direction */}
                      <label className="block">
                        <span className="mb-1 block text-[11px] text-[#A39E93]">
                          Audio / Music Direction
                        </span>
                        <input
                          type="text"
                          value={videoAudioPrompt}
                          data-testid="storyboard-video-audio-prompt"
                          onChange={(e) => setVideoAudioPrompt(e.target.value)}
                          placeholder="Ambient synth pulse, no voiceover"
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] focus:border-[#D4AF37]/55 focus:outline-none"
                        />
                      </label>

                      {/* Camera Motion */}
                      <label className="block">
                        <span className="mb-1 block text-[11px] text-[#A39E93]">Camera Motion</span>
                        <select
                          value={videoCameraMotion}
                          data-testid="storyboard-video-camera-motion"
                          onChange={(e) => setVideoCameraMotion(e.target.value)}
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2 py-1.5 text-[11.5px] text-[#F6F4EF]"
                        >
                          {VIDEO_CAMERA_MOTION_OPTIONS.map((opt) => (
                            <option key={opt.value || 'auto'} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                  </>
                )}

                {/* Shared Negative Prompt & Seed */}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <label className="block sm:col-span-2">
                    <span className="mb-1 block text-[11px] text-[#A39E93]">Negative Prompt</span>
                    <input
                      type="text"
                      value={negativePrompt}
                      data-testid="storyboard-negative-prompt"
                      onChange={(e) => setNegativePrompt(e.target.value)}
                      placeholder="Avoid text artifacts, blur, watermarks…"
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] focus:border-[#D4AF37]/55 focus:outline-none"
                    />
                  </label>
                  <label className="block">
                    <span className="mb-1 block text-[11px] text-[#A39E93]">Seed</span>
                    <input
                      type="number"
                      min={0}
                      value={seed ?? ''}
                      data-testid="storyboard-seed-input"
                      onChange={(e) => {
                        const raw = e.target.value.trim();
                        if (!raw) {
                          setSeed(null);
                          return;
                        }
                        const parsed = Number.parseInt(raw, 10);
                        if (Number.isFinite(parsed) && parsed >= 0) {
                          setSeed(parsed);
                        }
                      }}
                      placeholder="Random"
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[#15151B] px-2.5 py-1.5 font-mono text-[11.5px] text-[#F6F4EF] placeholder:text-[#6E6A61] tabular-nums focus:border-[#D4AF37]/55 focus:outline-none"
                    />
                  </label>
                </div>
              </div>
            )}
          </div>

          {/* Visual Prompt Textarea */}
          <div>
            <label
              htmlFor="storyboard-prompt"
              className="mb-1.5 block text-[11.5px] font-medium text-[var(--text-muted)]"
            >
              Visual prompt
            </label>
            <textarea
              id="storyboard-prompt"
              data-testid="storyboard-prompt-input"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              rows={3}
              placeholder="Describe the scene, lighting, composition, or data graphic…"
              className="w-full resize-none rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-3 text-[13.5px] leading-relaxed text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#D4AF37]/55 focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <span
              data-testid="storyboard-model-estimate"
              className="text-[11.5px] text-[var(--text-muted)] tabular-nums"
            >
              {kind === 'video'
                ? `${videoModelLabel} · ~$${videoEstimateUsd.toFixed(2)} · ${durationS}s ${resolution} · ${videoFps}fps ${videoGenerateAudio ? 'w/ audio' : 'muted'}`
                : `${imageModelLabel} · ${imageResolution} ${imageOutputFormat.toUpperCase()} (~$0.03)`}
            </span>
            <button
              type="button"
              disabled={regenerating || !prompt.trim()}
              onClick={() => void handleRunGenerate()}
              data-testid="storyboard-regenerate-btn"
              className="inline-flex items-center gap-1.5 rounded-full bg-[#D4AF37] px-4 py-2 text-[13px] font-semibold text-[#09090B] transition-colors hover:bg-[#E5C458] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {regenerating ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Generating…</span>
                </>
              ) : creatingNew ? (
                <>
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>Generate {kind === 'video' ? 'Video' : 'Image'}</span>
                </>
              ) : (
                <>
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>Regenerate</span>
                </>
              )}
            </button>
          </div>
        </div>
      </section>

      {/* Right 45%: Synced Compact X Thread Stack + Quick Publish Footer */}
      <section className="flex shrink-0 flex-col bg-[var(--surface-canvas)] lg:min-h-0 lg:w-[45%] lg:flex-1 lg:overflow-hidden">
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-3">
          <h2 className="text-[13px] font-semibold text-[var(--text-primary)]">
            Synced X Thread ({posts.length})
          </h2>
          <span className="text-[11.5px] text-[var(--text-muted)]">Edits auto-save live</span>
        </div>

        <div className="space-y-2.5 p-4 sm:p-5 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
          {posts.map((postText, idx) => {
            const isLinked = !creatingNew && (activeAsset?.attached_tweet_index ?? 0) === idx;
            const attachedCount = media.filter((m) => (m.attached_tweet_index ?? 0) === idx).length;
            return (
              <div
                key={idx}
                data-testid={`storyboard-tweet-${idx}`}
                className={`rounded-2xl border p-3.5 transition-colors ${
                  isLinked
                    ? 'border-[#D4AF37]/45 bg-[var(--surface-card)]'
                    : 'border-[var(--border-subtle)] bg-[var(--surface-panel)]'
                }`}
              >
                <div className="mb-1.5 flex items-center justify-between text-[11.5px]">
                  <span className="font-medium text-[var(--text-secondary)]">
                    Tweet #{idx + 1}
                    {isLinked && (
                      <span className="ml-2 rounded-full border border-[#D4AF37]/30 bg-[#D4AF37]/12 px-2 py-0.5 text-[10.5px] text-[#E8C96D]">
                        Showing visual
                      </span>
                    )}
                  </span>
                  <div className="flex items-center gap-2">
                    {attachedCount > 0 && (
                      <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                        {attachedCount} attached
                      </span>
                    )}
                    <CharRing count={postText.length} />
                  </div>
                </div>
                <AutoTextarea
                  value={postText}
                  onChange={(val) => onUpdatePost(idx, val)}
                  testId={`storyboard-tweet-textarea-${idx}`}
                  ariaLabel={`Storyboard tweet ${idx + 1}`}
                  compact
                />
              </div>
            );
          })}
        </div>

        {/* Compact Human Approval Bar (right above Quick Publish Footer) */}
        {showApprovalBar && (
          <div
            data-testid="storyboard-approval-bar"
            className="border-t border-[var(--border-subtle)] bg-[var(--surface-card)] px-5 py-2.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                    safetyPassed
                      ? 'border-[#34D399]/30 bg-[#34D399]/10 text-[#34D399]'
                      : safetyBlocked
                        ? 'border-[#FB7185]/30 bg-[#FB7185]/12 text-[#FB7185]'
                        : 'border-[#F59E0B]/30 bg-[#F59E0B]/10 text-[#F59E0B]'
                  }`}
                >
                  {safetyPassed ? (
                    <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  ) : safetyBlocked ? (
                    <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                  ) : (
                    <Clock className="h-3 w-3" aria-hidden="true" />
                  )}
                  <span>
                    {safetyPassed
                      ? 'Safety: Passed'
                      : safetyBlocked
                        ? 'Safety: Blocked'
                        : 'Safety: Pending'}
                  </span>
                </span>

                {isHumanApproved ? (
                  <span
                    data-testid="storyboard-approved-badge"
                    className="inline-flex items-center gap-1 rounded-full border border-[#34D399]/30 bg-[#34D399]/10 px-2 py-0.5 text-[11px] font-semibold text-[#34D399]"
                  >
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                    <span>Human Approved ✓</span>
                  </span>
                ) : safetyBlocked ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-[#FB7185]/30 bg-[#FB7185]/12 px-2 py-0.5 text-[11px] font-semibold text-[#FB7185]">
                    Blocked
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full border border-[#D4AF37]/30 bg-[#D4AF37]/10 px-2 py-0.5 text-[11px] font-semibold text-[#E8C96D]">
                    Needs Approval
                  </span>
                )}
              </div>

              {!isHumanApproved && !safetyBlocked && (
                <button
                  type="button"
                  data-testid="storyboard-approve-btn"
                  disabled={reviewing || publishing || overLimit}
                  onClick={() => void onSubmitReview('approve')}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#34D399]/45 bg-[#34D399]/14 px-3 py-1 text-[12px] font-semibold text-[#34D399] transition-colors hover:border-[#34D399]/75 hover:bg-[#34D399]/22 disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {reviewing ? (
                    <>
                      <Loader2 className="h-3 w-3 animate-spin" />
                      <span>Verifying safety &amp; approving…</span>
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                      <span>
                        {safetyPassed ? 'Approve Draft' : 'Run Safety & Approve Draft'}
                      </span>
                    </>
                  )}
                </button>
              )}
            </div>

            {showPublishGateHint && (
              <p className="mt-1.5 text-[11px] text-[#E8C96D]">
                Approve draft above (runs safety check) or resume pipeline to unlock publishing to
                X.
              </p>
            )}
          </div>
        )}

        {/* Quick Publish Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] px-5 py-3">
          <div className="flex flex-wrap items-center gap-2.5">
            {xHandle && (
              <span
                data-testid="storyboard-x-handle"
                className="inline-flex items-center gap-1.5 rounded-full border border-[#34D399]/30 bg-[#34D399]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#34D399]"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-[#34D399]" aria-hidden="true" />
                <span>{xHandle}</span>
              </span>
            )}
            <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px] text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={dryRun}
                onChange={(e) => onToggleDryRun(e.target.checked)}
                className="h-3.5 w-3.5 accent-[#D4AF37]"
              />
              <span>Dry-Run Check</span>
            </label>
          </div>

          <div className="flex items-center gap-2">
            {dryRun && canPublish && (
              <button
                type="button"
                disabled={publishing}
                onClick={onOpenLivePublish}
                data-testid="storyboard-publish-live-btn"
                className="inline-flex items-center gap-1.5 rounded-full border border-[#D4AF37]/55 bg-[#D4AF37]/12 px-3.5 py-2 text-[12.5px] font-semibold text-[#E8C96D] transition-colors hover:border-[#D4AF37]/85 hover:bg-[#D4AF37]/22 disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Send className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Publish Live</span>
              </button>
            )}

            <button
              type="button"
              disabled={!canPublish}
              onClick={onPublishClick}
              data-testid="storyboard-publish-btn"
              className="inline-flex items-center gap-1.5 rounded-full bg-[#D4AF37] px-4 py-2 text-[13px] font-semibold text-[#09090B] transition-colors hover:bg-[#E5C458] disabled:cursor-not-allowed disabled:opacity-45"
            >
              {publishing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="h-3.5 w-3.5" />
              )}
              <span>
                {dryRun
                  ? 'Verify X Dry-Run'
                  : posts.length > 1
                    ? 'Post Thread to X'
                    : 'Post to X'}
              </span>
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
