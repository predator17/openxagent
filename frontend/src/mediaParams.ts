import type {
  CatalogModelItem,
  ImageBackground,
  ImageOutputFormat,
  ImageResolution,
  StudioMediaPreferences,
  VideoFps,
  VideoResolution,
} from './types';

export const MEDIA_PREFS_STORAGE_KEY = 'openxagent-media-prefs';
const LEGACY_MEDIA_PREFS_STORAGE_KEY = 'pred17ator-media-prefs';

export const IMAGE_RESOLUTIONS: readonly ImageResolution[] = ['1K', '2K', '4K', '8K'];

export const COMMON_IMAGE_ASPECT_RATIOS = ['16:9', '1:1', '9:16', '4:5', '3:4', '4:3'] as const;

export const ALL_IMAGE_ASPECT_RATIOS = [
  '16:9',
  '1:1',
  '9:16',
  '4:5',
  '3:4',
  '4:3',
  '3:2',
  '2:3',
  '21:9',
  '5:4',
  '1:4',
  '4:1',
  '1:8',
  '8:1',
] as const;

export const IMAGE_BACKGROUND_OPTIONS: ReadonlyArray<{
  value: ImageBackground;
  label: string;
}> = [
  { value: 'auto', label: 'Auto' },
  { value: 'opaque', label: 'Opaque' },
  { value: 'transparent', label: 'Transparent' },
];

export const IMAGE_OUTPUT_FORMAT_OPTIONS: ReadonlyArray<{
  value: ImageOutputFormat;
  label: string;
}> = [
  { value: 'png', label: 'PNG' },
  { value: 'jpeg', label: 'JPEG' },
  { value: 'webp', label: 'WebP' },
];

export const IMAGE_STYLE_PRESET_OPTIONS: ReadonlyArray<{
  value: string;
  label: string;
}> = [
  { value: '', label: 'Auto' },
  { value: 'editorial', label: 'Editorial' },
  { value: 'photoreal', label: 'Photoreal' },
  { value: 'cinematic', label: 'Cinematic' },
  { value: 'minimalist', label: 'Minimalist' },
  { value: '3d_render', label: '3D Render' },
  { value: 'cyber_noir', label: 'Cyber Noir' },
];

export const VIDEO_RESOLUTIONS_ALL: readonly VideoResolution[] = [
  '360p',
  '480p',
  '720p',
  '1080p',
  '4K',
];

export const ALL_VIDEO_ASPECT_RATIOS = ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'] as const;

export const VIDEO_FPS_OPTIONS: ReadonlyArray<{
  value: VideoFps;
  label: string;
  shortLabel: string;
}> = [
  { value: 24, label: '24 fps (Native)', shortLabel: '24fps' },
  { value: 30, label: '30 fps', shortLabel: '30fps' },
  { value: 60, label: '60 fps', shortLabel: '60fps' },
];

export const VIDEO_CAMERA_MOTION_OPTIONS: ReadonlyArray<{
  value: string;
  label: string;
}> = [
  { value: '', label: 'Auto' },
  { value: 'static', label: 'Static' },
  { value: 'slow_pan', label: 'Slow Pan' },
  { value: 'dolly_in', label: 'Dolly In' },
  { value: 'tracking', label: 'Tracking' },
  { value: 'orbit', label: 'Orbit' },
  { value: 'handheld', label: 'Handheld' },
];

export const DEFAULT_MEDIA_PREFS: StudioMediaPreferences = {
  image_count: 3,
  image_resolution: '1K',
  image_aspect_ratio: '16:9',
  image_background: 'opaque',
  image_output_format: 'png',
  image_output_quality: 92,
  image_style_preset: '',
  image_negative_prompt: '',
  image_seed: null,
  video_resolution: '720p',
  video_aspect_ratio: '16:9',
  video_duration_s: 4,
  video_generate_audio: true,
  video_audio_prompt: '',
  video_fps: 24,
  video_camera_motion: '',
  video_negative_prompt: '',
  video_seed: null,
};

const VALID_IMAGE_RESOLUTIONS = new Set<string>(['512', '1K', '2K', '4K', '8K']);
const VALID_IMAGE_BACKGROUNDS = new Set<string>(['auto', 'opaque', 'transparent']);
const VALID_IMAGE_FORMATS = new Set<string>(['png', 'jpeg', 'webp']);
const VALID_VIDEO_RESOLUTIONS = new Set<string>(VIDEO_RESOLUTIONS_ALL);
const VALID_VIDEO_FPS = new Set<number>([24, 30, 60]);

export function readInitialMediaPrefs(): StudioMediaPreferences {
  try {
    const raw =
      window.localStorage.getItem(MEDIA_PREFS_STORAGE_KEY) ??
      window.localStorage.getItem(LEGACY_MEDIA_PREFS_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_MEDIA_PREFS };
    const parsed = JSON.parse(raw) as Partial<StudioMediaPreferences>;
    return {
      image_count:
        typeof parsed.image_count === 'number' && Number.isFinite(parsed.image_count)
          ? Math.max(0, Math.min(4, Math.round(parsed.image_count)))
          : DEFAULT_MEDIA_PREFS.image_count,
      image_resolution:
        typeof parsed.image_resolution === 'string' &&
        VALID_IMAGE_RESOLUTIONS.has(parsed.image_resolution)
          ? (parsed.image_resolution as ImageResolution)
          : DEFAULT_MEDIA_PREFS.image_resolution,
      image_aspect_ratio:
        typeof parsed.image_aspect_ratio === 'string' && parsed.image_aspect_ratio.trim()
          ? parsed.image_aspect_ratio.trim()
          : DEFAULT_MEDIA_PREFS.image_aspect_ratio,
      image_background:
        typeof parsed.image_background === 'string' &&
        VALID_IMAGE_BACKGROUNDS.has(parsed.image_background)
          ? (parsed.image_background as ImageBackground)
          : DEFAULT_MEDIA_PREFS.image_background,
      image_output_format:
        typeof parsed.image_output_format === 'string' &&
        VALID_IMAGE_FORMATS.has(parsed.image_output_format)
          ? (parsed.image_output_format as ImageOutputFormat)
          : DEFAULT_MEDIA_PREFS.image_output_format,
      image_output_quality:
        typeof parsed.image_output_quality === 'number' &&
        Number.isFinite(parsed.image_output_quality)
          ? Math.max(50, Math.min(100, Math.round(parsed.image_output_quality)))
          : DEFAULT_MEDIA_PREFS.image_output_quality,
      image_style_preset:
        typeof parsed.image_style_preset === 'string' ? parsed.image_style_preset : '',
      image_negative_prompt:
        typeof parsed.image_negative_prompt === 'string' ? parsed.image_negative_prompt : '',
      image_seed:
        typeof parsed.image_seed === 'number' && Number.isFinite(parsed.image_seed)
          ? Math.max(0, Math.round(parsed.image_seed))
          : null,
      video_resolution:
        typeof parsed.video_resolution === 'string' &&
        VALID_VIDEO_RESOLUTIONS.has(parsed.video_resolution)
          ? (parsed.video_resolution as VideoResolution)
          : DEFAULT_MEDIA_PREFS.video_resolution,
      video_aspect_ratio:
        typeof parsed.video_aspect_ratio === 'string' && parsed.video_aspect_ratio.trim()
          ? parsed.video_aspect_ratio.trim()
          : DEFAULT_MEDIA_PREFS.video_aspect_ratio,
      video_duration_s:
        typeof parsed.video_duration_s === 'number' && Number.isFinite(parsed.video_duration_s)
          ? Math.max(3, Math.min(30, Math.round(parsed.video_duration_s)))
          : DEFAULT_MEDIA_PREFS.video_duration_s,
      video_generate_audio:
        typeof parsed.video_generate_audio === 'boolean'
          ? parsed.video_generate_audio
          : DEFAULT_MEDIA_PREFS.video_generate_audio,
      video_audio_prompt:
        typeof parsed.video_audio_prompt === 'string' ? parsed.video_audio_prompt : '',
      video_fps:
        typeof parsed.video_fps === 'number' && VALID_VIDEO_FPS.has(parsed.video_fps)
          ? (parsed.video_fps as VideoFps)
          : DEFAULT_MEDIA_PREFS.video_fps,
      video_camera_motion:
        typeof parsed.video_camera_motion === 'string' ? parsed.video_camera_motion : '',
      video_negative_prompt:
        typeof parsed.video_negative_prompt === 'string' ? parsed.video_negative_prompt : '',
      video_seed:
        typeof parsed.video_seed === 'number' && Number.isFinite(parsed.video_seed)
          ? Math.max(0, Math.round(parsed.video_seed))
          : null,
    };
  } catch {
    return { ...DEFAULT_MEDIA_PREFS };
  }
}

export function getSupportedImageResolutions(
  model?: CatalogModelItem | null,
): ImageResolution[] {
  const fromCatalog = (model?.supported_resolutions ?? []).filter((r): r is ImageResolution =>
    IMAGE_RESOLUTIONS.includes(r as ImageResolution),
  );
  if (fromCatalog.length > 0) return fromCatalog;
  return [...IMAGE_RESOLUTIONS];
}

export function getSupportedImageAspectRatios(model?: CatalogModelItem | null): string[] {
  const fromCatalog = (model?.supported_aspect_ratios ?? []).filter((r) => Boolean(r.trim()));
  if (fromCatalog.length > 0) return fromCatalog;
  return [...ALL_IMAGE_ASPECT_RATIOS];
}

export function getSupportedImageBackgrounds(
  model?: CatalogModelItem | null,
  modelId?: string,
): ImageBackground[] {
  const fromCatalog = (model?.supported_backgrounds ?? []).filter((bg): bg is ImageBackground =>
    VALID_IMAGE_BACKGROUNDS.has(bg),
  );
  if (fromCatalog.length > 0) return fromCatalog;
  const id = (model?.id ?? modelId ?? '').toLowerCase();
  if (
    !model ||
    model.supported_backgrounds === undefined ||
    id.includes('nano-banana-3') ||
    id.includes('gpt-image-2')
  ) {
    return ['auto', 'opaque', 'transparent'];
  }
  return [];
}

export function getSupportedImageOutputFormats(
  model?: CatalogModelItem | null,
): ImageOutputFormat[] {
  const fromCatalog = (model?.supported_output_formats ?? []).filter(
    (fmt): fmt is ImageOutputFormat => VALID_IMAGE_FORMATS.has(fmt),
  );
  if (fromCatalog.length > 0) return fromCatalog;
  return ['png', 'jpeg', 'webp'];
}

export function getSupportedVideoResolutions(
  model?: CatalogModelItem | null,
): VideoResolution[] {
  const fromCatalog = (model?.supported_resolutions ?? []).filter((r): r is VideoResolution =>
    VALID_VIDEO_RESOLUTIONS.has(r),
  );
  if (fromCatalog.length > 0) return fromCatalog;
  return ['360p', '720p', '1080p', '4K'];
}

export function getSupportedVideoAspectRatios(model?: CatalogModelItem | null): string[] {
  const fromCatalog = (model?.supported_aspect_ratios ?? []).filter((r) => Boolean(r.trim()));
  if (fromCatalog.length > 0) return fromCatalog;
  return ['16:9', '9:16'];
}

export function getSupportedVideoDurations(model?: CatalogModelItem | null): number[] {
  const fromCatalog = (model?.supported_durations ?? [])
    .filter((d) => Number.isFinite(d) && d >= 3 && d <= 30)
    .map((d) => Math.round(d));
  if (fromCatalog.length > 0) {
    return Array.from(new Set(fromCatalog)).sort((a, b) => a - b);
  }
  return [3, 4, 6, 8, 10, 15];
}

export function buildMediaSummaryLine(
  prefs: StudioMediaPreferences,
  generateImages: boolean,
  generateVideo: boolean,
): string {
  const parts: string[] = [];
  if (generateImages && prefs.image_count > 0) {
    const imgCountLabel = prefs.image_count === 1 ? '1 img' : `${prefs.image_count} imgs`;
    const styleSuffix = prefs.image_style_preset ? ` · ${prefs.image_style_preset}` : '';
    parts.push(
      `${imgCountLabel} · ${prefs.image_resolution} · ${prefs.image_aspect_ratio} · ${prefs.image_output_format.toUpperCase()}${styleSuffix}`,
    );
  }
  if (generateVideo) {
    parts.push(
      `Video · ${prefs.video_resolution} · ${prefs.video_duration_s}s · ${prefs.video_fps}fps · ${prefs.video_generate_audio ? 'Audio ON' : 'Muted'}`,
    );
  }
  if (parts.length === 0) {
    return 'Text-only X post · No generated media';
  }
  return parts.join('  |  ');
}
