"""
EL HAL - Gemma prompt kit, shared by Notebook 1 (original Gemma) and Notebook 2 (fine-tuned Gemma).

Layering (outermost layer last):
  1. Canonical contract prompts from src/contracts.py (TASK1/2/3 system prompts + build_task*_messages).
     They are NOT modified, so the payloads are the same as in gemma4_31b_eval_kaggle_v2_fixed.ipynb.
  2. Output-format specs (SPEC_T1/T2/T3) and worked examples (FEWSHOT), copied VERBATIM from
     gemma4_31b_eval_kaggle_v2_fixed.ipynb (cell "3b"). Same switches: USE_FORMAT_SPEC / USE_FEWSHOT.
  3. Optional Ollama constrained-decoding JSON schemas (USE_STRUCTURED_OUTPUT), copied verbatim.
  4. NEW, separate and optional: the SIAZ controller directive for Task 1 (USE_CONTROLLER_DIRECTIVE).
     In the new architecture SIAZ decides continue/stop/escalate; when SIAZ says "continue" Gemma must
     ask a question and must not close. The directive is appended as a separate block so layers 1-3
     stay byte-identical to the original notebook.

The same kit builds the SFT prompts in Notebook 2, so training and inference prompts are identical.
"""
import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from jsonschema import Draft202012Validator

from src.contracts import (
    build_task1_close_target,
    build_task1_messages,
    build_task1_question_target,
    build_task2_messages,
    build_task2_target,
    build_task3_messages,
    compact_json,
    repair_task2_output as _canonical_repair_task2_output,
)

T1, T2, T3 = "task1_next_question", "task2_turn_extraction", "task3_summary_fr"

# ---------------------------------------------------------------------------------------------
# 2) Output-format specs: verbatim copy of the original Gemma notebook.
# ---------------------------------------------------------------------------------------------
SPEC_T2 = (
    "OUTPUT FORMAT (mandatory). Return ONE JSON object and nothing else: no markdown, no code fences, no commentary.\n"
    "Shape: {\"extracted\":[<item>,...],\"medical_question\":\"<optional>\",\"profile_discrepancies\":[<optional>]}\n"
    "<item> = {\"field\":<one of allowed_fields>,\"response_status\":\"answered\"|\"refused\"|\"skipped\",\"status\":\"reported\"|\"denied\"|\"unknown\"|\"unclear\",\"value\":\"<patient words>\"}\n"
    "Rules:\n"
    "- \"extracted\" is ALWAYS present; use [] when the answer contains no clinical information.\n"
    "- response_status=\"answered\" (the patient gave a response, including a denial or 'I don't know'): ALWAYS include \"status\" and \"value\". "
    "status: reported = symptom/information present; denied = patient says no/none; unknown = patient does not know or remember; unclear = vague or contradictory.\n"
    "- response_status=\"refused\" (patient explicitly declines) or \"skipped\": output ONLY {\"field\":...,\"response_status\":...} with no status and no value.\n"
    "- \"value\" must be copied verbatim from patient_answer (same language and script, no translation, no normalization).\n"
    "- Use only names listed in allowed_fields; at most one item per field (except other_symptom). Label the same words with the most specific field that exists "
    "(e.g. diarrhea rather than stool_changes).\n"
    "- field=\"other_symptom\" also requires \"label\" (short name of the symptom).\n"
    "- Optional keys: \"normalized_value\" (e.g. {\"value\":7,\"unit\":\"/10\"}) and, only for reported diarrhea/constipation/vomit_details, \"details\":\"complete\"|\"partial\".\n"
    "- If the patient asks a medical question (what should I take, is it serious, what do I have...), put it in \"medical_question\" as one short French sentence. Never answer it.\n"
    "- If the answer contradicts patient_profile, add to \"profile_discrepancies\": {\"profile_path\":\"patient.<path>\",\"profile_value\":<value in profile>,\"reported_value\":\"<patient words>\",\"note_fr\":\"<neutral French note>\"}.\n"
    "- Key order: extracted, medical_question, profile_discrepancies."
)

SPEC_T1 = (
    "OUTPUT FORMAT (mandatory). Return ONE JSON object and nothing else: no markdown, no code fences, no commentary. Two possible shapes:\n"
    "(A) next question: {\"action\":\"ask_question\",\"question\":{\"kind\":\"question\"|\"clarification\"|\"follow_up\",\"asks\":\"<field>\",\"text\":\"<the question>\",\"profile_fields_used\":[],\"forwards_question\":false}}\n"
    "(B) closing: {\"action\":\"close\",\"closing\":{\"type\":\"completed\"|\"escalated\"|\"incomplete\"|\"abandoned\",\"text\":\"<closing message>\"}}\n"
    "    escalated also needs \"escalation_reason\" (French); incomplete also needs \"incomplete_reason\" (patient_discontinued|patient_refused|off_topic|technical_issue|time_limit|other).\n"
    "Rules:\n"
    "- Ask exactly ONE short question (a single question mark), written in the patient's language and script (see language_style). Never answer a medical question, never diagnose, never reassure.\n"
    "- \"asks\" must be one of ALLOWED_FIELDS (listed below) and, for kind=question, a field that is NOT already in collected_fields. "
    "Pick the most relevant missing field from the patient's previous answers; missing_priority_fields is an unordered pool, not a sequence.\n"
    "- kind=clarification for fields in needs_clarification; kind=follow_up for fields in needs_follow_up; otherwise kind=question.\n"
    "- If pending_medical_question is not null, set forwards_question=true and say in one short sentence that the question was passed to the doctor, then continue.\n"
    "- profile_fields_used lists profile paths the question relies on (e.g. \"patient.medications.items[0]\"), otherwise [].\n"
    "- Close with type=completed only when no priority field is missing and nothing needs clarification; close with type=escalated if the patient reported an emergency warning sign.\n"
    "- Key order: kind, asks, text, profile_fields_used, forwards_question."
)

SPEC_T3 = (
    "OUTPUT FORMAT (mandatory). Return ONE JSON object with exactly these 8 keys, in this order, and nothing else: no markdown, no code fences, no commentary.\n"
    "{\"conversation_status\":\"completed\"|\"escalated\"|\"incomplete\"|\"abandoned\" (must equal closing.type),\"text\":\"<French summary>\","
    "\"collected_information\":[{\"field\":...,\"response_status\":\"answered\",\"status\":\"reported\"|\"denied\"|\"unknown\"|\"unclear\",\"original_answer\":\"<patient's original words>\",\"summary\":\"<French>\"}],"
    "\"unanswered_fields\":[\"<field>\"],\"refused_information\":[{\"field\":...,\"note\":\"<French>\"}],\"skipped_information\":[{\"field\":...,\"note\":\"<French>\"}],"
    "\"medical_questions_forwarded\":[\"<French question>\"],\"profile_discrepancies\":[{\"profile_path\":...,\"profile_value\":...,\"reported_value\":...,\"note_fr\":...}]}\n"
    "Rules:\n"
    "- One collected_information entry per field found in the exchanges' extracted items, using the final resolved state of that field. Fields that were refused or skipped go only in refused_information / skipped_information.\n"
    "- \"original_answer\" keeps the patient's original wording; \"summary\" and \"text\" are French only (zero Arabic characters). For field=other_symptom add \"label\" (French).\n"
    "- Every list key is always present; use [] when empty. unanswered_fields = relevant fields of the category that were never collected.\n"
    "- Copy medical questions asked by the patient (already in French in the exchanges) into medical_questions_forwarded; never answer them. Never invent 'sans antécédents' unless the absence was confirmed."
)

SPECS = {T1: SPEC_T1, T2: SPEC_T2, T3: SPEC_T3}

# ---------------------------------------------------------------------------------------------
# 4) NEW: SIAZ controller directive (separate block, Task 1 only, switchable).
# ---------------------------------------------------------------------------------------------
CONTROLLER_DIRECTIVE_TEMPLATE = (
    "CONTROLLER DECISION (binding, made by the SIAZ conversation controller and the safety rules): CONTINUE.\n"
    "- The decision to continue, stop or escalate is NOT yours in this turn: return shape (A) action=ask_question. Never return action=close.\n"
    "- Required kind: {kind}.\n"
    "- Choose \"asks\" yourself, preferably from this legal candidate pool computed by the rules (unordered, not a sequence): {pool}.\n"
    "- forwards_question must be {fwd}."
)


def controller_directive(kind: str, candidate_pool: List[str], forwards_question: bool) -> str:
    pool = ", ".join(candidate_pool) if candidate_pool else "(empty: pick the most relevant missing allowed field)"
    return CONTROLLER_DIRECTIVE_TEMPLATE.format(kind=kind, pool=pool, fwd="true" if forwards_question else "false")


def _task_of(messages: List[Dict[str, str]]) -> Tuple[Optional[str], Dict[str, Any]]:
    try:
        p = json.loads(messages[-1]["content"])
        return p.get("task"), p
    except Exception:
        return None, {}


class GemmaPromptKit:
    """Builds the exact Gemma requests (messages + optional Ollama format schema) for both notebooks."""

    def __init__(
        self,
        router,
        schema_json: Dict[str, Any],
        use_format_spec: bool = True,
        use_fewshot: bool = True,
        use_structured_output: bool = False,
        use_controller_directive: bool = True,
    ):
        self.router = router
        self.schema_json = schema_json
        self.use_format_spec = use_format_spec
        self.use_fewshot = use_fewshot
        self.use_structured_output = use_structured_output
        self.use_controller_directive = use_controller_directive
        self.field_enum = list(schema_json["$defs"]["fieldKey"]["enum"])
        self.repair_stats = {"coerced_fields": 0, "dropped_items": 0, "bad_extracted": 0, "exceptions": 0}
        self._fmt_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.fewshot = self._build_fewshot_and_validate()

    # ------------------------------------------------------------------ labels
    @property
    def prompt_tag(self) -> str:
        tag = "schema+examples prompt" if (self.use_format_spec or self.use_fewshot) else "original prompt"
        if self.use_structured_output:
            tag += " + constrained JSON"
        if self.use_controller_directive:
            tag += " + SIAZ directive"
        return tag

    # ------------------------------------------------------------------ few-shot (verbatim from the original notebook)
    def _build_fewshot_and_validate(self) -> Dict[str, List[Dict[str, str]]]:
        router = self.router

        def _ext(field, status, value):
            return {"field": field, "response_status": "answered", "status": status, "value": value}

        def _ex(n, asks, qtext, atext, extracted, kind="question"):
            return {"n": n,
                    "question": {"asks": asks, "kind": kind, "text": qtext, "forwards_question": False},
                    "answer": {"text": atext, "extracted": extracted}}

        def _assistant(obj):
            return {"role": "assistant", "content": compact_json(obj)}

        fs: Dict[str, List[Dict[str, str]]] = {T1: [], T2: [], T3: []}
        t2_examples = [
            ("general_medicine",
             {"asks": "onset_duration", "kind": "question", "text": "Men imta bdat had l mochkil?", "forwards_question": False},
             "bdat men tlata iyam w kol nhar tzid. 3andi skhana f lil",
             {"extracted": [_ext("onset_duration", "reported", "men tlata iyam"),
                            _ext("progression", "reported", "kol nhar tzid"),
                            _ext("fever", "reported", "3andi skhana f lil")]}),
            ("neurology",
             {"asks": "weakness_or_numbness", "kind": "question", "text": "Wach 3andek da3f wela tmenmin f yeddek wela rejlek?", "forwards_question": False},
             "La, mafiyach waloo. Wach hadi khatira ya doctor?",
             {"extracted": [_ext("weakness_or_numbness", "denied", "La, mafiyach waloo")],
              "medical_question": "Le patient demande si son état est grave."}),
        ]
        for cat, q, ans, ans_obj in t2_examples:
            for it in ans_obj["extracted"]:
                assert it["value"] in ans, "example value must be verbatim"
                assert it["field"] in router.get_allowed_fields(cat), f"{it['field']} not allowed for {cat}"
            m = build_task2_messages(cat, router.get_allowed_fields(cat), q, ans, patient_profile=None)
            fs[T2] += [m[1], _assistant(build_task2_target(ans_obj))]

        prof = {"patient_id": "P-900", "full_name": "Amina B.", "age": 34, "sex": "female"}
        h1 = [_ex(1, "chief_complaint", "Ahlan Amina, chnou li jabek lel tabib lyoum?", "3andi wja3 f ras men sbah",
                  [_ext("chief_complaint", "reported", "wja3 f ras men sbah")])]
        ds1 = router.compute_dialogue_state("neurology", h1, patient_profile=prof)
        q1 = {"kind": "question", "asks": "severity", "text": "Chhal chedid had l wja3, men 0 l 10?", "profile_fields_used": [], "forwards_question": False}
        fs[T1] += [build_task1_messages("neurology", "darja", prof, ds1, h1)[1], _assistant(build_task1_question_target(q1))]

        h2 = h1 + [_ex(2, "red_flags", "Wach 3andek chi 3alama khatira, kima da3f wela mochkil f lkalam?", "iyeh, wjhi t7rrek men jiha w ma 9drtch nahder mlih",
                       [_ext("red_flags", "reported", "wjhi t7rrek men jiha w ma 9drtch nahder mlih")])]
        ds2 = router.compute_dialogue_state("neurology", h2, patient_profile=prof)
        c2 = {"type": "escalated", "text": "Chokran Amina. Hadi 3alama mohimma, rah n3ytou l tabib fi l7in bach ychouf 7altek.",
              "escalation_reason": "Déviation faciale et difficulté soudaine à parler rapportées par la patiente."}
        fs[T1] += [build_task1_messages("neurology", "darja", prof, ds2, h2)[1], _assistant(build_task1_close_target(c2))]

        ex3 = [
            _ex(1, "chief_complaint", "Chnou li jabek lyoum?", "3andi 7ekka kbira f yeddi men semana",
                [_ext("chief_complaint", "reported", "7ekka kbira f yeddi men semana")]),
            _ex(2, "treatments_taken", "Chhal men dwa khditi?", "La, ma khditch walou. Wach lazem nroh l'urgence?",
                [_ext("treatments_taken", "denied", "La, ma khditch walou")]),
        ]
        ex3[1]["answer"]["medical_question"] = "Le patient demande s'il doit aller aux urgences."
        cl3 = {"type": "completed", "text": "Chokran, 3ayyatna l tabib 3la souâlek w ghadi yjaweb 3lih.", "forwards_question": True}
        sum3 = {
            "conversation_status": "completed",
            "text": "Patiente de 34 ans consultant en dermatologie pour des démangeaisons importantes de la main depuis une semaine. Aucun traitement pris. Elle demande si elle doit aller aux urgences ; la question est transmise au médecin.",
            "collected_information": [
                {"field": "chief_complaint", "response_status": "answered", "status": "reported",
                 "original_answer": "7ekka kbira f yeddi men semana", "summary": "Démangeaisons importantes de la main depuis une semaine."},
                {"field": "treatments_taken", "response_status": "answered", "status": "denied",
                 "original_answer": "La, ma khditch walou", "summary": "Aucun traitement pris."},
            ],
            "unanswered_fields": ["skin_rash"],
            "refused_information": [],
            "skipped_information": [],
            "medical_questions_forwarded": ["Le patient demande s'il doit aller aux urgences."],
            "profile_discrepancies": [],
        }
        fs[T3] += [build_task3_messages("dermatology", prof, cl3, ex3)[1], _assistant(sum3)]

        # Self-check against the REAL patient_record_schema.json (same assertions as the original notebook)
        defs = self.schema_json["$defs"]

        def _val(sub_schema, obj, what):
            errs = list(Draft202012Validator({**sub_schema, "$defs": defs}).iter_errors(obj))
            assert not errs, f"example invalid ({what}): {errs[0].message}"

        for cat, q, ans, ans_obj in t2_examples:
            for it in ans_obj["extracted"]:
                _val({"$ref": "#/$defs/extractedItem"}, it, "task2 item")
        _val({"$ref": "#/$defs/question"}, q1, "task1 question")
        _val({"$ref": "#/$defs/closing"}, c2, "task1 closing")
        _val(self.schema_json["properties"]["summary_fr"], sum3, "task3 summary_fr")
        for cat, q, ans, ans_obj in t2_examples:
            assert not list(Draft202012Validator(self._fmt_t2(cat)).iter_errors(build_task2_target(ans_obj)))
        assert not list(Draft202012Validator(self._fmt_t1("neurology")).iter_errors(build_task1_question_target(q1)))
        assert not list(Draft202012Validator(self._fmt_t1("neurology")).iter_errors(build_task1_close_target(c2)))
        assert not list(Draft202012Validator(self._fmt_t3()).iter_errors(sum3))
        return fs

    # ------------------------------------------------------------------ 3) constrained-decoding schemas (verbatim)
    _S = {"type": "string"}
    _SCALAR = [{"type": "string"}, {"type": "number"}, {"type": "boolean"}]
    _STATUS = ["reported", "denied", "unknown", "unclear"]
    _RESP = ["answered", "refused", "skipped"]

    def _nv(self):
        return {"anyOf": self._SCALAR + [{"type": "object", "properties": {"value": {"anyOf": self._SCALAR}, "unit": self._S, "code": self._S, "system": self._S, "label": self._S},
                                          "required": ["value"], "additionalProperties": False}]}

    def _disc(self):
        return {"type": "object", "properties": {"profile_path": self._S, "profile_value": {}, "reported_value": self._S, "note_fr": self._S},
                "required": ["profile_path", "profile_value", "reported_value", "note_fr"], "additionalProperties": False}

    def _fmt_t2(self, cat):
        item = {"type": "object", "properties": {
            "field": {"enum": self.router.get_allowed_fields(cat)}, "response_status": {"enum": self._RESP}, "status": {"enum": self._STATUS},
            "value": self._S, "normalized_value": self._nv(), "label": self._S, "details": {"enum": ["complete", "partial"]}},
            "required": ["field", "response_status"], "additionalProperties": False}
        return {"type": "object", "properties": {"extracted": {"type": "array", "items": item}, "medical_question": self._S,
                                                 "profile_discrepancies": {"type": "array", "items": self._disc()}},
                "required": ["extracted"], "additionalProperties": False}

    def _fmt_t1(self, cat):
        q = {"type": "object", "properties": {"kind": {"enum": ["question", "clarification", "follow_up"]},
                                              "asks": {"enum": self.router.get_allowed_fields(cat)}, "text": self._S,
                                              "profile_fields_used": {"type": "array", "items": self._S}, "forwards_question": {"type": "boolean"}},
             "required": ["kind", "asks", "text", "profile_fields_used"], "additionalProperties": False}
        c = {"type": "object", "properties": {"type": {"enum": ["completed", "escalated", "incomplete", "abandoned"]}, "text": self._S,
                                              "escalation_reason": self._S,
                                              "incomplete_reason": {"enum": ["patient_discontinued", "patient_refused", "off_topic", "technical_issue", "time_limit", "other"]},
                                              "forwards_question": {"type": "boolean"}},
             "required": ["type", "text"], "additionalProperties": False}
        return {"type": "object", "properties": {"action": {"enum": ["ask_question", "close"]}, "question": q, "closing": c},
                "required": ["action"], "additionalProperties": False}

    def _fmt_t3(self):
        info = {"type": "object", "properties": {"field": {"enum": self.field_enum}, "label": self._S, "response_status": {"enum": self._RESP}, "status": {"enum": self._STATUS},
                                                 "original_answer": self._S, "normalized_value": self._nv(), "summary": self._S},
                "required": ["field", "response_status"], "additionalProperties": False}
        note = {"type": "object", "properties": {"field": {"enum": self.field_enum}, "label": self._S, "note": self._S}, "required": ["field"], "additionalProperties": False}
        return {"type": "object", "properties": {
            "conversation_status": {"enum": ["completed", "escalated", "incomplete", "abandoned"]}, "text": self._S,
            "collected_information": {"type": "array", "items": info}, "unanswered_fields": {"type": "array", "items": self._S},
            "refused_information": {"type": "array", "items": note}, "skipped_information": {"type": "array", "items": note},
            "medical_questions_forwarded": {"type": "array", "items": self._S}, "profile_discrepancies": {"type": "array", "items": self._disc()}},
            "required": ["conversation_status", "text", "collected_information", "unanswered_fields", "refused_information",
                         "skipped_information", "medical_questions_forwarded", "profile_discrepancies"], "additionalProperties": False}

    def format_schema_for(self, task: str, cat: str) -> Dict[str, Any]:
        key = (task, "" if task == T3 else cat)
        if key not in self._fmt_cache:
            self._fmt_cache[key] = {T1: lambda: self._fmt_t1(cat), T2: lambda: self._fmt_t2(cat), T3: self._fmt_t3}[task]()
        return self._fmt_cache[key]

    # ------------------------------------------------------------------ canonical messages
    def task1_messages(self, category, language_style, profile, dialogue_state, history,
                       directive: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
        """Canonical Task 1 messages. `directive` = {"kind","candidate_pool","forwards_question"} from SIAZ/rules."""
        msgs = build_task1_messages(category, language_style, profile or {}, dialogue_state, history)
        if directive is not None:
            msgs[0] = dict(msgs[0])
            msgs[0]["_controller"] = directive  # private marker consumed by prepare(); stripped before sending
        return msgs

    def task2_messages(self, category, question_obj, answer_text, profile):
        return build_task2_messages(category, self.router.get_allowed_fields(category), question_obj, answer_text, patient_profile=profile)

    def task3_messages(self, category, profile, closing, exchanges):
        return build_task3_messages(category, profile or {}, closing, exchanges)

    # ------------------------------------------------------------------ request-time preparation
    def prepare(self, messages: List[Dict[str, str]]) -> Tuple[List[Dict[str, str]], Optional[Dict[str, Any]]]:
        """Returns (messages_for_gemma, json_schema_or_None). The input list is never mutated."""
        task, payload = _task_of(messages)
        msgs = copy.deepcopy(messages)
        ctrl = msgs[0].pop("_controller", None) if msgs and msgs[0].get("role") == "system" else None
        cat = str(payload.get("category", "general_medicine")).lower()
        if self.use_format_spec and task in SPECS and msgs and msgs[0]["role"] == "system":
            extra = SPECS[task]
            if task == T1:
                extra += "\nALLOWED_FIELDS for category " + cat + ": " + ", ".join(self.router.get_allowed_fields(cat))
            msgs[0]["content"] = msgs[0]["content"] + "\n\n" + extra
        if self.use_controller_directive and task == T1 and ctrl is not None:
            msgs[0]["content"] = msgs[0]["content"] + "\n\n" + controller_directive(
                ctrl.get("kind", "question"), ctrl.get("candidate_pool", []), bool(ctrl.get("forwards_question", False)))
        if self.use_fewshot and task in self.fewshot:
            msgs = msgs[:1] + copy.deepcopy(self.fewshot[task]) + msgs[1:]
        fmt = self.format_schema_for(task, cat) if (self.use_structured_output and task in SPECS) else None
        return msgs, fmt

    # ------------------------------------------------------------------ crash-proof Task 2 repair (verbatim logic)
    @staticmethod
    def _coerce_field_name(fld):
        if isinstance(fld, dict):
            for k in ("name", "field", "id", "key", "value"):
                v = fld.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
            return None
        if isinstance(fld, list):
            for v in fld:
                if isinstance(v, str) and v.strip():
                    return v.strip()
            return None
        return fld

    def _sanitize_task2_obj(self, obj):
        if not isinstance(obj, dict):
            return obj
        out = dict(obj)
        items = out.get("extracted", [])
        if not isinstance(items, list):
            self.repair_stats["bad_extracted"] += 1
            out["extracted"] = []
            return out
        clean = []
        for it in items:
            if isinstance(it, dict) and isinstance(it.get("field"), (dict, list)):
                fixed = self._coerce_field_name(it["field"])
                if fixed is None:
                    self.repair_stats["dropped_items"] += 1
                    continue
                it = {**it, "field": fixed}
                self.repair_stats["coerced_fields"] += 1
            clean.append(it)
        out["extracted"] = clean
        return out

    def safe_repair_task2_output(self, raw_obj, allowed_fields, patient_answer, field_groups=None):
        try:
            return _canonical_repair_task2_output(self._sanitize_task2_obj(raw_obj), allowed_fields, patient_answer, field_groups)
        except Exception as e:  # noqa: BLE001 - logged and counted, never silent
            self.repair_stats["exceptions"] += 1
            print(f"[repair] fallback to empty extraction: {type(e).__name__}: {e}")
            return {"extracted": []}
