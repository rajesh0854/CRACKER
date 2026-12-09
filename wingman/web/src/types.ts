export type Role = 'runner' | 'wingman' | 'overlay';

export type SignalType =
  | 'DONT_ANSWER'
  | 'ASK_CLARIFICATION'
  | 'ASK_AGAIN'
  | 'SLOW_DOWN'
  | 'GOOD_JOB'
  | 'CHANGE_TOPIC'
  | 'TAKE_PAUSE'
  | 'LOOKING_UP'
  | 'DANGER_WRONG_TRACK'
  | 'WRAP_UP'
  | 'GO_DEEPER'
  | 'CODE_COMING'
  | string;

export interface SignalDefinition {
  type: SignalType;
  label: string;
  shortLabel: string;
  icon?: string;
  hotkey?: string;
  color: 'red' | 'yellow' | 'blue' | 'green' | 'orange' | 'purple' | 'amber' | 'teal' | 'gray' | 'emerald' | 'cyan' | string;
  description: string;
}

export interface CustomSignal {
  id: string;
  type: string;
  label: string;
  short_label: string;
  hotkey: string;
  color: string;
  description: string;
}

export interface StreamingDraft {
  streamId: string;
  text: string;
  isFinal: boolean;
  senderName?: string;
  senderRole?: string;
  answerType?: string;
  timestamp?: number;
}

export interface AnswerItem {
  id: string;
  text: string;
  answer_type: 'text' | 'code' | 'approach';
  sender_role: string;
  sender_name: string;
  timestamp: number;
  verdict?: 'correct' | 'wrong' | null;
}

export interface FollowUpChip {
  label: string;
  prompt: string;
}

export interface CodingSolution {
  code?: string;
  approach?: string;
  complexity_points?: string;
  time_complexity?: string;
  space_complexity?: string;
  explanation?: string;
  followup_answer?: string;
  follow_ups?: FollowUpChip[];
}

export interface TheoryResponse {
  short_answer: string;
  detailed_explanation?: string;
  follow_ups?: FollowUpChip[];
}

export interface ChatMessage {
  id: string;
  sender: 'user' | 'ai';
  text: string;
  solution?: CodingSolution;
  theory?: TheoryResponse;
  language?: string;
  timestamp: number;
}

export interface SignalEvent {
  id: string;
  signal_type: SignalType;
  message?: string;
  sender_name: string;
  timestamp: number;
}

export interface Participant {
  id: string;
  role: Role;
  name: string;
  os?: string;
}

export interface ActiveRunnerSession {
  runner_id?: string;
  session_code: string;
  runner_name?: string;
  runner_os: string;
  overlay_connected?: boolean;
  runner_connected: boolean;
  wingmen_count: number;
  participants_count: number;
  screen_available?: boolean;
  screen_streaming?: boolean;
  screen_controlling?: boolean;
  created_at?: number;
}

export type ScreenQualityPreset = 'smooth' | 'bw' | 'crisp' | 'low_bw';

export interface ScreenDisplayInfo {
  id: number;
  name: string;
  width: number;
  height: number;
  logical_width: number;
  logical_height: number;
  scale: number;
  origin_x: number;
  origin_y: number;
  primary: boolean;
}

export interface ScreenROIRect {
  nx: number;
  ny: number;
  nw: number;
  nh: number;
}

export interface ScreenShareStatus {
  session_code: string;
  available: boolean;
  streaming: boolean;
  paused_by_runner: boolean;
  local_input_yield: boolean;
  can_control: boolean;
  control_reason?: string;
  agent_os: string;
  agent_name: string;
  displays: ScreenDisplayInfo[];
  codecs: string[];
  active_codec: string;
  active_preset: ScreenQualityPreset | string;
  active_display: number;
  active_roi?: ScreenROIRect | null;
  viewer_count: number;
  controller_id: string | null;
  controller_name: string | null;
}

export interface ScreenAgentStats {
  fps: number;
  bitrate_kbps: number;
  codec: string;
  width: number;
  height: number;
}

export interface NetworkInfo {
  primary_ip: string;
  port: number;
  base_url: string;
  interfaces: Array<{ type: string; ip: string }>;
  qr_code: string;
}
