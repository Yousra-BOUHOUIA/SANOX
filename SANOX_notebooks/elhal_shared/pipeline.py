"""
EL HAL - Shared hybrid pre-consultation pipeline (used unchanged by Notebook 1 and Notebook 2).

Responsibilities (strict):
  Rules (configs/clinical_interview_config.json via ClinicalSystem1Router) - independent safety layer:
      lexical red-flag screen, red_flags reported in the record, quit intent, refusal streak, turn cap.
  SIAZ (DziriBERT, SiazDecisionEngine)  - continue / stop / escalate, patient-turn triage, emergency risk.
      SIAZ NEVER selects the next slot: on CONTINUE it only hands Gemma the kind + the rule-computed legal pool.
  Gemma                                  - next-slot selection + question generation (Task 1),
                                           structured extraction (Task 2), French summary (Task 3).

Turn loop:  rules -> SIAZ -> (stop/escalate | Gemma asks) -> patient answers -> Gemma extracts -> update -> repeat.
At the end: final record + French report rendered by report_generator.py / report_template_fr.md.j2.

This module never reads split membership from meta.split; files define the splits.
"""
import copy
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------------------------
# Data-access guard (user restrictions). Any path touching these patterns is refused.
# ---------------------------------------------------------------------------------------------
FORBIDDEN_PATH_PATTERNS = (
    "siaz_v41_train_with_slots.legacy.jsonl",
    "siaz_v41_val_with_slots.legacy.jsonl",
    ".legacy.jsonl",
    "el_hal_eval_test_datasets",
    "_siaz_unpacked",
    "/.cursor",
    ".cursorignore",
    "__pycache__",
    "/data/raw/",
    "/data/script/",
    "eval_only.ipynb",
    "patch_pure_arabizi",
    "arabizi_answer_banks",
    "rebuild_siaz_noslot",
    "split_patient_dataset",
    # old held-out files used by the previous notebooks; the new methodology evaluates on data/test.json only
    "evaluation_dataset.json",
    "patient_neurology.json",
    "patient_dermatology.json",
    "tier3_clinical_traps.jsonl",
)


def assert_allowed_path(path) -> str:
    p = str(Path(path).as_posix())
    for pat in FORBIDDEN_PATH_PATTERNS:
        if pat in p:
            raise PermissionError(f"Refusing to access restricted path ({pat}): {p}")
    return p


def locate_sanox_root(search_roots: List[str]) -> Path:
    """Finds the SANOX project folder (contains configs/clinical_interview_config.json and src/system1_siaz.py)."""
    for root in search_roots:
        if not os.path.isdir(root):
            continue
        for r, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not any(x in f"{r}/{d}".replace("\\", "/") for x in
                                                  ("el_hal_eval_test_datasets", "_siaz_unpacked", ".cursor", "__pycache__", "/data/raw", ".git"))]
            if "clinical_interview_config.json" in files and Path(r).name == "configs":
                cand = Path(r).parent
                if (cand / "src" / "system1_siaz.py").exists() and (cand / "data" / "test.json").exists():
                    return cand.resolve()
    raise FileNotFoundError("SANOX folder not found: it must contain configs/, src/, scripts/, data/{train,validation,test}.json")


def load_split(root: Path, split: str) -> List[Dict[str, Any]]:
    """Loads data/<split>.json. Membership = the file; meta.split is ignored (stale per the data owner)."""
    path = Path(root) / "data" / f"{split}.json"
    assert_allowed_path(path)
    obj = json.loads(path.read_text(encoding="utf-8"))
    recs = obj["records"] if isinstance(obj, dict) else obj
    return recs


def split_audit(splits: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Overlap checks by record_id / patient_id / exact answer text, plus how stale meta.split is (reported, never used)."""
    out: Dict[str, Any] = {"sizes": {k: len(v) for k, v in splits.items()}}
    ids = {k: ({r["meta"]["record_id"] for r in v}, {r["patient"]["patient_id"] for r in v}) for k, v in splits.items()}
    names = list(splits)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            out[f"record_overlap_{a}_{b}"] = len(ids[a][0] & ids[b][0])
            out[f"patient_overlap_{a}_{b}"] = len(ids[a][1] & ids[b][1])
    out["meta_split_disagreeing_with_file"] = {
        k: sum(1 for r in v if (r.get("meta") or {}).get("split") != k) for k, v in splits.items()
    }
    return out


def norm_text(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"[ً-ٟـ]", "", s)
    s = re.sub(r"[أإآ]", "ا", s)
    s = s.replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"[^0-9a-z؀-ۿ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def text_leakage_check(eval_records: List[Dict[str, Any]], train_texts: List[str], min_len: int = 25) -> Dict[str, Any]:
    """Counts evaluation patient answers (>= min_len normalised chars) that appear verbatim inside training texts."""
    blob = "\n".join(norm_text(t) for t in train_texts)
    checked, hits, examples = 0, 0, []
    for r in eval_records:
        for ex in r["conversation"]["exchanges"]:
            a = norm_text(ex["answer"].get("text", ""))
            if len(a) < min_len:
                continue
            checked += 1
            if a in blob:
                hits += 1
                if len(examples) < 5:
                    examples.append(ex["answer"]["text"][:120])
    return {"answers_checked": checked, "verbatim_hits": hits, "hit_rate_pct": round(100.0 * hits / max(checked, 1), 2), "examples": examples}


def leaked_record_ids(eval_records: List[Dict[str, Any]], train_texts: List[str], min_len: int = 25) -> set:
    """record_ids of evaluation records having at least one answer (>= min_len normalised chars) verbatim in train_texts."""
    blob = "\n".join(norm_text(t) for t in train_texts)
    out = set()
    for r in eval_records:
        for ex in r["conversation"]["exchanges"]:
            a = norm_text(ex["answer"].get("text", ""))
            if len(a) >= min_len and a in blob:
                out.add(r["meta"]["record_id"])
                break
    return out


def stratified_subset(records: List[Dict[str, Any]], per_category: Optional[int], seed: int = 42) -> List[Dict[str, Any]]:
    """Deterministic per-category subset (None = all records). Sorted by record_id before sampling."""
    if per_category is None:
        return list(records)
    by_cat: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in sorted(records, key=lambda x: x["meta"]["record_id"]):
        by_cat[r["category"]].append(r)
    rng = random.Random(seed)
    out = []
    for cat in sorted(by_cat):
        lst = by_cat[cat][:]
        rng.shuffle(lst)
        out.extend(lst[:per_category])
    return out


def language_style_of(record: Dict[str, Any]) -> str:
    return (record.get("conversation") or {}).get("language", "darja")


# ---------------------------------------------------------------------------------------------
# Rules layer (independent of SIAZ)
# ---------------------------------------------------------------------------------------------
class RulesLayer:
    """Deterministic safety rules from configs/clinical_interview_config.json (x-red-flag-policy) + router lexicons."""

    def __init__(self, router, max_turns: int = 25):
        from src.siaz_dataset import _compute_refused_streak, detect_quit_intent
        self.router = router
        self.max_turns = max_turns
        self._quit = detect_quit_intent
        self._streak = _compute_refused_streak

    def check(self, category: str, exchanges: List[Dict[str, Any]], dialogue_state: Dict[str, Any]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        last_ans = str(((exchanges[-1] if exchanges else {}).get("answer") or {}).get("text", "") or "")
        rf = self.router.screen_red_flags_fast(last_ans)
        out = {"stop": None, "reason": None, "matched": [], "rule": None}
        if dialogue_state.get("red_flag_reported") or rf["is_red_flag"]:
            out.update(stop="STOP_ESCALATED", rule="red_flag",
                       matched=rf["matched_phrases"],
                       reason=("Signe d'alerte rapporté : " + ", ".join(rf["matched_phrases"]) + ".") if rf["matched_phrases"]
                       else "Signe d'alerte rapporté par le patient (red_flags).")
        elif exchanges and last_ans.strip() in ("", NO_RESPONSE_MARKER):
            out.update(stop="STOP_ABANDONED", rule="no_response", reason=None)
        elif exchanges and self._quit(last_ans):
            out.update(stop="STOP_INCOMPLETE", rule="quit_intent", reason="patient_discontinued")
        elif self._streak(exchanges) >= 2:
            out.update(stop="STOP_INCOMPLETE", rule="refusal_streak", reason="patient_refused")
        elif len(exchanges) >= self.max_turns:
            out.update(stop="STOP_INCOMPLETE", rule="turn_cap", reason="time_limit")
        out["latency_ms"] = (time.perf_counter() - t0) * 1000.0
        return out


def continue_directive(router, category: str, d_state: Dict[str, Any]) -> Dict[str, Any]:
    """Kind + legal candidate pool handed to Gemma on CONTINUE (same formula as SiazDecisionEngine's continue path)."""
    allowed = set(router.get_allowed_fields(category))
    clar, fup = list(d_state.get("needs_clarification", [])), list(d_state.get("needs_follow_up", []))
    pool = [f for f in clar + fup + list(d_state.get("missing_priority_pool", [])) + list(d_state.get("triggered_optional_fields", [])) if f in allowed]
    seen, dedup = set(), []
    for f in pool:
        if f not in seen:
            seen.add(f)
            dedup.append(f)
    return {"kind": "clarification" if clar else ("follow_up" if fup else "question"),
            "candidate_pool": dedup,
            "forwards_question": bool(d_state.get("pending_medical_question"))}


# ---------------------------------------------------------------------------------------------
# Controller: Rules -> SIAZ
# ---------------------------------------------------------------------------------------------
class ConversationController:
    """grey_zone_policy: 'flag' (continue, raise a clinician alert) or 'escalate' (conservative escalation)."""

    def __init__(self, router, siaz_engine, rules: RulesLayer, grey_zone_policy: str = "flag"):
        from src.system1_siaz import build_schema_valid_closing
        self.router = router
        self.engine = siaz_engine
        self.rules = rules
        self.grey_zone_policy = grey_zone_policy
        self._closing = build_schema_valid_closing

    def decide(self, category: str, exchanges: List[Dict[str, Any]], profile: Dict[str, Any], language_style: str) -> Dict[str, Any]:
        d_state = self.router.compute_dialogue_state(category, exchanges, patient_profile=profile)
        name = str((profile or {}).get("full_name", "") or "")
        fwd = bool(d_state.get("pending_medical_question"))
        r = self.rules.check(category, exchanges, d_state)
        if r["stop"]:
            s_type = r["stop"].replace("STOP_", "").lower()
            closing = self._closing(s_type, language_style=language_style, patient_name=name,
                                    escalation_reason=r["reason"] if s_type == "escalated" else None,
                                    incomplete_reason=r["reason"] if s_type == "incomplete" else None,
                                    forwards_question=fwd)
            return {"source": "rules", "rule": r["rule"], "decision": r["stop"], "closing": closing, "directive": None,
                    "d_state": d_state, "siaz": None, "alerts": [], "rules_ms": r["latency_ms"], "siaz_ms": 0.0}
        step = self.engine.predict_conversation_step(category, d_state, exchanges, patient_profile=profile, language_style=language_style)
        alerts = []
        if step.get("emergency_band") == "verify_grey_zone":
            alerts.append(f"Risque d'urgence intermédiaire détecté par SIAZ (p={step.get('emergency_prob')}) : à vérifier par un clinicien.")
            if self.grey_zone_policy == "escalate":
                closing = self._closing("escalated", language_style=language_style, patient_name=name,
                                        escalation_reason="Risque d'urgence intermédiaire détecté (zone grise SIAZ) : évaluation humaine immédiate.",
                                        forwards_question=fwd)
                return {"source": "siaz_grey_zone", "rule": None, "decision": "STOP_ESCALATED", "closing": closing, "directive": None,
                        "d_state": d_state, "siaz": step, "alerts": alerts, "rules_ms": r["latency_ms"], "siaz_ms": step["latency_ms"]}
        if step["stop_decision"].startswith("STOP_"):
            return {"source": "siaz", "rule": step.get("safety_override"), "decision": step["stop_decision"],
                    "closing": step["task1_action"]["closing"], "directive": None, "d_state": d_state, "siaz": step,
                    "alerts": alerts, "rules_ms": r["latency_ms"], "siaz_ms": step["latency_ms"]}
        act = step["task1_action"]
        assert act.get("delegate_slot_selection_to") == "gemma" and step.get("selected_field") is None, "SIAZ must not select slots"
        directive = {"kind": act["kind"], "candidate_pool": act["candidate_pool"], "forwards_question": bool(act.get("forwards_question"))}
        return {"source": "siaz", "rule": None, "decision": step["stop_decision"], "closing": None, "directive": directive,
                "d_state": d_state, "siaz": step, "alerts": alerts, "rules_ms": r["latency_ms"], "siaz_ms": step["latency_ms"]}


# ---------------------------------------------------------------------------------------------
# Replay patient simulator (evaluation only)
# ---------------------------------------------------------------------------------------------
NO_RESPONSE_MARKER = "(pas de réponse)"
UNKNOWN_REPLY = {"darja": "منعرفش", "mixed": "je sais pas", "french": "je ne sais pas", "arabic_msa": "لا أعرف"}


def _is_latin(text: str) -> bool:
    ar = len(re.findall(r"[؀-ۿ]", text or ""))
    la = len(re.findall(r"[A-Za-z]", text or ""))
    return la > ar


class ReplayPatient:
    """
    Answers Gemma's questions with the gold record's own answers (no new patient text is invented):
      * question.asks == a gold exchange's asks (or a field extracted in it) -> that exchange's verbatim answer;
      * time-anchored events: for escalated / incomplete / abandoned gold records the final gold exchange (the one
        that triggered the closing) is released at its gold turn index, whatever was asked, because patients
        volunteer emergencies / leave regardless of the question;
      * nothing matching -> a short "I don't know" in the record's script (only synthetic text, documented);
      * abandoned gold records -> empty answer after the gold length (no response).
    """

    def __init__(self, record: Dict[str, Any]):
        self.rec = record
        self.ex = record["conversation"]["exchanges"]
        self.closing_type = (record["conversation"].get("closing") or {}).get("type", "completed")
        self.used: set = set()
        lang = language_style_of(record)
        latin = sum(_is_latin(e["answer"]["text"]) for e in self.ex) > len(self.ex) / 2
        self.unknown = "ma na3rafch" if (lang == "darja" and latin) else UNKNOWN_REPLY.get(lang, "منعرفش")
        self.event_idx = len(self.ex) - 1 if self.closing_type in ("escalated", "incomplete", "abandoned") and self.ex else None
        self.stats = Counter()

    def answer(self, question: Dict[str, Any], turn_idx: int) -> Tuple[str, Optional[int]]:
        if self.event_idx is not None and turn_idx >= self.event_idx and self.event_idx not in self.used:
            self.used.add(self.event_idx)
            self.stats["event_released"] += 1
            return self.ex[self.event_idx]["answer"]["text"], self.event_idx
        if self.closing_type == "abandoned" and self.event_idx in self.used:
            self.stats["no_response"] += 1
            return "", None
        asks = question.get("asks")
        for i, e in enumerate(self.ex):
            if i in self.used or i == self.event_idx:
                continue
            if e["question"].get("asks") == asks:
                self.used.add(i)
                self.stats["matched_asks"] += 1
                return e["answer"]["text"], i
        for i, e in enumerate(self.ex):
            if i in self.used or i == self.event_idx:
                continue
            if any(it.get("field") == asks for it in e["answer"].get("extracted", [])):
                self.used.add(i)
                self.stats["matched_extracted_field"] += 1
                return e["answer"]["text"], i
        self.stats["unknown_reply"] += 1
        return self.unknown, None


# ---------------------------------------------------------------------------------------------
# Gemma task runners (single calls, used by the live loop)
# ---------------------------------------------------------------------------------------------
def parse_task1(raw: str, allowed: List[str]):
    from src.contracts import extract_json_block, repair_task1_output
    parsed, strict_ok, _ = extract_json_block(raw)
    rep = repair_task1_output(parsed, allowed) if isinstance(parsed, dict) else None
    return parsed, bool(strict_ok), rep


def parse_task2(raw: str, kit, allowed: List[str], answer_text: str, field_groups):
    from src.contracts import extract_json_block
    parsed, strict_ok, _ = extract_json_block(raw)
    rep = kit.safe_repair_task2_output(parsed, allowed, answer_text, field_groups) if isinstance(parsed, dict) else {"extracted": []}
    return parsed, bool(strict_ok), rep


def parse_task3(raw: str, closing_type: str):
    from src.contracts import extract_json_block, repair_task3_output
    parsed, strict_ok, _ = extract_json_block(raw)
    rep = repair_task3_output(parsed, closing_type=closing_type) if isinstance(parsed, dict) else None
    return parsed, bool(strict_ok), rep


def answer_object(text: str, rep: Dict[str, Any]) -> Dict[str, Any]:
    a: Dict[str, Any] = {"text": text if text else NO_RESPONSE_MARKER, "extracted": rep.get("extracted", [])}
    if isinstance(rep.get("medical_question"), str) and rep["medical_question"].strip():
        a["medical_question"] = rep["medical_question"].strip()
    if isinstance(rep.get("profile_discrepancies"), list) and rep["profile_discrepancies"]:
        a["profile_discrepancies"] = rep["profile_discrepancies"]
    return a


# ---------------------------------------------------------------------------------------------
# Live consultation loop
# ---------------------------------------------------------------------------------------------
def run_consultation(record: Dict[str, Any], controller: ConversationController, backend, kit, router,
                     max_turns: int = 25, t1_tokens: int = 192, t2_tokens: int = 256, t3_tokens: int = 1024) -> Dict[str, Any]:
    """
    Simulates one pre-consultation for `record` (patient profile + replayed answers) and returns
    the produced record, the per-turn trace and timing. The gold conversation is only used by ReplayPatient.
    """
    cat = record["category"]
    profile = copy.deepcopy(record.get("patient") or {})
    lang = language_style_of(record)
    allowed = router.get_allowed_fields(cat)
    patient = ReplayPatient(record)
    exchanges: List[Dict[str, Any]] = []
    trace: List[Dict[str, Any]] = []
    alerts: List[str] = []
    gemma_ms, gemma_calls, t_start = 0.0, 0, time.perf_counter()
    closing, stop_source, stop_rule, failure = None, None, None, None

    for turn in range(max_turns + 1):
        dec = controller.decide(cat, exchanges, profile, lang)
        alerts.extend(dec["alerts"])
        row = {"turn": turn, "controller_source": dec["source"], "decision": dec["decision"], "rule": dec["rule"],
               "rules_ms": dec["rules_ms"], "siaz_ms": dec["siaz_ms"],
               "emergency_band": (dec["siaz"] or {}).get("emergency_band"), "emergency_prob": (dec["siaz"] or {}).get("emergency_prob")}
        if dec["closing"] is not None:
            closing, stop_source, stop_rule = dec["closing"], dec["source"], dec["rule"]
            trace.append(row)
            break
        # ---- Gemma Task 1: next slot + question (SIAZ only gave kind + legal pool)
        msgs = kit.task1_messages(cat, lang, profile, dec["d_state"], exchanges, directive=dec["directive"])
        (raw1,), (ms1,) = backend.generate([msgs], max_new_tokens=t1_tokens, desc="t1")
        gemma_ms += ms1
        gemma_calls += 1
        parsed1, strict1, rep1 = parse_task1(raw1, allowed)
        q = (rep1 or {}).get("question") or {}
        row.update({"t1_json": isinstance(parsed1, dict), "t1_strict": strict1, "t1_action": (rep1 or {}).get("action"),
                    "asks": q.get("asks"), "asks_allowed": q.get("asks") in allowed,
                    "asks_in_pool": q.get("asks") in dec["directive"]["candidate_pool"], "kind": q.get("kind"),
                    "directive_kind": dec["directive"]["kind"], "q_text": q.get("text", "")})
        if not isinstance(parsed1, dict) or (rep1 or {}).get("action") != "ask_question" or not q.get("text"):
            failure = "task1_invalid_or_closed_against_directive"
            closing = controller._closing("incomplete", language_style=lang, patient_name=str(profile.get("full_name", "") or ""),
                                          incomplete_reason="technical_issue", forwards_question=dec["directive"]["forwards_question"])
            stop_source, stop_rule = "gemma_failure", failure
            trace.append(row)
            break
        question = {"text": q["text"], "asks": q.get("asks"), "kind": q.get("kind", "question"),
                    "profile_fields_used": q.get("profile_fields_used", [])}
        if q.get("forwards_question"):
            question["forwards_question"] = True
        # ---- patient answers (replay)
        ans_text, gold_idx = patient.answer(question, turn)
        row["gold_exchange_used"] = gold_idx
        # ---- Gemma Task 2: extraction + record update
        msgs2 = kit.task2_messages(cat, question, ans_text, profile)
        (raw2,), (ms2,) = backend.generate([msgs2], max_new_tokens=t2_tokens, desc="t2")
        gemma_ms += ms2
        gemma_calls += 1
        parsed2, strict2, rep2 = parse_task2(raw2, kit, allowed, ans_text, router.field_groups)
        row.update({"t2_json": isinstance(parsed2, dict), "t2_strict": strict2, "n_extracted": len(rep2.get("extracted", []))})
        exchanges.append({"n": len(exchanges) + 1, "question": question, "answer": answer_object(ans_text, rep2)})
        row["gemma_ms"] = ms1 + ms2
        trace.append(row)

    if closing is None:   # loop exhausted without a decision (should not happen: the rules cap turns)
        closing = controller._closing("incomplete", language_style=lang, incomplete_reason="time_limit")
        stop_source, stop_rule = "loop_cap", "time_limit"

    # ---- Gemma Task 3: French summary
    msgs3 = kit.task3_messages(cat, profile, closing, exchanges)
    (raw3,), (ms3,) = backend.generate([msgs3], max_new_tokens=t3_tokens, desc="t3")
    gemma_ms += ms3
    gemma_calls += 1
    parsed3, strict3, rep3 = parse_task3(raw3, closing.get("type", "completed"))
    out_rec = {
        "schema_version": record.get("schema_version", "1.0.0"),
        "category": cat,
        "meta": {"record_id": record["meta"]["record_id"], "source": "synthetic", "split": "test",
                 "generator": f"EL HAL hybrid pipeline ({backend.label})"},
        "patient": profile,
        "conversation": {"language": lang, "exchanges": exchanges, "closing": closing},
        "summary_fr": rep3 if isinstance(rep3, dict) else {},
    }
    return {
        "record_id": record["meta"]["record_id"], "category": cat, "language": lang,
        "gold_closing": (record["conversation"].get("closing") or {}).get("type"),
        "pred_closing": closing.get("type"), "stop_source": stop_source, "stop_rule": stop_rule, "failure": failure,
        "turns": len(exchanges), "gold_turns": len(record["conversation"]["exchanges"]),
        "gemma_calls": gemma_calls, "gemma_ms": gemma_ms, "wall_ms": (time.perf_counter() - t_start) * 1000.0,
        "t3_json": isinstance(parsed3, dict), "t3_strict": strict3,
        "alerts": alerts, "patient_sim": dict(patient.stats), "trace": trace, "record": out_rec,
    }


# ---------------------------------------------------------------------------------------------
# Report rendering (report_generator.py + report_template_fr.md.j2 from the SANOX root)
# ---------------------------------------------------------------------------------------------
def render_report(record: Dict[str, Any], sanox_root: Path, alerts: Optional[List[str]] = None) -> str:
    if str(sanox_root) not in sys.path:
        sys.path.insert(0, str(sanox_root))
    import report_generator as rg
    env = rg.get_jinja_environment(template_dir=str(sanox_root))
    tpl = env.get_template("report_template_fr.md.j2")
    ctx = rg.adapt_record_context(record)
    if alerts:
        ctx["alerts"]["to_clarify"] = list(ctx["alerts"].get("to_clarify", [])) + list(alerts)
    header = ("> Document de pré-consultation généré automatiquement (assistant d'anamnèse). "
              "Ce n'est PAS un diagnostic et il n'a pas de validation clinique : à relire par le médecin.\n\n")
    return header + tpl.render(**ctx)
