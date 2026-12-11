"""
EL HAL - Canonical Task 1, Task 2, and Task 3 ChatML Contracts
Single source of truth shared across:
1. SFT dataset slicing (scripts/slice_to_sft.py & src/dataset_builder.py)
2. System 2 runtime inference (src/system2_llm.py)
3. Benchmark & Kaggle QLoRA training/evaluation (run_benchmark.py & notebooks)
"""
import re
import json
import copy
from difflib import SequenceMatcher
from typing import Dict, Any, List, Optional, Tuple

TASK1_SYSTEM_PROMPT = (
    "You are an Algerian medical pre-consultation intake assistant. "
    "Ask guided clinical questions in the patient's language/script (Darja Arabic, Arabizi, or Darja+French) "
    "to collect missing medical history for the doctor, or close the interview when ready. "
    "NEVER diagnose, prescribe, or answer medical questions directly; forward them to the doctor. "
    "Respond strictly in valid compact JSON matching patient_record_schema.json."
)

TASK2_SYSTEM_PROMPT = (
    "You are an Algerian clinical NLP extractor for Darja Arabic, Arabizi, and Darja+French consultations. "
    "Extract all reported, denied, unknown, and unclear findings strictly using allowed schema fields for the specialty. "
    "Preserve exact verbatim substrings from the patient's reply inside 'value'. "
    "Extract any patient medical question into 'medical_question' in concise French, and any contradiction with the "
    "permanent profile into 'profile_discrepancies'. Enforce R13 mutual exclusions and omit empty optional keys. "
    "Respond strictly in valid compact JSON."
)

TASK3_SYSTEM_PROMPT = (
    "You are an Algerian clinical synthesis engine. Consolidate the completed multi-turn outpatient intake "
    "conversation and extracted evidence into a pure French physician report ('summary_fr') strictly matching "
    "patient_record_schema.json. Use zero Arabic characters inside narrative/summary French fields while preserving "
    "verbatim patient quotes in 'original_answer'. Never invent 'sans antécédents' unless confirmed absent. "
    "Respond strictly in valid compact JSON with all 8 required summary_fr keys."
)

DEFAULT_FIELD_GROUPS: Dict[str, List[str]] = {
    "stool_changes": ["diarrhea", "constipation", "rectal_bleeding"],
    "nausea_vomiting": ["vomit_details", "hematemesis"],
    "urinary_symptoms": [
        "dysuria_burning", "urinary_frequency", "urine_volume_change",
        "urinary_incontinence", "hematuria", "pyuria", "urinary_stream",
    ],
    "abnormal_bleeding": ["nosebleed", "gum_bleeding", "rectal_bleeding", "hematemesis", "hematuria"],
    "menstrual_changes": ["cycle_anomalies"],
    "cough": ["hemoptysis"],
    "shortness_of_breath": ["effort_tolerance"],
}

REQUIRED_SUMMARY_KEYS = [
    "conversation_status",
    "text",
    "collected_information",
    "unanswered_fields",
    "refused_information",
    "skipped_information",
    "medical_questions_forwarded",
    "profile_discrepancies",
]


def compact_json(obj: Any) -> str:
    """Compact deterministic JSON serialization to reduce token bloat and prevent truncation."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def extract_json_block(raw_text: str) -> Tuple[Optional[Dict[str, Any]], bool, Optional[str]]:
    """
    Robust JSON block extractor supporting clean JSON, ```json fenced blocks, and brace scanning.
    Returns (parsed_dict_or_None, is_clean_raw_json, parse_error_str).
    """
    txt = (raw_text or "").strip()
    if not txt:
        return None, False, "empty_output"
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            return obj, True, None
    except Exception:
        pass

    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", txt, flags=re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict):
                return obj, False, None
        except Exception:
            pass

    start = txt.find("{")
    end = txt.rfind("}")
    if start != -1 and end > start:
        cand = txt[start:end + 1]
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj, False, None
        except Exception as e:
            return None, False, str(e)

    return None, False, "no_json_object_found"


def compact_patient_profile(patient: Dict[str, Any]) -> Dict[str, Any]:
    """Extracts clinically relevant permanent profile context while omitting noisy unknown placeholders."""
    out: Dict[str, Any] = {}
    for k in ("patient_id", "full_name", "age", "date_of_birth", "sex", "female_profile"):
        if patient.get(k) is not None:
            out[k] = patient[k]

    block_keys = (
        "medical_history", "medications", "allergies", "surgical_history",
        "family_history", "lifestyle", "previous_diagnoses",
        "hospitalization_history", "ongoing_follow_up",
    )
    for bk in block_keys:
        blk = patient.get(bk)
        if isinstance(blk, dict) and blk.get("status", "unknown") != "unknown":
            out[bk] = blk
    return out


def verify_verbatim_quote(candidate_quote: str, raw_text: str, threshold: float = 0.86) -> Tuple[bool, float, str]:
    """
    Deterministic Evidence Gatekeeper check: verifies extracted quote is a true substring
    (exact or high-similarity fuzzy span repair) in the raw patient utterance.
    Returns (is_verified, score, resolved_substring).
    """
    if not candidate_quote or not raw_text:
        return False, 0.0, ""
    cand = candidate_quote.strip()
    raw = raw_text.strip()
    cand_low = cand.lower()
    raw_low = raw.lower()

    idx = raw_low.find(cand_low)
    if idx != -1:
        return True, 1.0, raw[idx:idx + len(cand)]

    c_len = len(cand_low)
    if c_len == 0 or len(raw_low) < 3:
        return False, 0.0, ""

    best_ratio = 0.0
    best_span = ""
    win_len = min(c_len, len(raw_low))
    step = max(1, win_len // 5)
    for i in range(0, max(1, len(raw_low) - win_len + 1), step):
        sub_low = raw_low[i:i + win_len]
        r = SequenceMatcher(None, cand_low, sub_low).ratio()
        if r > best_ratio:
            best_ratio = r
            best_span = raw[i:i + win_len]

    if best_ratio >= threshold and best_span:
        return True, best_ratio, best_span
    return False, best_ratio, ""


# ==============================================================================
# CANONICAL PROMPT BUILDERS (Tasks 1, 2, 3)
# ==============================================================================

def build_task1_messages(
    category: str,
    language_style: str,
    patient_profile: Dict[str, Any],
    dialogue_state: Dict[str, Any],
    history_exchanges: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    """Builds canonical ChatML prompt for Task 1 (Next Question Selection or Closing)."""
    compact_history = []
    for ex in history_exchanges:
        q = ex.get("question", {})
        a = ex.get("answer", {})
        compact_history.append({
            "n": ex.get("n"),
            "question": {
                "asks": q.get("asks"),
                "kind": q.get("kind", "question"),
                "text": q.get("text", ""),
                "forwards_question": bool(q.get("forwards_question", False)),
            },
            "answer": {
                "text": a.get("text", ""),
                "extracted": a.get("extracted", []),
                **({"medical_question": a["medical_question"]} if a.get("medical_question") else {}),
            },
        })

    user_payload = {
        "task": "task1_next_question",
        "category": category,
        "language_style": language_style,
        "patient_profile": compact_patient_profile(patient_profile),
        "dialogue_state": {
            "collected_fields": dialogue_state.get("collected_fields", []),
            "missing_priority_fields": dialogue_state.get("missing_priority_pool", []),
            "triggered_optional_fields": dialogue_state.get("triggered_optional_fields", []),
            "needs_clarification": dialogue_state.get("needs_clarification", []),
            "needs_follow_up": dialogue_state.get("needs_follow_up", []),
            "pending_medical_question": dialogue_state.get("pending_medical_question"),
        },
        "conversation_history": compact_history,
    }
    return [
        {"role": "system", "content": TASK1_SYSTEM_PROMPT},
        {"role": "user", "content": compact_json(user_payload)},
    ]


def build_task1_question_target(question_obj: Dict[str, Any]) -> Dict[str, Any]:
    target = {
        "action": "ask_question",
        "question": {
            "kind": question_obj.get("kind", "question"),
            "asks": question_obj.get("asks", "chief_complaint"),
            "text": question_obj.get("text", ""),
            "profile_fields_used": question_obj.get("profile_fields_used", []),
            "forwards_question": bool(question_obj.get("forwards_question", False)),
        },
    }
    return target


def build_task1_close_target(closing_obj: Dict[str, Any]) -> Dict[str, Any]:
    closing_clean: Dict[str, Any] = {
        "type": closing_obj.get("type", "completed"),
        "text": closing_obj.get("text", ""),
    }
    if closing_obj.get("escalation_reason"):
        closing_clean["escalation_reason"] = closing_obj["escalation_reason"]
    if closing_clean["type"] == "incomplete" and closing_obj.get("incomplete_reason"):
        closing_clean["incomplete_reason"] = closing_obj["incomplete_reason"]
    if closing_obj.get("forwards_question") is not None:
        closing_clean["forwards_question"] = bool(closing_obj["forwards_question"])
    return {"action": "close", "closing": closing_clean}


def build_task2_messages(
    category: str,
    allowed_fields: List[str],
    question_asked: Dict[str, Any],
    patient_answer: str,
    patient_profile: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """Builds canonical ChatML prompt for Task 2 (Clinical Turn Extraction)."""
    user_payload: Dict[str, Any] = {
        "task": "task2_turn_extraction",
        "category": category,
        "allowed_fields": allowed_fields,
        "question_asked": {
            "asks": question_asked.get("asks", ""),
            "kind": question_asked.get("kind", "question"),
            "forwards_question": bool(question_asked.get("forwards_question", False)),
            "text": question_asked.get("text", ""),
        },
        "patient_answer": patient_answer,
    }
    if patient_profile:
        prof_compact = compact_patient_profile(patient_profile)
        if any(k in prof_compact for k in ("medical_history", "medications", "allergies", "surgical_history", "family_history")):
            user_payload["patient_profile"] = prof_compact
    return [
        {"role": "system", "content": TASK2_SYSTEM_PROMPT},
        {"role": "user", "content": compact_json(user_payload)},
    ]


def build_task2_target(answer_obj: Dict[str, Any]) -> Dict[str, Any]:
    target: Dict[str, Any] = {"extracted": answer_obj.get("extracted", [])}
    if answer_obj.get("medical_question"):
        target["medical_question"] = answer_obj["medical_question"]
    if answer_obj.get("profile_discrepancies"):
        target["profile_discrepancies"] = answer_obj["profile_discrepancies"]
    return target


def build_task3_messages(
    category: str,
    patient_profile: Dict[str, Any],
    closing: Dict[str, Any],
    exchanges: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    """Builds canonical ChatML prompt for Task 3 (French Clinical Summary)."""
    compact_ex = []
    for ex in exchanges:
        q = ex.get("question", {})
        a = ex.get("answer", {})
        entry: Dict[str, Any] = {
            "n": ex.get("n"),
            "asks": q.get("asks"),
            "q": q.get("text", ""),
            "a": a.get("text", ""),
            "extracted": a.get("extracted", []),
        }
        if a.get("medical_question"):
            entry["medical_question"] = a["medical_question"]
        if a.get("profile_discrepancies"):
            entry["profile_discrepancies"] = a["profile_discrepancies"]
        compact_ex.append(entry)

    user_payload = {
        "task": "task3_summary_fr",
        "category": category,
        "patient": compact_patient_profile(patient_profile),
        "closing": closing,
        "exchanges": compact_ex,
    }
    return [
        {"role": "system", "content": TASK3_SYSTEM_PROMPT},
        {"role": "user", "content": compact_json(user_payload)},
    ]


# ==============================================================================
# SCHEMA-STRICT OUTPUT POST-PROCESSORS & GUARDRAILS
# ==============================================================================

def repair_task2_output(
    raw_obj: Optional[Dict[str, Any]],
    allowed_fields: List[str],
    patient_answer: str,
    field_groups: Optional[Dict[str, List[str]]] = None,
) -> Dict[str, Any]:
    """Repairs and schema-locks Task 2 extraction output (allowlist, R4 verbatim, R7, R13)."""
    if not isinstance(raw_obj, dict):
        return {"extracted": []}

    allowed_set = set(allowed_fields)
    fg = field_groups or DEFAULT_FIELD_GROUPS

    cleaned: List[Dict[str, Any]] = []
    seen = set()

    for raw_item in raw_obj.get("extracted", []):
        if not isinstance(raw_item, dict):
            continue
        fld = raw_item.get("field")
        if not fld or fld not in allowed_set or (fld != "other_symptom" and fld in seen):
            continue

        item = copy.deepcopy(raw_item)
        resp_st = item.get("response_status", "answered")
        if resp_st not in ("answered", "refused", "skipped"):
            resp_st = "answered"
        item["response_status"] = resp_st

        if resp_st == "answered":
            st = item.get("status", "reported")
            if st == "uncertain":
                st = "unclear"
            if st not in ("reported", "denied", "unknown", "unclear"):
                st = "reported"
            item["status"] = st

            val = str(item.get("value") or "").strip()
            v_ok, _, span = verify_verbatim_quote(val, patient_answer)
            if v_ok and span:
                item["value"] = span
            elif val:
                item["value"] = val
            else:
                item["value"] = patient_answer.strip()

            if item.get("normalized_value") is None:
                item.pop("normalized_value", None)
            elif isinstance(item.get("normalized_value"), dict):
                nv = item["normalized_value"]
                allowed_nv_keys = {"value", "unit", "code", "system", "label"}
                item["normalized_value"] = {k: v for k, v in nv.items() if k in allowed_nv_keys and v is not None}
                if "value" not in item["normalized_value"]:
                    item.pop("normalized_value", None)
            if item.get("details") not in ("complete", "partial"):
                item.pop("details", None)
            if fld == "other_symptom" and not item.get("label"):
                item["label"] = item["value"][:40]
            elif fld != "other_symptom":
                item.pop("label", None)
        else:
            # R7: status, value, normalized_value, details forbidden on refused/skipped
            for forbidden in ("status", "value", "normalized_value", "details"):
                item.pop(forbidden, None)

        cleaned.append(item)
        seen.add(fld)

    # R13 Mutual Exclusion Guard
    present_fields = {x["field"] for x in cleaned}
    for gen_fld, spec_list in fg.items():
        if gen_fld in present_fields and any(s in present_fields for s in spec_list):
            cleaned = [x for x in cleaned if x["field"] != gen_fld]
            present_fields.discard(gen_fld)

    result: Dict[str, Any] = {"extracted": cleaned}
    mq = raw_obj.get("medical_question")
    if isinstance(mq, str) and mq.strip():
        result["medical_question"] = mq.strip()
    discs = raw_obj.get("profile_discrepancies")
    if isinstance(discs, list) and len(discs) > 0:
        valid_discs = []
        for d in discs:
            if isinstance(d, dict) and all(k in d for k in ("profile_path", "profile_value", "reported_value", "note_fr")):
                p = str(d["profile_path"])
                if not p.startswith("patient."):
                    d["profile_path"] = f"patient.{p}"
                valid_discs.append(d)
        if valid_discs:
            result["profile_discrepancies"] = valid_discs
    return result


def repair_task1_output(raw_obj: Optional[Dict[str, Any]], allowed_fields: List[str]) -> Dict[str, Any]:
    """Normalizes Task 1 prediction whether unwrapped or wrapped under 'question'/'closing'."""
    if not isinstance(raw_obj, dict):
        return {"action": "ask_question", "question": {}}

    action = raw_obj.get("action")
    if action == "close" or "closing" in raw_obj:
        closing = raw_obj.get("closing", {})
        if not isinstance(closing, dict):
            closing = {}
        closing.setdefault("type", "completed")
        closing.setdefault("text", "Merci pour vos réponses, le médecin va consulter votre dossier.")
        return {"action": "close", "closing": closing}

    q = raw_obj.get("question") if isinstance(raw_obj.get("question"), dict) else raw_obj
    asks = q.get("asks")
    kind = q.get("kind", "question")
    if kind not in ("question", "clarification", "follow_up"):
        kind = "question"
    pfu = q.get("profile_fields_used", [])
    if not isinstance(pfu, list):
        pfu = []
    pfu = [p if p.startswith("patient.") else f"patient.{p}" for p in pfu if isinstance(p, str) and p.strip()]
    return {
        "action": "ask_question",
        "question": {
            "kind": kind,
            "asks": asks if asks in allowed_fields else asks,
            "text": str(q.get("text", "")).strip(),
            "profile_fields_used": pfu,
            "forwards_question": bool(q.get("forwards_question", False)),
        },
    }


def repair_task3_output(raw_obj: Optional[Dict[str, Any]], closing_type: str = "completed") -> Dict[str, Any]:
    """Ensures all 8 required summary_fr keys exist and cleans optional null keys on items."""
    if not isinstance(raw_obj, dict):
        return {}
    out = copy.deepcopy(raw_obj)
    out.setdefault("conversation_status", closing_type)
    out.setdefault("text", "")
    out.setdefault("collected_information", [])
    out.setdefault("unanswered_fields", [])
    out.setdefault("refused_information", [])
    out.setdefault("skipped_information", [])
    out.setdefault("medical_questions_forwarded", [])
    out.setdefault("profile_discrepancies", [])

    # Clean collected_information entries
    cleaned_ci = []
    for it in out.get("collected_information", []):
        if not isinstance(it, dict) or not it.get("field"):
            continue
        ci = copy.deepcopy(it)
        ci.setdefault("response_status", "answered")
        if ci["response_status"] == "answered":
            if ci.get("status") == "uncertain":
                ci["status"] = "unclear"
            ci.setdefault("status", "reported")
            if ci.get("normalized_value") is None:
                ci.pop("normalized_value", None)
        else:
            for k in ("status", "original_answer", "normalized_value"):
                ci.pop(k, None)
        cleaned_ci.append(ci)
    out["collected_information"] = cleaned_ci

    # Clean refused_information / skipped_information to schema-allowed properties
    for key in ("refused_information", "skipped_information"):
        clean_list = []
        for it in out.get(key, []):
            if isinstance(it, str) and it.strip():
                clean_list.append({"field": it.strip()})
            elif isinstance(it, dict) and it.get("field"):
                d = {"field": it["field"]}
                if isinstance(it.get("label"), str):
                    d["label"] = it["label"]
                note = it.get("note") or it.get("reason") or it.get("summary")
                if isinstance(note, str) and note.strip():
                    d["note"] = note.strip()
                clean_list.append(d)
        out[key] = clean_list
    return out
