/**
 * API service for communicating with the FastAPI backend
 */
import axios from 'axios';

const API_BASE_URL = '/api';

const api = axios.create({
  baseURL: API_BASE_URL,
});

// Types
export interface Video {
  id: number;
  filename: string;
  path: string;
  duration: number | null;
  fps: number | null;
  width: number | null;
  height: number | null;
  file_size: number | null;
}

export interface VideoJob {
  id: number;
  video_id: number;
  status: 'pending' | 'processing' | 'completed' | 'failed';
  progress: number;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface ActionStats {
  spikes: number;
  blocks: number;
  sets: number;
  receives: number;
  serves: number;
  total: number;
}

export interface UploadResponse {
  video_id: number;
  job_id: number;
  filename: string;
  status: string;
}

// Upload API
export interface UploadOptions {
  /** Called with a 0-100 value reflecting actual network upload progress. */
  onProgress?: (percent: number) => void;
  /** Pass an AbortController signal to enable upload cancellation. */
  signal?: AbortSignal;
  /** Sportas UK 1–5 skill level — adjusts detection confidence thresholds. */
  skillLevel?: number;
}

export const uploadVideo = async (
  file: File,
  options?: UploadOptions,
): Promise<UploadResponse> => {
  const formData = new FormData();
  formData.append('file', file);
  if (options?.skillLevel != null) {
    formData.append('skill_level', String(options.skillLevel));
  }

  const response = await api.post('/upload/', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    onUploadProgress: options?.onProgress
      ? (progressEvent) => {
          if (progressEvent.total) {
            const percent = Math.round(
              (progressEvent.loaded * 100) / progressEvent.total,
            );
            options.onProgress!(percent);
          }
        }
      : undefined,
    signal: options?.signal,
  });
  return response.data;
};

// Jobs API
export const getJobStatus = async (jobId: number): Promise<VideoJob> => {
  const response = await api.get(`/jobs/${jobId}`);
  return response.data;
};

export const getJobByVideo = async (videoId: number): Promise<VideoJob> => {
  const response = await api.get(`/jobs/video/${videoId}`);
  return response.data;
};

// Analytics API
export const getActionStats = async (videoId: number): Promise<ActionStats> => {
  const response = await api.get(`/analytics/${videoId}/stats`);
  return response.data;
};

export const getAnalyticsSummary = async (videoId: number) => {
  const response = await api.get(`/analytics/${videoId}/summary`);
  return response.data;
};

export interface DetectionFeedback {
  id: number;
  feedback_type: 'confirm' | 'reject' | 'relabel';
  corrected_action: string | null;
}

export interface TimelineEvent {
  frame: number;
  timestamp: number;
  action: string;
  confidence: number;
  snapshot_url: string | null;
  feedback: DetectionFeedback | null;
  team: string | null;
  court_x: number | null;
  court_y: number | null;
  track_id: string | null;
}

export interface TimelineData {
  video_id: number;
  duration_seconds: number;
  fps: number;
  total_frames: number;
  events: TimelineEvent[];
}

export const getActionTimeline = async (videoId: number): Promise<TimelineData> => {
  const response = await api.get(`/analytics/${videoId}/timeline`);
  return response.data;
};

export interface GameSegment {
  start_frame: number;
  end_frame: number;
  timestamp_start: number;
  timestamp_end: number;
  game_state: 'play' | 'no-play' | 'service';
  confidence: number;
  manually_corrected?: boolean;
  source?: string;   // "validated_synthetic" | "post_hoc_serve_evidence" | undefined
  synthetic?: boolean;
}

export interface GameSegmentsData {
  video_id: number;
  duration_seconds: number;
  fps: number;
  total_frames: number;
  play_frames: number;
  skipped_frames: number;
  segments: GameSegment[];
  segment_statistics: Record<string, { count: number; total_duration_seconds: number }>;
}

export const getGameSegments = async (videoId: number): Promise<GameSegmentsData> => {
  const response = await api.get(`/analytics/${videoId}/game-segments`);
  return response.data;
};

export const downloadAnalytics = async (videoId: number): Promise<Blob> => {
  const response = await api.get(`/analytics/${videoId}/download`, {
    responseType: 'blob',
  });
  return response.data;
};

// Videos API
export const getAllVideos = async (): Promise<Video[]> => {
  const response = await api.get('/videos/');
  return response.data;
};

export const getVideo = async (videoId: number): Promise<Video> => {
  const response = await api.get(`/videos/${videoId}`);
  return response.data;
};

export const deleteVideo = async (videoId: number): Promise<void> => {
  await api.delete(`/videos/${videoId}`);
};

// Feedback API (Human-in-the-Loop)
export interface FeedbackSubmission {
  frame: number;
  original_action: string;
  feedback_type: 'confirm' | 'reject' | 'relabel';
  corrected_action?: string;
  confidence?: number;
}

export const submitFeedback = async (
  videoId: number,
  data: FeedbackSubmission,
): Promise<DetectionFeedback> => {
  const response = await api.post(`/analytics/${videoId}/feedback`, data);
  return response.data;
};

export const deleteFeedback = async (
  videoId: number,
  feedbackId: number,
): Promise<void> => {
  await api.delete(`/analytics/${videoId}/feedback/${feedbackId}`);
};

// Cross-Validation API
export interface CrossValidationFlag {
  type: 'service_confirmed' | 'service_no_serve' | 'serve_no_service';
  segment_start_frame?: number;
  segment_end_frame?: number;
  frame?: number;
  timestamp_start?: number;
  timestamp_end?: number;
  timestamp?: number;
  confidence: number;
  user_override?: 'confirmed' | 'dismissed' | null;
}

export interface CrossValidationData {
  video_id: number;
  flags: CrossValidationFlag[];
  summary: {
    service_confirmed: number;
    service_no_serve: number;
    serve_no_service: number;
  };
}

export const getCrossValidation = async (videoId: number): Promise<CrossValidationData> => {
  const response = await api.get(`/analytics/${videoId}/cross-validation`);
  return response.data;
};

export const updateCrossValidationFlag = async (
  videoId: number,
  flagIndex: number,
  override: 'confirmed' | 'dismissed' | null,
): Promise<CrossValidationFlag> => {
  const response = await api.put(
    `/analytics/${videoId}/cross-validation/${flagIndex}`,
    { user_override: override }
  );
  return response.data;
};

// Add Game Segment API
export interface AddGameSegmentPayload {
  game_state: 'play' | 'no-play' | 'service';
  timestamp_start: number;
  timestamp_end: number;
}

export const addGameSegment = async (
  videoId: number,
  payload: AddGameSegmentPayload,
): Promise<GameSegmentsData> => {
  const response = await api.post(`/analytics/${videoId}/game-segments`, payload);
  return response.data;
};

// Segment Correction API
export const updateGameSegment = async (
  videoId: number,
  segmentIndex: number,
  update: { game_state?: string },
): Promise<void> => {
  await api.put(`/analytics/${videoId}/game-segments/${segmentIndex}`, update);
};

// Video URL API
export interface VideoUrlData {
  video_id: number;
  video_url: string;
}

export const getVideoUrl = async (videoId: number): Promise<VideoUrlData> => {
  const response = await api.get(`/analytics/${videoId}/video-url`);
  return response.data;
};

// Court Config / Team Attribution API
export interface CourtConfig {
  team_a_name: string;
  team_b_name: string;
  // Legacy fields (may be present in old records)
  net_position?: { type: string; value: number };
  team_left?: string;
  team_right?: string;
  side_switches?: Array<{ frame: number; timestamp: number }>;
  frame_width?: number;
  frame_height?: number;
}

export const getCourtConfig = async (videoId: number): Promise<CourtConfig> => {
  const response = await api.get(`/analytics/${videoId}/court-config`);
  return response.data;
};

export const setCourtConfig = async (
  videoId: number,
  config: Partial<CourtConfig>,
): Promise<{ court_config: CourtConfig }> => {
  const response = await api.put(`/analytics/${videoId}/court-config`, config);
  return response.data;
};

export interface InferenceWarning {
  type: string; // "inferred_spike_set_block_gap" | "speculative_service_rejected" | "post_hoc_service_inserted" | "short_segment_merged"
  // inferred spike fields
  class_name?: string;
  confidence?: number;
  inferred?: boolean;
  inference_rule?: string;
  frame?: number;
  timestamp?: number;
  set_frame?: number;
  block_frame?: number;
  set_confidence?: number;
  block_confidence?: number;
  ball_visible_in_window?: boolean;
  rally_index?: number;
  // service/segment warning fields
  timestamp_start?: number;
  timestamp_end?: number;
  start_frame?: number;
  end_frame?: number;
  reason?: string;
  source?: string;
  source_serve_frame?: number;
  // short segment merge fields
  original_state?: string;
  merged_into_state?: string;
  duration_s?: number;
}

export interface InferenceWarningsData {
  analytics_id: number;
  warnings: InferenceWarning[];
}

export interface RallyEvent {
  rally_index: number;
  start_frame: number;
  end_frame: number;
  timestamp_start: number;
  timestamp_end: number;
  duration_seconds: number;
  action_sequence: string[];
  action_count: number;
  winner: string | null;
  winner_confidence: 'heuristic' | null;
  inferred_events?: InferenceWarning[];
}

export interface RalliesData {
  video_id: number;
  rallies: RallyEvent[];
  transition_matrix: Record<string, Record<string, number>>;
  total_rallies: number;
}

// Detection Distribution API (raw detections + confidence histogram + regulation report)
export interface DetectionBuckets {
  [className: string]: { [bucketLabel: string]: number };
}

export interface RegulationEntry {
  original_count: number;
  regulated_count: number;
  threshold_applied: number;
  trigger: 'rate_cap' | 'ratio_check';
}

export interface ActionCountsByStage {
  raw: number;
  nms: number;
  regulated: number;
}

export interface DetectionDistributionData {
  buckets: DetectionBuckets;
  raw_data_available: boolean;
  regulation_report: { [className: string]: RegulationEntry } | null;
  play_seconds: number;
  action_counts_by_stage: { [className: string]: ActionCountsByStage };
}

export const getDetectionDistribution = async (videoId: number): Promise<DetectionDistributionData> => {
  const response = await api.get(`/analytics/${videoId}/detection-distribution`);
  return response.data;
};

export const getRallies = async (videoId: number): Promise<RalliesData> => {
  const response = await api.get(`/analytics/${videoId}/rallies`);
  return response.data;
};

export const getInferenceWarnings = async (videoId: number): Promise<InferenceWarningsData> => {
  const response = await api.get(`/analytics/${videoId}/inference-warnings`);
  return response.data;
};

// ── Voli AI coach ─────────────────────────────────────────────────────────────
export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatResponse {
  reply: string;
}

export const getVoliOpening = async (videoId: number): Promise<ChatResponse> => {
  const response = await api.get(`/analytics/${videoId}/chat/opening`);
  return response.data;
};

export const sendMatchChat = async (
  videoId: number,
  message: string,
  history: ChatMessage[],
): Promise<ChatResponse> => {
  const response = await api.post(`/analytics/${videoId}/chat`, { message, history });
  return response.data;
};

export const sendGeneralChat = async (
  message: string,
  history: ChatMessage[],
): Promise<ChatResponse> => {
  const response = await api.post('/chat', { message, history });
  return response.data;
};

