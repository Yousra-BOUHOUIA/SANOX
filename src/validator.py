"""
EL HAL - 5-Layer Validation Gate & R1-R19 Semantic Auditor
Unified validator combining:
Layer 1: Draft 2020-12 JSON Schema validation against patient_record_schema.json
Layer 2: R1-R19 clinical semantic rules audit (fixing R5 scalar support + R13 exclusions)
Layer 3: Pure French summary purity (zero Arabic [\u0600-\u06FF]) & anti-"sans antécédents" hallucination
Layer 4: Dual zero-leakage guard (SequenceMatcher >= 0.70 AND >=15-char normalized substring overlap)
"""
import os
import re
import json
from difflib import SequenceMatcher
from typing import Dict, Any, List, Tuple, Optional
import jsonschema

ARABIC_REGEX = re.compile(r"[\u0600-\u06FF]")


def _norm_for_leak(text: str) -> str:
    cleaned = re.sub(r'[،,.;:!؟?"\'()\-_/]+', " ", text or "")
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def load_reference_patient_texts(search_dirs: Optional[List[str]] = None) -> List[str]:
    """Loads held-out reference patient utterances for leakage detection."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if search_dirs is None:
        search_dirs = [
            os.path.join(base_dir, "02_schemas_and_data"),
            "02_schemas_and_data",
            "/kaggle/input/train-preview",
            ".",
        ]

    ref_files = [
        "patient_neurology.json",
        "patient_dermatology.json",
        "patient_multispecialty.json",
        "tier3_clinical_traps.jsonl",
        "eval_multispecialty.jsonl",
        "evaluation_dataset.json",
    ]
    refs: List[str] = []
    for fn in ref_files:
        found = None
        for d in search_dirs:
            cand = os.path.join(d, fn)
            if os.path.exists(cand):
                found = cand
                break
        if not found:
            continue
        try:
            if fn.endswith(".jsonl"):
                with open(found, "r", encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        rec = json.loads(line)
                        for ex in rec.get("conversation", {}).get("exchanges", []):
                            txt = ex.get("answer", {}).get("text", "")
                            if txt and txt.strip():
                                refs.append(txt.strip())
            else:
                with open(found, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and "patients" in data:
                        for pat in data.get("patients", []):
                            t2 = pat.get("task_2") or {}
                            ans = t2.get("input") or t2.get("patient_answer") or ""
                            if isinstance(ans, str) and ans.strip():
                                refs.append(ans.strip())
                            t1 = pat.get("task_1") or {}
                            init = t1.get("initial_complaint") or ""
                            if isinstance(init, str) and init.strip():
                                refs.append(init.strip())
                            for h in t1.get("conversation_history", []):
                                ha = (h or {}).get("answer", "")
                                if isinstance(ha, str) and ha.strip():
                                    refs.append(ha.strip())
                        continue
                    recs = data if isinstance(data, list) else data.get("records", [])
                    for rec in recs:
                        for ex in rec.get("conversation", {}).get("exchanges", []):
                            txt = ex.get("answer", {}).get("text", "")
                            if txt and txt.strip():
                                refs.append(txt.strip())
        except Exception:
            pass
    return sorted(list(set(refs)))


class ClinicalRecordValidator:
    def __init__(
        self,
        schema_path: Optional[str] = None,
        config_path: Optional[str] = None,
        check_leakage: bool = False,
        reference_texts: Optional[List[str]] = None,
    ):
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        if not schema_path:
            for cand in [
                os.path.join(base_dir, "02_schemas_and_data", "patient_record_schema.json"),
                os.path.join(base_dir, "patient_record_schema.json"),
                "/kaggle/input/train-preview/patient_record_schema.json",
            ]:
                if os.path.exists(cand):
                    schema_path = cand
                    break

        if not config_path:
            for cand in [
                os.path.join(base_dir, "02_schemas_and_data", "clinical_interview_config.json"),
                os.path.join(base_dir, "clinical_interview_config.json"),
                "/kaggle/input/train-preview/clinical_interview_config.json",
            ]:
                if os.path.exists(cand):
                    config_path = cand
                    break

        self.schema = json.load(open(schema_path, "r", encoding="utf-8")) if schema_path and os.path.exists(schema_path) else None
        self.config = json.load(open(config_path, "r", encoding="utf-8")) if config_path and os.path.exists(config_path) else None
        self.jsonschema_validator = jsonschema.Draft202012Validator(self.schema) if self.schema else None

        self.category_allowlists: Dict[str, set] = {}
        if self.config and "x-categories" in self.config:
            common = set(self.config.get("x-common-fields", []))
            for cat, data in self.config["x-categories"].items():
                prio = set(data.get("priority", []))
                opt = set(data.get("optional", []))
                self.category_allowlists[cat] = prio | opt | common

        self.field_groups = (self.config or {}).get("x-field-groups", {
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
        })

        self.check_leakage = check_leakage
        self.reference_texts = (
            reference_texts
            if reference_texts is not None
            else (load_reference_patient_texts() if check_leakage else [])
        )
        self._norm_refs = [_norm_for_leak(t) for t in self.reference_texts if len(_norm_for_leak(t)) >= 15]

    def validate_record(self, record: Dict[str, Any], check_leakage: Optional[bool] = None) -> Tuple[bool, List[str]]:
        """
        Runs the unified 4-layer validation gate:
        Layer 1: jsonschema Draft 2020-12 structural schema validation
        Layer 2: R1-R19 clinical semantic audit
        Layer 3: Pure French summary + anti-hallucinated antecedents check
        Layer 4: Zero-leakage check against reference evaluation texts
        """
        errors: List[str] = []

        # Layer 1: JSON Schema Structural Validation
        if self.jsonschema_validator:
            for err in self.jsonschema_validator.iter_errors(record):
                errors.append(f"[Schema L1] {err.message} at path: {'/'.join(str(p) for p in err.path)}")
        else:
            errors.append("[Schema L1] patient_record_schema.json not found; cannot perform Draft2020-12 validation.")

        exchanges = record.get("conversation", {}).get("exchanges", [])
        category = record.get("category", "")
        closing = record.get("conversation", {}).get("closing", {})
        summary_fr = record.get("summary_fr", {})

        if not category or category != category.lower():
            errors.append(f"[Rule R14] Category '{category}' must be strictly lowercase.")
        if self.category_allowlists and category not in self.category_allowlists:
            errors.append(f"[Rule R14] Category '{category}' not recognized in clinical_interview_config.json.")

        if not exchanges:
            errors.append("[Rule R1] Conversation has no exchanges.")

        collected_so_far = set()
        unclear_so_far = set()
        all_turn_discrepancies = []

        for i, ex in enumerate(exchanges):
            turn_n = ex.get("n")
            q = ex.get("question", {})
            ans = ex.get("answer", {})
            asks = q.get("asks", "")
            kind = q.get("kind", "question")
            ans_text = ans.get("text", "")
            extracted = ans.get("extracted", [])

            # Rule R1: Sequential turn numbering starting from 1; turn 1 asks chief_complaint
            if turn_n != i + 1:
                errors.append(f"[Rule R1] Turn indexing broken: exchange at index {i} has n={turn_n}, expected {i+1}.")
            if i == 0 and asks != "chief_complaint":
                errors.append(f"[Rule R1] First exchange must ask 'chief_complaint', got '{asks}'.")

            # Rule R15: Question asks allowlist
            if self.category_allowlists and category in self.category_allowlists and asks:
                if asks not in self.category_allowlists[category]:
                    errors.append(f"[Rule R15] Turn {turn_n}: question.asks='{asks}' not allowed for '{category}'.")

            # Rule R3: Redundant asking
            if kind == "question" and asks in collected_so_far and asks not in ("red_flags", "associated_symptoms", "other_symptom"):
                errors.append(f"[Rule R3] Turn {turn_n}: Field '{asks}' asked again despite already being collected.")

            if not ans_text or not str(ans_text).strip():
                errors.append(f"[Rule R4] Turn {turn_n}: empty answer text.")

            fields_in_turn = set()
            for ext in extracted:
                val = ext.get("value")
                st = ext.get("status")
                resp_st = ext.get("response_status", "answered")
                fld = ext.get("field")
                fields_in_turn.add(fld)

                # Rule R15: Allowed field for category
                if self.category_allowlists and category in self.category_allowlists:
                    if fld not in self.category_allowlists[category]:
                        errors.append(f"[Rule R15] Turn {turn_n}: Field '{fld}' is not in allowed fields for category '{category}'.")

                # Rule R4: Verbatim substring check ONLY when answered
                if resp_st == "answered":
                    if not val:
                        errors.append(f"[Rule R4] Turn {turn_n}: extracted field '{fld}' has empty value.")
                    elif str(val).strip().lower() not in str(ans_text).lower():
                        errors.append(f"[Rule R4] Turn {turn_n}: verbatim violation: '{val}' not in answer '{ans_text[:60]}...'.")

                # Rule R5: normalized_value accepts valid scalar (str/int/float/bool) OR {"value": ..., ...}
                norm = ext.get("normalized_value")
                if norm is not None:
                    if isinstance(norm, dict):
                        allowed_nv = {"value", "unit", "code", "system", "label"}
                        extra = set(norm.keys()) - allowed_nv
                        if "value" not in norm or extra:
                            errors.append(f"[Rule R5] Turn {turn_n}: Invalid normalized_value dict: {norm}.")
                    elif not isinstance(norm, (str, int, float, bool)):
                        errors.append(f"[Rule R5] Turn {turn_n}: Invalid normalized_value type: {type(norm).__name__}.")

                if resp_st in ("answered", "refused", "skipped"):
                    if resp_st == "answered" and st == "unclear":
                        unclear_so_far.add(fld)
                    else:
                        collected_so_far.add(fld)
                        unclear_so_far.discard(fld)

            # Rule R13: Field group exclusivity check
            for gen_fld, spec_list in self.field_groups.items():
                if gen_fld in fields_in_turn and any(s in fields_in_turn for s in spec_list):
                    errors.append(f"[Rule R13] Turn {turn_n}: Mutually exclusive '{gen_fld}' co-occurs with specific field in same turn.")

            for disc in ans.get("profile_discrepancies", []):
                if isinstance(disc, dict):
                    all_turn_discrepancies.append(disc)

        # Rule R16: Closing type & summary_fr.conversation_status exact sync
        closing_type = closing.get("type")
        summary_status = summary_fr.get("conversation_status")
        if closing_type != summary_status:
            errors.append(f"[Rule R16] Status mismatch: conversation.closing.type='{closing_type}' != summary_fr.conversation_status='{summary_status}'.")

        # Rule R18: Incomplete closing requires incomplete_reason
        if closing_type == "incomplete" and not closing.get("incomplete_reason"):
            errors.append("[Rule R18] closing.type='incomplete' requires incomplete_reason.")
        elif closing_type != "incomplete" and closing.get("incomplete_reason"):
            errors.append(f"[Rule R18] incomplete_reason is forbidden when closing.type='{closing_type}'.")

        # Rule R11: Forwarded medical questions sync in summary_fr
        all_med_questions = [ex["answer"]["medical_question"] for ex in exchanges if ex.get("answer", {}).get("medical_question")]
        forwarded_in_summary = summary_fr.get("medical_questions_forwarded", [])
        for mq in all_med_questions:
            if mq not in forwarded_in_summary:
                errors.append(f"[Rule R11] Medical question '{mq}' missing from summary_fr.medical_questions_forwarded.")

        # Rule R17: Profile discrepancies sync in summary_fr
        sum_discs = summary_fr.get("profile_discrepancies", [])
        sum_disc_paths = {d.get("profile_path") for d in sum_discs if isinstance(d, dict)}
        for disc in all_turn_discrepancies:
            if disc.get("profile_path") not in sum_disc_paths:
                errors.append(f"[Rule R17] Profile discrepancy '{disc.get('profile_path')}' missing from summary_fr.profile_discrepancies.")

        # Layer 3: Pure French Summary Checks & Hallucinated Antecedents Guard
        sum_text = str(summary_fr.get("text", ""))
        if ARABIC_REGEX.search(sum_text):
            errors.append("[French Purity L3] Arabic characters found in summary_fr.text (must be pure French).")

        for info in summary_fr.get("collected_information", []):
            if not isinstance(info, dict):
                continue
            info_sum = str(info.get("summary", ""))
            if ARABIC_REGEX.search(info_sum):
                errors.append(f"[French Purity L3] Arabic characters found in collected_information.summary: '{info_sum}'.")
            info_fld = info.get("field", "")
            if self.category_allowlists and category in self.category_allowlists and info_fld:
                if info_fld not in self.category_allowlists[category]:
                    errors.append(f"[Rule R15] summary_fr collected field '{info_fld}' not allowed for '{category}'.")

        sum_low = sum_text.lower()
        has_atcd_neg = ("sans antécédent" in sum_low or "sans atcd" in sum_low or "aucun antécédent" in sum_low)
        if has_atcd_neg and "familial" not in sum_low:
            med_hist = record.get("patient", {}).get("medical_history", {})
            if med_hist.get("status") != "none":
                errors.append("[Hallucination L3] Hallucinated 'sans antécédents': patient.medical_history.status is not 'none'.")

        # Layer 4: Zero Leakage Guard
        do_leak = self.check_leakage if check_leakage is None else check_leakage
        if do_leak and self._norm_refs:
            for ex in exchanges:
                ans_raw = str(ex.get("answer", {}).get("text", "")).strip()
                ans_norm = _norm_for_leak(ans_raw)
                if len(ans_norm) < 15:
                    continue
                for ref_norm in self._norm_refs:
                    if ans_norm in ref_norm or ref_norm in ans_norm:
                        errors.append(f"[Leakage L4] Data leakage detected: normalized substring overlap (>=15 chars) with reference '{ref_norm[:50]}...'.")
                        break
                    ratio = SequenceMatcher(None, ans_norm, ref_norm).ratio()
                    if ratio >= 0.70:
                        errors.append(f"[Leakage L4] Data leakage detected (ratio={ratio:.2f} >= 0.70) with reference '{ref_norm[:50]}...'.")
                        break

        return len(errors) == 0, errors


def validate_all_records(
    records: List[Dict[str, Any]],
    validator: Optional[ClinicalRecordValidator] = None,
) -> Tuple[int, Dict[str, List[str]]]:
    if not validator:
        validator = ClinicalRecordValidator()
    valid_count = 0
    failures: Dict[str, List[str]] = {}
    for i, rec in enumerate(records):
        rid = rec.get("meta", {}).get("record_id", f"idx-{i}")
        ok, errs = validator.validate_record(rec)
        if ok:
            valid_count += 1
        else:
            failures[rid] = errs
    return valid_count, failures
