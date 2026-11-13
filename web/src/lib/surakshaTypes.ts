import { rewriteLoopbackHost } from "./localUrl";

export type SurakshaTier = 1 | 2 | 3;

export type SurakshaMode = "idle" | "companion" | "investigation" | "coordination";

export type SurakshaLanguage = "hi-IN" | "en-IN";

export interface SurakshaTurn {
  speaker: "parent" | "suraksha";
  text: string;
  agent?: string;
  at?: string;
  /** This turn was spoken on her watch, not typed or spoken here. */
  on_watch?: boolean;
}

export interface SurakshaFamilyMember {
  id: string;
  name: string;
  relation: string;
  role?: "child" | "neighbour";
  availability: string;
  response_history?: unknown[];
}

export interface SurakshaHistoryDay {
  day: number;
  date: string;
  wake_detected_at?: string | null;
  checkin_at?: string | null;
  deviation_score: number;
  notes?: string;
  simulated?: boolean;
}

export interface SurakshaToday {
  date: string;
  wake_detected_at: string | null;
  im_okay_at?: string | null;
  activity_log: unknown[];
  call_log: unknown[];
  deviation_score: number;
  deviation_reasons: { code: string; weight: number; level: string }[];
  checkin_completed?: boolean;
  reminders_done?: number;
  past_wake_window?: boolean;
  simulated?: boolean;
}

export interface DeviationJudgment {
  concerning: boolean;
  severity: "none" | "low" | "medium" | "high" | "critical";
  confidence: number;
  reasons: string[];
  suggested_next: string;
}

export interface SurakshaAlertView {
  id: string;
  created_at: string;
  kind: string;
  status: string;
  tier: number;
  judgment?: DeviationJudgment | null;
  escalation_id?: string | null;
}

export interface ConsentRule {
  id: string;
  audience: string;
  audience_name: string;
  topic: string;
  except_emergency: boolean;
  description: string;
  description_hi: string;
  status: "pending_confirm" | "active" | "revoked" | "declined" | "superseded";
  created_at: string;
}

export interface SurakshaState {
  parent_id: string;
  parent_name: string;
  language?: SurakshaLanguage;
  honesty: string;
  honesty_label?: string;
  history_simulated?: boolean;
  today_live?: boolean;
  baseline: {
    wake_window: [string, string];
    typical_first_contact_time?: string;
    typical_call_duration_sec?: number;
    vocal_baseline?: { avg_pause_ms?: number; avg_words_per_min?: number };
  };
  history: SurakshaHistoryDay[];
  family_roster: SurakshaFamilyMember[];
  today: SurakshaToday;
  escalation_state: string;
  escalation_id?: string | null;
  tier: SurakshaTier;
  tier_label: string;
  tier_narration: string;
  mode: SurakshaMode | string;
  transcript: SurakshaTurn[];
  /** A conversation is happening on her wrist right now; this screen follows it live. */
  watch_live?: boolean;
  last_decision: {
    responder?: string | null;
    summary?: string;
    ack?: string;
  } | null;
  open_alert?: SurakshaAlertView | null;
  pending_rule?: ConsentRule | null;
  /** Today's medicines she has not confirmed yet (parent view only). */
  medicines_due?: MedicineDue[];
  /** A prescription Suraksha read and is waiting for her yes or no on (parent view only). */
  pending_prescription?: Prescription | null;
  updated_at?: string;
}

export interface PrescriptionMedicine {
  name: string;
  dose?: string;
  strength?: string;
  frequency?: string;
  duration?: string;
  times: string[];
  weekly?: boolean;
  as_needed?: boolean;
}

/** A prescription read by Textract + Comprehend Medical, proposed as reminders until she answers. */
export interface Prescription {
  id: string;
  status: "processing" | "pending_confirm" | "confirmed" | "declined" | "empty" | "failed";
  created_at: string;
  submitted_by?: string;
  submitted_by_name?: string;
  medicines?: PrescriptionMedicine[];
  error?: string;
}

export interface MedicineDue {
  id: string;
  name: string;
  time?: string | null;
}

/** Something she told Suraksha that it keeps, and that she can see and delete. */
export interface Memory {
  id: string;
  text: string;
  category: "person" | "preference" | "health" | "routine" | "place" | "event" | "other";
  importance: number;
  event_date?: string | null;
  created_at: string;
  source: string;
}

/** Counts from real records over the last 30 days. Empty means nothing has happened yet. */
export interface ImpactNumbers {
  window_days: number;
  from: string;
  to: string;
  live_days_recorded: number;
  check_ins: number;
  reminders_delivered: number;
  falls_detected: number;
  falls_resolved_by_her: number;
  falls_escalated_to_family: number;
  escalations: number;
  escalations_accepted: number;
  median_minutes_to_family_answer: number | null;
  messages_sent: Record<string, number>;
  messages_simulated: Record<string, number>;
  messages_failed: number;
  privacy_rules_active: number;
  memories_kept: number;
  medicine_doses_taken?: number;
  medicine_doses_missed?: number;
  medicine_adherence_pct?: number | null;
}

export interface ProactiveMessage {
  id: string;
  audience: string;
  kind:
    | "morning"
    | "evening"
    | "reminder"
    | "medicine_check"
    | "medicine_missed"
    | "prescription"
    | "investigation"
    | "neighbour_question"
    | "family_note"
    | "family_update"
    | "escalation_ask"
    | "escalation_informed"
    | "escalation_update"
    | "all_clear";
  title: string;
  body: string;
  data?: Record<string, string>;
  created_at: string;
}

export interface EscalationEvent {
  at: string;
  event: string;
  member?: string;
  by?: string;
  decision?: string;
  reason?: string;
}

export interface Escalation {
  id: string;
  alert_id: string;
  severity: string;
  status: string;
  current_contact?: string | null;
  responder?: string | null;
  contacted?: string[];
  created_at: string;
  timeline: EscalationEvent[];
}

/** The one screen whoever is on their way to her reads. Cedar decides which lines exist. */
export interface HandoffNote {
  escalation_id: string;
  severity?: string;
  status?: string;
  at?: string;
  parent_name?: string;
  headline: string;
  what_happened: string;
  checks: string[];
  facts: string[];
  withheld: string[];
  written_by: "suraksha" | "records" | "policy";
  emergency_number: string;
}

export const EMPTY_SURAKSHA: SurakshaState = {
  parent_id: "amma",
  parent_name: "Amma",
  language: "hi-IN",
  honesty: "Days before today are simulated history used to establish a baseline. Today is live.",
  history_simulated: true,
  today_live: true,
  baseline: { wake_window: ["06:30", "07:45"] },
  history: [],
  family_roster: [],
  today: {
    date: "",
    wake_detected_at: null,
    activity_log: [],
    call_log: [],
    deviation_score: 0,
    deviation_reasons: [],
  },
  escalation_state: "none",
  tier: 1,
  tier_label: "ask_parent_first",
  tier_narration: "Most days, Suraksha says nothing at all.",
  mode: "companion",
  transcript: [],
  last_decision: null,
};

export function surakshaApiUrl(): string {
  return rewriteLoopbackHost(
    (process.env.NEXT_PUBLIC_SURAKSHA_API_URL ?? "http://localhost:8002").replace(/\/$/, "")
  );
}
