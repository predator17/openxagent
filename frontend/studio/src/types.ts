export type CampaignStatus =
  | 'running'
  | 'awaiting_topic'
  | 'awaiting_review'
  | 'approved'
  | 'published'
  | 'failed'
  | 'capped';

export type WorkspaceMode = 'composer' | 'storyboard';
export type DrawerKind = null | 'pipeline' | 'budget';
export type PostMode = 'thread' | 'single';

export interface HealthResponse {
  status: string;
  python?: string;
  models?: {
    reasoning?: string;
    image?: string;
    video?: string;
  };
  openrouter_configured?: boolean;
  x_configured?: boolean;
}

export interface CampaignSummary {
  thread_id: string;
  demand: string;
  title?: string | null;
  status: CampaignStatus;
  active_node?: string | null;
  mode?: PostMode;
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

export interface CreateCampaignRequest {
  demand: string;
  mode: PostMode;
  pause_for_topic: boolean;
  generate_images: boolean;
  generate_video: boolean;
  image_count: number;
  budget_cap_usd: number;
}

export interface CreateCampaignResponse {
  thread_id: string;
  status: CampaignStatus;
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
  aspect_ratio?: string;
  style?: string;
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
  human_approved?: boolean;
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
  type: 'node_start' | 'node_end' | 'state_update' | 'cost_tick' | 'interrupt' | 'done' | 'error' | string;
  node?: string;
  status?: CampaignStatus;
  message?: string;
  cost_usd?: number;
  global_spend_usd?: number;
  data?: Partial<CampaignDetail>;
  error?: string;
  timestamp?: string;
}

export interface ToastNotice {
  id: string;
  kind: 'info' | 'success' | 'warning' | 'error';
  message: string;
}
