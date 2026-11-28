export type IncidentCategory =
  | "road_accident"
  | "possible_visible_injury"
  | "fire_smoke"
  | "other_hazard"
  | "no_clear_emergency"
  | "uncertain";

export type IncidentStatus = "new" | "reviewing" | "resolved" | "closed";

export type CallStatus =
  | "not_started"
  | "queued"
  | "initiated"
  | "ringing"
  | "answered"
  | "completed"
  | "failed"
  | "unknown";

export type Incident = {
  id: string;
  category: IncidentCategory;
  ai_summary: string;
  confidence: number | null;
  needs_human_review: boolean;
  latitude: number | null;
  longitude: number | null;
  address: string | null;
  witness_answers: Record<string, unknown>;
  image_reference: string | null;
  status: IncidentStatus;
  duplicate_review: { is_candidate: boolean; candidate_ids: string[] };
  call_status: CallStatus;
  created_at: string;
};

export const CATEGORY_LABELS: Record<IncidentCategory, string> = {
  road_accident: "Road accident",
  possible_visible_injury: "Possible visible injury",
  fire_smoke: "Fire or smoke",
  other_hazard: "Other hazard",
  no_clear_emergency: "No clear emergency",
  uncertain: "Uncertain",
};

export const CALL_STATUS_LABELS: Record<CallStatus, string> = {
  not_started: "Not started",
  queued: "Queued",
  initiated: "Initiated",
  ringing: "Ringing",
  answered: "Answered · acknowledgement unconfirmed",
  completed: "Completed · acknowledgement unconfirmed",
  failed: "Failed",
  unknown: "Unknown",
};
