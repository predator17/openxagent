export type CampaignStatus =
  | 'running'
  | 'awaiting_topic'
  | 'awaiting_review'
  | 'approved'
  | 'published'
  | 'interrupted'
  | 'failed'
  | 'capped';

export type WorkspaceMode = 'composer' | 'storyboard';
export type DrawerKind = null | 'pipeline' | 'budget';
export type PostMode = 'thread' | 'single';
export type ReviewDecision = 'approve' | 'revise' | 'reject';
export type ProviderName = 'openrouter' | 'gemini';
export type ThinkingLevel = 'minimal' | 'low' | 'medium' | 'high' | 'xhigh' | 'max';
export type ImageResolution = '512' | '1K' | '2K' | '4K' | '8K';
export type ImageBackground = 'auto' | 'opaque' | 'transparent';
export type ImageOutputFormat = 'png' | 'jpeg' | 'webp';
export type VideoResolution = '360p' | '480p' | '720p' | '1080p' | '4K';
export type VideoFps = 24 | 30 | 60;
export type XSearchBackend = 'grok' | 'x_api' | 'none';

export type ActivityKind =
  | 'thinking_delta'
  | 'token_delta'
  | 'llm_start'
  | 'llm_done'
  | 'retry_notice'
  | 'tool_call'
  | 'tool_progress'
  | 'tool_result'
  | 'activity';

export interface ActivityLogItem {
  kind: ActivityKind | string;
  node?: string | null;
  title: string;
  detail?: string;
  meta?: Record<string, unknown>;
  timestamp?: string;
}

export interface StudioModelPreferences {
  provider: ProviderName;
  reasoning_model: string;
  image_model: string;
  video_model: string;
  thinking_level: ThinkingLevel;
}

export interface StudioMediaPreferences {
  image_count: number;
  image_resolution: ImageResolution;
  image_aspect_ratio: string;
  image_background: ImageBackground;
  image_output_format: ImageOutputFormat;
  image_output_quality: number;
  image_style_preset: string;
  image_negative_prompt: string;
  image_seed: number | null;
  video_resolution: VideoResolution;
  video_aspect_ratio: string;
  video_duration_s: number;
  video_generate_audio: boolean;
  video_audio_prompt: string;
  video_fps: VideoFps;
  video_camera_motion: string;
  video_negative_prompt: string;
  video_seed: number | null;
}

export interface ProviderStatusInfo {
  configured: boolean;
}

export interface HealthResponse {
  status: string;
  python?: string;
  default_provider?: ProviderName;
  default_thinking_level?: ThinkingLevel;
  models?: {
    reasoning?: string;
    image?: string;
    video?: string;
  };
  providers?: {
    openrouter?: ProviderStatusInfo;
    gemini?: ProviderStatusInfo;
  };
  openrouter_configured?: boolean;
  gemini_configured?: boolean;
  x_configured?: boolean;
  x_search_backend?: XSearchBackend;
  grok_x_search_model?: string;
}

export interface CatalogModelItem {
  id: string;
  name: string;
  provider: ProviderName;
  modality: 'reasoning' | 'image' | 'video';
  description?: string;
  created?: number | null;
  context_length?: number | null;
  max_output_tokens?: number | null;
  input_cost_per_1m?: number | null;
  output_cost_per_1m?: number | null;
  pricing_summary?: string;
  supports_reasoning?: boolean;
  supported_efforts?: string[];
  max_effort?: string | null;
  supported_resolutions?: string[];
  supported_aspect_ratios?: string[];
  supported_durations?: number[];
  supported_backgrounds?: string[];
  supported_output_formats?: string[];
  supported_fps?: number[];
  has_native_audio?: boolean;
  supports_audio_toggle?: boolean;
  supports_seed?: boolean;
  supports_negative_prompt?: boolean;
  recommended?: boolean;
}

export interface ProviderModelsResponse {
  provider: ProviderName;
  fetched_at: string;
  from_cache: boolean;
  live: boolean;
  defaults: {
    reasoning: string;
    image: string;
    video: string;
    thinking_level: ThinkingLevel;
  };
  thinking_levels: ThinkingLevel[];
  reasoning: CatalogModelItem[];
  image: CatalogModelItem[];
  video: CatalogModelItem[];
}

export interface MediaParameterFields {
  image_count?: number;
  image_resolution?: string;
  image_aspect_ratio?: string;
  image_background?: ImageBackground;
  image_output_format?: ImageOutputFormat;
  image_output_quality?: number;
  image_style_preset?: string | null;
  image_negative_prompt?: string | null;
  image_seed?: number | null;
  video_resolution?: VideoResolution;
  video_aspect_ratio?: string;
  video_duration_s?: number;
  video_generate_audio?: boolean;
  video_audio_prompt?: string | null;
  video_fps?: VideoFps;
  video_camera_motion?: string | null;
  video_negative_prompt?: string | null;
  video_seed?: number | null;
}

export interface CampaignConfig extends MediaParameterFields {
  mode: PostMode;
  pause_for_topic: boolean;
  generate_images: boolean;
  generate_video: boolean;
  image_count: number;
  budget_cap_usd: number;
  provider?: ProviderName;
  reasoning_model?: string;
  image_model?: string;
  video_model?: string;
  thinking_level?: ThinkingLevel;
}

export interface CampaignSummary {
  thread_id: string;
  demand: string;
  title?: string | null;
  status: CampaignStatus;
  active_node?: string | null;
  last_completed_node?: string | null;
  resumable?: boolean;
  x_search_degraded?: boolean;
  mode?: PostMode;
  provider?: ProviderName;
  thinking_level?: ThinkingLevel;
  tweet_count?: number;
  media_count?: number;
  critic_score?: number | null;
  cost_usd?: number;
  cap_usd?: number;
  created_at?: string;
  updated_at?: string;
}

export interface CampaignListResponse {
  campaigns: CampaignSummary[];
  global_spend_usd: number;
  global_cap_usd: number;
}

export interface CreateCampaignRequest extends MediaParameterFields {
  demand: string;
  mode: PostMode;
  pause_for_topic: boolean;
  generate_images: boolean;
  generate_video: boolean;
  image_count: number;
  budget_cap_usd: number;
  provider?: ProviderName;
  reasoning_model?: string;
  image_model?: string;
  video_model?: string;
  thinking_level?: ThinkingLevel;
}

export interface CreateCampaignResponse {
  thread_id: string;
  status: CampaignStatus;
}

export interface ResumeCampaignRequest extends MediaParameterFields {
  budget_cap_usd?: number | null;
  global_cap_usd?: number | null;
  provider?: ProviderName | null;
  reasoning_model?: string | null;
  image_model?: string | null;
  video_model?: string | null;
  thinking_level?: ThinkingLevel | null;
}

export interface MediaRegenerateRequest extends MediaParameterFields {
  asset_id?: string;
  kind: 'image' | 'video';
  prompt: string;
  aspect_ratio?: string;
  style?: string;
  attached_tweet_index?: number | null;
  provider?: ProviderName;
  model?: string;
  image_model?: string;
  video_model?: string;
  thinking_level?: ThinkingLevel;
  resolution?: VideoResolution;
  duration_s?: number;
}

export interface ScoutSignal {
  keyword: string;
  platform?: string;
  virality_score?: number;
  sentiment_score?: number;
  sample_posts?: string[];
  captured_at?: string;
}

export interface Citation {
  url?: string;
  title?: string;
  snippet?: string;
  source_type?: string;
}

export interface TopicAlternative {
  index?: number;
  title: string;
  angle: string;
  rationale?: string;
  virality_score?: number;
  mood_alignment?: number;
  projected_engagement?: number;
  citations?: Citation[];
}

export interface XThreadData {
  posts: string[];
  hashtags?: string[];
  estimated_impressions?: number | null;
  attachments?: Record<string, string[]>;
}

export interface RubricDimension {
  dimension: string;
  weight?: number;
  score: number;
  rationale?: string;
}

export interface CriticSummary {
  iteration?: number;
  overall_score: number;
  weighted_average?: number;
  delta_vs_previous?: number | null;
  quality_band?: 'red' | 'amber' | 'green' | string;
  rubric?: RubricDimension[];
  rubric_failures?: string[];
  revise_suggestions?: string[];
  factual_accuracy_pct?: number;
}

export interface SafetyFlagItem {
  category: string;
  severity: 'low' | 'medium' | 'high' | string;
  description: string;
  source_text_snippet?: string;
  rule_id?: string | null;
  confidence?: number;
}

export interface SafetySummary {
  passed: boolean;
  risk_score?: number;
  recommended_action?: 'approve' | 'revise' | 'block' | string;
  flags?: SafetyFlagItem[];
}

export interface MediaAsset {
  asset_id: string;
  kind: 'image' | 'video';
  url: string;
  filename?: string;
  mime_type?: string;
  width_px?: number | null;
  height_px?: number | null;
  duration_s?: number | null;
  prompt?: string;
  resolution?: string | null;
  aspect_ratio?: string | null;
  fps?: number | null;
  has_audio?: boolean | null;
  output_format?: string | null;
  seed?: number | null;
  style?: string | null;
  provider?: string;
  cost_usd?: number;
  attached_tweet_index?: number | null;
}

export interface MediaRegenerateResponse {
  asset: MediaAsset;
  media: MediaAsset[];
  cost?: CampaignCost | null;
}

export interface PublishReceipt {
  platform?: string;
  status: 'published' | 'dry_run_ok' | 'draft_saved' | 'scheduled' | 'failed' | string;
  url?: string | null;
  external_id?: string | null;
  idempotency_key?: string | null;
  dry_run?: boolean;
  tweet_ids?: string[];
  tweet_urls?: string[];
  published_at?: string | null;
  error?: string | null;
}

export interface PipelineEvent {
  type?: string;
  node?: string;
  status?: string;
  message?: string;
  model?: string;
  latency_ms?: number;
  cost_usd?: number;
  timestamp?: string;
  data?: Record<string, unknown>;
}

export interface CampaignCost {
  total_usd: number;
  cap_usd: number;
  call_count?: number;
  by_modality?: Record<string, number>;
}

export interface InterruptInfo {
  kind?: 'topic' | 'topic_selection' | 'review' | 'human_review' | string;
  idempotency_key?: string | null;
  payload?: Record<string, unknown>;
}

export interface DraftHistoryEntry {
  version?: number;
  posts?: string[];
  draft_markdown?: string;
  source?: string;
  note?: string;
  label?: string;
  created_at?: string;
}

export interface CampaignDetail {
  thread_id: string;
  demand: string;
  mode?: PostMode;
  status: CampaignStatus;
  active_node?: string | null;
  last_completed_node?: string | null;
  resumable?: boolean;
  x_search_degraded?: boolean;
  human_approved?: boolean;
  provider?: ProviderName;
  reasoning_model?: string;
  image_model?: string;
  video_model?: string;
  thinking_level?: ThinkingLevel;
  config?: CampaignConfig;
  created_at?: string;
  updated_at?: string;
  scout_signals?: ScoutSignal[];
  topic_alternatives?: TopicAlternative[];
  selected_topic?: TopicAlternative | null;
  x_thread?: XThreadData | null;
  draft_markdown?: string | null;
  draft_history?: Array<DraftHistoryEntry | string>;
  critic?: CriticSummary | null;
  safety?: SafetySummary | null;
  media?: MediaAsset[];
  publish_receipt?: PublishReceipt | null;
  pipeline_events?: PipelineEvent[];
  activity_log?: ActivityLogItem[];
  live_thinking?: string;
  cost?: CampaignCost | null;
  interrupt?: InterruptInfo | null;
  error?: string | null;
}

export interface BudgetCallRecord {
  id?: string | number;
  thread_id?: string;
  agent?: string;
  model?: string;
  modality?: string;
  prompt_tokens?: number;
  completion_tokens?: number;
  latency_ms?: number;
  cost_usd: number;
  status?: string;
  timestamp?: string;
  created_at?: string;
}

export interface BudgetResponse {
  global_spend_usd: number;
  global_cap_usd: number;
  by_modality?: Record<string, number>;
  by_model?: Record<string, number>;
  calls?: BudgetCallRecord[];
}

export interface StreamEventMessage {
  type:
    | 'snapshot'
    | 'node_start'
    | 'node_end'
    | 'state_update'
    | 'cost_tick'
    | 'interrupt'
    | 'done'
    | 'error'
    | 'thinking_delta'
    | 'token_delta'
    | 'tool_call'
    | 'tool_progress'
    | 'tool_result'
    | 'llm_start'
    | 'llm_done'
    | 'retry_notice'
    | 'activity'
    | string;
  kind?: ActivityKind | string;
  node?: string | null;
  status?: CampaignStatus;
  title?: string;
  detail?: string;
  delta?: string;
  message?: string;
  meta?: Record<string, unknown>;
  cost_usd?: number;
  global_spend_usd?: number;
  data?: Record<string, unknown>;
  error?: string;
  timestamp?: string;
}

export type XOAuthHost = 'x.com' | 'twitter.com';

export interface XOAuthStartOptions {
  redirect_uri?: string;
  include_media_scope?: boolean;
  auth_host?: XOAuthHost;
}

export interface XConnectionStatus {
  connected: boolean;
  auth_mode: 'oauth2' | 'oauth1' | 'none';
  username: string | null;
  name: string | null;
  user_id: string | null;
  oauth2_client_configured: boolean;
  oauth1_configured: boolean;
  stored_in_db?: boolean;
  callback_url: string;
  missing_env_vars: string[];
  proxy_active?: boolean;
  callback_presets?: string[];
}

export interface XSaveCredentialsRequest {
  mode: 'oauth1' | 'oauth2_token';
  api_key?: string;
  api_secret?: string;
  access_token?: string;
  access_token_secret?: string;
  oauth2_access_token?: string;
  oauth2_refresh_token?: string;
  verify?: boolean;
}

export interface XVerifyResponse {
  ok: boolean;
  auth_mode: 'oauth2' | 'oauth1' | 'none';
  username: string | null;
  name: string | null;
  user_id: string | null;
  error: string | null;
}

export interface XOAuthStartResponse {
  authorize_url: string;
  state: string;
  redirect_uri?: string;
  scopes?: string;
}

export interface XDisconnectResponse {
  disconnected: boolean;
}

export interface ToastNotice {
  id: string;
  kind: 'info' | 'success' | 'warning' | 'error';
  message: string;
}
