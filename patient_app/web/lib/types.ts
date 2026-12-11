export type Lang = "fr" | "ar";
export type State = "welcome" | "identity" | "interview" | "closed" | "declined" | "wrong_patient" | "expired";
export type ClosingType = "completed" | "escalated" | "incomplete" | "abandoned";
export type ResponseStatus = "answered" | "refused" | "skipped";
export type IdentityNeed = "full_name" | "sex" | "age" | "female_profile";

export interface Turn {
  n: number;
  question: string;
  answer: string;
  response_status: ResponseStatus;
}

/** Everything the patient's browser receives. No field keys, extracted values or engine decisions. */
export interface SessionView {
  state: State;
  ui_language: Lang;
  category_label: string;
  development: boolean;
  consent_version: string;
  signed_in?: boolean;
  identity?: { first_name: string | null; age: number | null; needs: IdentityNeed[] };
  interview?: {
    turns: Turn[];
    current: { text: string; kind: string; choices: { options: string[]; multi: boolean } | null } | null;
    can_revise: number | null;
    progress: { answered: number; planned: number | null } | null;
  };
  closing?: { type: ClosingType; text: string };
  waiting?: { called: boolean; ahead: number; minutes: [number, number] | null; doctor: string | null };
  messages?: ChatMessage[];
}

/** Waiting room. Patient lines are verbatim; SanoX lines only carry the clinic sheet's own sentence. */
export interface ChatMessage {
  n: number;
  author: "patient" | "sanox";
  kind: "practical" | "for_doctor" | "clinic_answer" | "forwarded" | "urgent";
  text: string;
}

/** The patient's own account: their medical profile, one question per screen. */
export interface ProfileStep {
  key: string;
  title: string;
  hint: string | null;
  multi: boolean;
  other: boolean;
  count?: boolean;
  none_label: string | null;
  options: { value: string; label: string; fr?: string | null }[];
  answered: boolean;                                            // false: never asked yet
  answer: { choices: string[]; other: string | null } | null;   // null: skipped (or never asked)
}

export interface Account {
  first_name: string;
  full_name: string;
  sex: "female" | "male";
  age: number | null;
  steps: ProfileStep[];
  complete: boolean;
  my_doctors?: string[];
}

export interface Clinic {
  name: string;
  doctors: { id: string; name: string; specialty_label: string }[];
}

export type VisitStatus = "not_started" | "in_progress" | "completed" | "incomplete" | "escalated" | "abandoned";

/** One of the patient's own consultations (GET /api/account/consultations). */
export interface VisitRow {
  id: string;
  date: string;
  doctor: string | null;
  doctor_id: string | null;
  specialty: string;
  status: VisitStatus;
  review: "none" | "seen" | "validated";
  called: boolean;
  ticket: string | null;
  resumable: boolean;
}

export interface VisitDetail extends VisitRow {
  answers: { n: number; question: string; answer: string; status: "answered" | "refused" | "skipped" | string }[];
}
