// Shapes returned by the FastAPI service (report_generator.build_report and sanox_doctor.api).

export type FactStatus = "reported" | "denied" | "unknown" | "uncertain" | string;

export interface Fact {
  id: string;
  field: string;
  label: string;
  response_status: string;
  status: FactStatus | null;
  status_label: string | null;
  summary: string | null;
  original: string | null;
  original_rtl: boolean;
  exchange: number | null;
}

export interface ProfileBlock {
  key: string;
  title: string;
  status: "present" | "none" | "unknown" | string;
  items: { text: string; detail?: string | null; flag?: string | null }[];
  empty?: string;
}

export type SectionId = "reported" | "chronology" | "record" | "coverage" | "note";

interface SectionBase {
  id: SectionId;
  title: string;
  empty?: string;
}

export interface FactsSection extends SectionBase {
  kind: "facts";
  facts: Fact[];
  escalation_reason?: string | null;
}
export interface GroupsSection extends SectionBase {
  kind: "groups";
  groups: { key: string; title: string; facts: Fact[] }[];
}
export interface RecordSection extends SectionBase {
  kind: "record";
  note: string;
  profile: ProfileBlock[];
  folded: ProfileBlock[];
}
export interface CoverageItem {
  field?: string;
  label: string;
  note?: string | null;
}
export interface CoverageSection extends SectionBase {
  kind: "coverage";
  counts: { answered: number; refused: number; skipped: number; unanswered: number; unknown: number };
  refused: CoverageItem[];
  skipped: CoverageItem[];
  unanswered: CoverageItem[];
  closing_label: string;
  incomplete_reason: string | null;
  exchange_count: number;
}
export interface ChronologySection extends SectionBase {
  kind: "chronology";
  events: { id: string; when: string | null; title: string; detail: string | null; sources: string[] }[];
}
export interface NoteSection extends SectionBase {
  kind: "note";
}
export type Section = FactsSection | GroupsSection | ChronologySection | RecordSection | CoverageSection | NoteSection;

export interface Attention {
  kind: "warning_sign" | "patient_question" | "discrepancy" | "to_clarify";
  title: string;
  text: string;
  exchange: number | null;
  original: string | null;
  original_rtl: boolean;
}

export interface AbbreviationEntry {
  abbreviation: string;
  ambiguous: boolean;
  meanings: { meaning: string; categories: string[] }[];
  expansion: string | null;
  where?: string[];
}

export interface Exchange {
  n: number;
  asks: string | null;
  asks_label: string | null;
  kind: string;
  question: string | null;
  answer: string | null;
  question_rtl: boolean;
  answer_rtl: boolean;
  forwards_question: boolean;
  medical_question: string | null;
}

export interface Report {
  record_id: string;
  patient_id: string | null;
  category: string;
  category_label: string;
  summary_status: "ready" | "invalid" | "pending";
  summary_issues: string[];
  summary_text: string | null;
  header: {
    full_name: string | null;
    patient_id: string | null;
    date_of_birth: string | null;
    age: number | null;
    sex: string | null;
    age_sex: string | null;
    closing_type: string;
    closing_label: string;
    escalation_reason: string | null;
    incomplete_reason: string | null;
    language_label: string | null;
    exchange_count: number;
    allergies_status: string;
    allergies: { substance: string; reaction?: string | null }[];
  };
  headline: { text: string; source: "gemma" | "composed" | "doctor" | string };
  attention: Attention[];
  sections: Section[];
  section_order: SectionId[];
  transcript: Exchange[];
  abbreviations: AbbreviationEntry[];
}

export interface ReviewData {
  headline?: string;
  edits?: Record<string, string>;
  section_order?: SectionId[];
  note?: string;
  exam_items?: string[];
  abbreviation_choices?: Record<string, string>;
}

export interface Preferences {
  section_order?: SectionId[];
}

export interface ReportResponse {
  ticket: string;
  arrived_at: string;
  queue_state: "waiting" | "called" | "done";
  report: Report;
  review: { state: "new" | "seen" | "signed"; rev: number; version: number; data: ReviewData; seen_at: string | null };
  versions: { version: number; signed_at: string; signed_by: string }[];
  preferences: Preferences;
}

export interface QueueItem {
  record_id: string;
  ticket: string;
  arrived_at: string;
  wait_minutes: number;
  queue_state: "waiting" | "called" | "done";
  review_state: "new" | "seen" | "signed";
  headline: string;
  patient_name: string | null;
  patient_id: string | null;
  age_sex: string | null;
  closing_type: string;
  closing_label: string;
  summary_status: Report["summary_status"];
  flags: { warning_sign: number; patient_question: number; discrepancy: number; to_clarify: number };
}

export interface Doctor {
  id: number;
  name: string;
  email: string;
  specialty: string;
  specialty_label: string;
  preferences?: Preferences;
}

export type AbbreviationDictionary = Record<string, { meaning: string; categories: string[] }[]>;
