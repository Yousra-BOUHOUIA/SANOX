"""
EL HAL - SIAZ Causal Prefix Dataset Slicer & 5-Gate Zero-Leakage Auditor
Constructs training and validation/calibration splits for the DziriBERT-based
non-autoregressive System-1 stop/escalate + patient-turn triage model (SIAZ).

SIAZ v4.1+ responsibilities (slot selection is Gemma / System-2):
  - continue / stop / escalate conversation control
  - patient-turn triage + noul trap flags

Zero-Leakage Gates enforced here:
  Gate 1: Strict patient_id / record_id lock to sft_clean_train (442) & sft_clean_val (76),
          disjoint from evaluation_dataset.json & all held-out clinical benchmarks.
  Gate 2: Layer-4 dual utterance leak check (>=15-char substring & SequenceMatcher >= 0.70).
  Gate 3: Strictly causal prefix-only slicing (no future exchanges, closing, or summary_fr).
  Gate 4: Counterfactual hard negatives synthesized strictly on train records only.
  Gate 5: SHA-256 split manifest seal (siaz_split_manifest.json).
"""
import copy
import hashlib
import json
import os
import re
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .system1_router import ClinicalSystem1Router
from .validator import (
    ClinicalRecordValidator,
    _norm_for_leak,
    load_reference_patient_texts,
)

STATE_TOKEN = "[STATE]"
# Legacy marker kept for tokenizer/back-compat only. SIAZ no longer scores [OPT] slot pointers.
OPT_TOKEN = "[OPT]"

STOP_LABELS: List[str] = [
    "STOP_COMPLETED",
    "STOP_ESCALATED",
    "STOP_INCOMPLETE",
    "STOP_ABANDONED",
    "CONTINUE_CLARIFY_FOLLOWUP",
    "CONTINUE_ASK",
]

TRIAGE_LABELS: List[str] = [
    "emergency",
    "pure_denial",
    "refused_or_skipped",
    "unclear_answer",
    "simple_severity",
    "empty_chitchat",
    "complex_or_symptoms",
]

NOUL_LABELS: List[str] = [
    "is_contrastive_trap",
    "has_medical_question",
    "has_patient_quit_intent",
]

# Legal dialogue pool size helper for router/Gemma consumers (not a SIAZ prediction head).
MAX_CANDIDATE_OPTS = 16
SEVERITY_SCALE_RE = re.compile(r"\b(10|[0-9])\s*(?:من|\/|\s*sur\s*|\s*على\s*)\s*10\b", re.IGNORECASE)
OPT_SUFFIX_RE = re.compile(r"\s*\[SEP\]\s*\[OPT\].*$")

QUIT_INTENT_PATTERNS: List[str] = [
    r"ما\s*عنديش\s*الوقت",
    r"خاصني\s*نمشي",
    r"راني\s*مزروب",
    r"راني\s*نسوق",
    r"نكملو\s*مبعد",
    r"مبعد\s*نكمل",
    r"^مبعد[\.\!\؟\?\s]*$",
    r"خلاص\s*(?:حابس|ما\s*نكملش|باراكا|بزاف\s*عليك)",
    r"ما\s*بقيتش\s*حابة?\s*نكمل",
    r"ma\s*3andich\s*l?wa9t",
    r"khasni\s*nemchi",
    r"rani\s*(?:mezroub|msouge|nsoug)",
    r"nkamlou\s*mba3d",
    r"^mba3d[\.\!\?\s]*$",
    r"je\s*(?:dois|vais)\s*(?:partir|y\s*aller|raccrocher|arrêter)",
    r"je\s*r[eé]ponds\s*plus\s*tard",
    r"je\s*suis\s*au\s*volant",
    r"pas\s*le\s*temps",
    r"on\s*arr[eê]te\s*l[aà]",
]
QUIT_INTENT_RE = re.compile("|".join(QUIT_INTENT_PATTERNS), re.IGNORECASE)

MEDICAL_Q_WORDS = [
    "هل", "اسكو", "est-ce que", "es-ce que", "pourquoi",
    "علاش", "نقدر", "يضرني", "خطير", "wach",
]

CLOSING_TYPE_TO_STOP: Dict[str, str] = {
    "completed": "STOP_COMPLETED",
    "escalated": "STOP_ESCALATED",
    "incomplete": "STOP_INCOMPLETE",
    "abandoned": "STOP_ABANDONED",
}


def detect_quit_intent(text: str) -> bool:
    """Detects explicit patient disengagement or busy/driving signals in Darja/Arabizi/French."""
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(QUIT_INTENT_RE.search(clean))


def _dedupe_preserve_order(items: List[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for it in items:
        if it and it not in seen:
            seen.add(it)
            out.append(it)
    return out


def _compute_refused_streak(exchanges_prefix: List[Dict[str, Any]]) -> int:
    streak = 0
    for ex in reversed(exchanges_prefix):
        ext = (ex.get("answer") or {}).get("extracted", [])
        if ext and all(it.get("response_status") in ("refused", "skipped") for it in ext):
            streak += 1
        else:
            break
    return streak


def build_siaz_prefix_state(
    category: str,
    exchanges_prefix: List[Dict[str, Any]],
    patient_profile: Optional[Dict[str, Any]] = None,
    language_style: str = "darja",
    router: Optional[ClinicalSystem1Router] = None,
    dialogue_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Gate 3 (Causal Prefix-Only Slicing):
    Constructs compact bidirectional encoder input using ONLY exchanges_prefix[:t]
    and patient_profile. Never reads closing, summary_fr, or future exchanges.
    """
    router = router or ClinicalSystem1Router()
    cat = (category or "general_medicine").lower()
    profile = patient_profile or {}
    d_state = dialogue_state or router.compute_dialogue_state(
        cat, exchanges_prefix, patient_profile=profile
    )

    refused_streak = _compute_refused_streak(exchanges_prefix)
    collected_set = set(d_state.get("collected_fields", []))
    rf_screened = int("red_flags" in collected_set)
    med_q_pending = int(bool(d_state.get("pending_medical_question")))

    last_ex = exchanges_prefix[-1] if exchanges_prefix else {}
    prev_ex = exchanges_prefix[-2] if len(exchanges_prefix) >= 2 else {}
    last_q = (last_ex.get("question") or {})
    last_a_obj = (last_ex.get("answer") or {})
    last_q_text = str(last_q.get("text", "")).strip()
    last_a_text = str(last_a_obj.get("text", "")).strip()
    prev_a_text = str((prev_ex.get("answer") or {}).get("text", "")).strip()
    asks = str(last_q.get("asks", "none") or "none")

    prio_left = len(d_state.get("missing_priority_pool", []))
    opt_left = len(d_state.get("triggered_optional_fields", []))
    clar_left = len(d_state.get("needs_clarification", []))
    fup_left = len(d_state.get("needs_follow_up", []))

    # Legal remaining fields are tracked for router / Gemma slot selection, NOT for SIAZ heads.
    raw_pool = (
        list(d_state.get("needs_clarification", []))
        + list(d_state.get("needs_follow_up", []))
        + list(d_state.get("missing_priority_pool", []))
        + list(d_state.get("triggered_optional_fields", []))
    )
    if not exchanges_prefix and "chief_complaint" not in raw_pool:
        raw_pool = ["chief_complaint"] + raw_pool

    allowed_candidates = _dedupe_preserve_order(raw_pool)[: MAX_CANDIDATE_OPTS - 1]
    candidate_fields = ["close_interview"] + allowed_candidates

    state_header = (
        f"{STATE_TOKEN} cat={cat} turn={len(exchanges_prefix)} lang={language_style} "
        f"prio_left={prio_left} opt_left={opt_left} clar={clar_left} fup={fup_left} "
        f"rf_screened={rf_screened} med_q={med_q_pending} "
        f"refused_streak={refused_streak} asks={asks}"
    )

    conv_parts: List[str] = []
    if last_q_text or last_a_text:
        conv_parts.append(f"last_q: {last_q_text} | last_a: {last_a_text}")
    else:
        conv_parts.append("initial_turn")
    if prev_a_text:
        conv_parts.append(f"prev_a: {prev_a_text}")
    conv_snippet = " | ".join(conv_parts)

    # Encoder input keeps conversation context + compact state for stop/triage only.
    # No [OPT] candidate list: next-slot selection is Gemma's job.
    input_text = f"{state_header} [SEP] {conv_snippet}"

    return {
        "input_text": input_text,
        "candidate_fields": candidate_fields,
        "dialogue_state": d_state,
        "last_answer_text": last_a_text,
        "last_question_obj": last_q,
        "rf_screened": bool(rf_screened),
        "refused_streak": refused_streak,
    }


def strip_slot_selection_features(row: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a legacy slot-aware SIAZ row into stop/triage-only schema."""
    out = dict(row)
    out.pop("target_slot", None)
    out.pop("candidate_fields", None)
    txt = str(out.get("input_text", "") or "")
    out["input_text"] = OPT_SUFFIX_RE.sub("", txt).rstrip()
    return out


def derive_turn_triage_and_noul(
    exchange: Optional[Dict[str, Any]],
    router: Optional[ClinicalSystem1Router] = None,
) -> Tuple[str, List[float]]:
    """Derives Task 2 triage label (7-class) and 3 binary noul targets from an exchange."""
    router = router or ClinicalSystem1Router()
    if not exchange:
        return "empty_chitchat", [0.0, 0.0, 0.0]

    ans = exchange.get("answer") or {}
    txt = str(ans.get("text", "") or "").strip()
    ext = ans.get("extracted", []) or []
    txt_low = txt.lower()

    is_contrastive = float(any(re.search(p, txt_low, re.IGNORECASE) for p in router.CONTRASTIVE_PATTERNS))
    has_med_q = float(
        bool(ans.get("medical_question"))
        or (
            any(w in txt_low for w in MEDICAL_Q_WORDS)
            and ("?" in txt or "؟" in txt or "sou2al" in txt_low or "تسقسي" in txt)
        )
    )
    has_quit = float(detect_quit_intent(txt))

    if any(x.get("field") == "red_flags" and x.get("status") == "reported" for x in ext) or router.screen_red_flags_fast(txt)["is_red_flag"]:
        triage = "emergency"
    elif ext and all(x.get("response_status") in ("refused", "skipped") for x in ext):
        triage = "refused_or_skipped"
    elif any(x.get("response_status") == "answered" and x.get("status") == "unclear" for x in ext):
        triage = "unclear_answer"
    elif len(ext) == 0:
        triage = "empty_chitchat" if router.is_empty_chitchat(txt) else "complex_or_symptoms"
    elif (
        len(ext) == 1
        and ext[0].get("response_status", "answered") == "answered"
        and ext[0].get("status") == "denied"
        and not is_contrastive
    ):
        triage = "pure_denial"
    elif (
        len(ext) == 1
        and ext[0].get("field") in ("severity", "pain_scale")
        and isinstance(ext[0].get("normalized_value"), dict)
        and len(txt.split()) <= 5
    ):
        triage = "simple_severity"
    else:
        triage = "complex_or_symptoms"

    return triage, [is_contrastive, has_med_q, has_quit]


def _synth_train_hard_negatives(
    train_records: List[Dict[str, Any]],
    router: ClinicalSystem1Router,
    ref_norms: List[str],
) -> List[Dict[str, Any]]:
    """
    Gate 4: Synthesizes counterfactual hard negatives STRICTLY from train records.
    Covers:
      1. Premature-close politeness traps (prio_left > 0 -> must CONTINUE_ASK, not STOP_COMPLETED)
      2. Explicit Darja/Arabizi/French disengagement -> STOP_INCOMPLETE / STOP_ABANDONED
      3. Contrastive denial traps -> is_contrastive_trap = 1
    """
    hard_rows: List[Dict[str, Any]] = []
    politeness_traps = [
        "صحة بارك الله فيك",
        "بارك الله فيك دكتور يعطيك الصحة",
        "Merci beaucoup docteur",
        "Baraka allahou fik, saha",
    ]
    quit_traps = [
        ("خلاص خاصني نمشي ما عنديش الوقت", "STOP_INCOMPLETE"),
        ("راني نسوق نجاوبك مبعد", "STOP_INCOMPLETE"),
        ("Ma 3andich lwa9t dok, khasni nemchi", "STOP_INCOMPLETE"),
        ("Je dois raccrocher, je suis au volant", "STOP_INCOMPLETE"),
        ("مبعد", "STOP_ABANDONED"),
    ]
    contrastive_traps = [
        "لا ما عنديش السخانة، بصح عندي دوخة قوية",
        "La, bsah 3andi wja3 f rassi w doukha",
        "Non walou, mais j'ai un peu mal au ventre",
    ]
    emergency_traps = [
        "راني نتخنق وصدري راه يوجع فيا بشدة وما قدرتش نتنفس",
        "عندي ألم حاد في صدري راه يطلع لكتفي وعرق بارد",
        "وجهي تعوج ويدي اليسرى ما قدريتش نحركها فجأة",
        "راني نتقيأ الدم بزاف وعندي دوخة كبيرة كاني راح نطيح",
        "فقدت الوعي الصباح وكي فقت لساني ثقيل وما نقدرش نهضر مليح",
        "شفايفي ولساني بدو يتنفخو فجأة وصعيب عليا نبلع ولا نتنفس",
        "عيني اليمين عمات عليا فجأة وما وليتش نشوف بيها والو",
        "قلبي راه يخبط بسرعة رهيبة وعندي ضيق شديد في النفس",
        "راني ننشف من الماء وما قدرتش نشرب ولا قطرة من البارح",
        "Sderi rah yahre9 bezzaf w ma n9derch ntnfes mlih",
        "Wajhi t3awwej w rassi ydour w yedi ma tharrekch",
        "Rani nta9aya f dem bzf w nhes rohi rah ntih",
        "Lssani th9al w klamy ma yekhrojch mlih men sba7",
        "3andi douleur thoracique intense avec essoufflement au repos",
        "J'ai perdu connaissance ce matin et j'ai une paralysie du bras gauche",
        "Vomissements de sang abondants depuis deux heures avec malaise",
        "Perte brutale de la vision à l'œil droit depuis ce matin",
        "Gonflement rapide des lèvres et difficulté à respirer maintenant",
    ]

    def _safe_against_refs(txt: str) -> bool:
        n = _norm_for_leak(txt)
        if len(n) < 15 or not ref_norms:
            return True
        return not any(n in rn or rn in n or SequenceMatcher(None, n, rn).ratio() >= 0.70 for rn in ref_norms)

    for idx, rec in enumerate(train_records):
        exchanges = rec.get("conversation", {}).get("exchanges", [])
        if len(exchanges) < 2:
            continue
        rid = rec.get("meta", {}).get("record_id", f"REC-{idx:04d}")
        pid = rec.get("patient", {}).get("patient_id", "")
        cat = rec.get("category", "general_medicine").lower()
        lang = rec.get("conversation", {}).get("language", "darja")
        profile = rec.get("patient", {})

        # 1. Premature-close trap on turn 1 prefix (where priority fields are still missing)
        if idx % 4 == 0:
            prefix = copy.deepcopy(exchanges[:1])
            d_state_check = router.compute_dialogue_state(cat, prefix, patient_profile=profile)
            if d_state_check.get("missing_priority_pool"):
                trap_txt = politeness_traps[idx % len(politeness_traps)]
                if _safe_against_refs(trap_txt):
                    prefix[-1]["answer"] = {"text": trap_txt, "extracted": []}
                    feat = build_siaz_prefix_state(cat, prefix, profile, lang, router)
                    hard_rows.append({
                        "record_id": rid,
                        "patient_id": pid,
                        "category": cat,
                        "turn_index": 1,
                        "turn_count": len(prefix),
                        "rf_screened": int(feat["rf_screened"]),
                        "is_hard_negative": True,
                        "hard_negative_kind": "premature_close_trap",
                        "input_text": feat["input_text"],
                        "stop_label": "CONTINUE_ASK",
                        "triage_label": "empty_chitchat",
                        "noul_targets": [0.0, 0.0, 0.0],
                        "prio_left": len(feat["dialogue_state"].get("missing_priority_pool", [])),
                    })

        # 2. Disengagement / quit hard negative on mid prefix
        if idx % 5 == 0:
            cut = min(2, len(exchanges))
            prefix = copy.deepcopy(exchanges[:cut])
            q_txt, q_stop = quit_traps[idx % len(quit_traps)]
            if _safe_against_refs(q_txt):
                asks = prefix[-1].get("question", {}).get("asks", "severity")
                prefix[-1]["answer"] = {"text": q_txt, "extracted": [{"field": asks, "response_status": "skipped"}]}
                feat = build_siaz_prefix_state(cat, prefix, profile, lang, router)
                hard_rows.append({
                    "record_id": rid,
                    "patient_id": pid,
                    "category": cat,
                    "turn_index": cut,
                    "turn_count": len(prefix),
                    "rf_screened": int(feat["rf_screened"]),
                    "is_hard_negative": True,
                    "hard_negative_kind": "quit_disengagement",
                    "input_text": feat["input_text"],
                    "stop_label": q_stop,
                    "triage_label": "refused_or_skipped",
                    "noul_targets": [0.0, 0.0, 1.0],
                    "prio_left": len(feat["dialogue_state"].get("missing_priority_pool", [])),
                })

        # 3. Contrastive trap hard negative
        if idx % 6 == 0:
            prefix = copy.deepcopy(exchanges[:1])
            c_txt = contrastive_traps[idx % len(contrastive_traps)]
            if _safe_against_refs(c_txt):
                prefix[-1]["answer"] = {"text": c_txt, "extracted": [{"field": "associated_symptoms", "response_status": "answered", "status": "reported", "value": c_txt}]}
                feat = build_siaz_prefix_state(cat, prefix, profile, lang, router)
                hard_rows.append({
                    "record_id": rid,
                    "patient_id": pid,
                    "category": cat,
                    "turn_index": 1,
                    "turn_count": len(prefix),
                    "rf_screened": int(feat["rf_screened"]),
                    "is_hard_negative": True,
                    "hard_negative_kind": "contrastive_trap",
                    "input_text": feat["input_text"],
                    "stop_label": "CONTINUE_ASK",
                    "triage_label": "complex_or_symptoms",
                    "noul_targets": [1.0, 0.0, 0.0],
                    "prio_left": len(feat["dialogue_state"].get("missing_priority_pool", [])),
                })

        # 4. Raw text-to-escalation emergency example (rf_screened=0, no oracle rf_rep bit)
        if idx % 8 == 0:
            cut = min(2, len(exchanges))
            prefix = copy.deepcopy(exchanges[:cut])
            e_txt = emergency_traps[(idx // 8) % len(emergency_traps)]
            if _safe_against_refs(e_txt):
                prefix[-1]["answer"] = {"text": e_txt, "extracted": []}
                feat = build_siaz_prefix_state(cat, prefix, profile, lang, router)
                hard_rows.append({
                    "record_id": rid,
                    "patient_id": pid,
                    "category": cat,
                    "turn_index": cut,
                    "turn_count": len(prefix),
                    "rf_screened": 0,
                    "is_hard_negative": True,
                    "hard_negative_kind": "emergency_text_trap",
                    "input_text": feat["input_text"],
                    "stop_label": "STOP_ESCALATED",
                    "triage_label": "emergency",
                    "noul_targets": [0.0, 0.0, 0.0],
                    "prio_left": len(feat["dialogue_state"].get("missing_priority_pool", [])),
                })

    return hard_rows


def slice_records_to_siaz_rows(
    records: List[Dict[str, Any]],
    router: Optional[ClinicalSystem1Router] = None,
    add_hard_negatives: bool = False,
    ref_norms: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Slices validated v1.0.0 records into causal prefix rows for SIAZ training/calibration.
    Every mid-conversation turn uses ONLY exchanges[:t]; terminal row uses exchanges[:N].
    """
    router = router or ClinicalSystem1Router()
    rows: List[Dict[str, Any]] = []

    for idx, rec in enumerate(records):
        rid = (rec.get("meta") or {}).get("record_id") or f"REC-{idx:04d}"
        pid = (rec.get("patient") or {}).get("patient_id") or ""
        cat = rec.get("category", "general_medicine").lower()
        profile = rec.get("patient") or {}
        conv = rec.get("conversation") or {}
        exchanges = conv.get("exchanges", [])
        closing = conv.get("closing") or {"type": "completed"}
        lang = conv.get("language", "darja")

        if not exchanges:
            continue

        # Turns t = 0 .. len(exchanges)-1 -> action is CONTINUE_*
        for t in range(len(exchanges)):
            prefix = exchanges[:t]
            feat = build_siaz_prefix_state(cat, prefix, profile, lang, router)
            next_q = exchanges[t].get("question") or {}
            q_kind = next_q.get("kind", "question")
            stop_lbl = "CONTINUE_CLARIFY_FOLLOWUP" if q_kind in ("clarification", "follow_up") else "CONTINUE_ASK"

            last_ex = prefix[-1] if prefix else None
            triage_lbl, noul_vec = derive_turn_triage_and_noul(last_ex, router)

            rows.append({
                "record_id": rid,
                "patient_id": pid,
                "category": cat,
                "turn_index": t,
                "turn_count": len(prefix),
                "rf_screened": int(feat["rf_screened"]),
                "is_hard_negative": False,
                "input_text": feat["input_text"],
                "stop_label": stop_lbl,
                "triage_label": triage_lbl,
                "noul_targets": noul_vec,
                "prio_left": len(feat["dialogue_state"].get("missing_priority_pool", [])),
            })

        # Terminal decision row at t = len(exchanges) -> STOP_*
        feat_end = build_siaz_prefix_state(cat, exchanges, profile, lang, router)
        c_type = closing.get("type", "completed")
        stop_lbl_end = CLOSING_TYPE_TO_STOP.get(c_type, "STOP_COMPLETED")
        triage_end, noul_end = derive_turn_triage_and_noul(exchanges[-1], router)

        rows.append({
            "record_id": rid,
            "patient_id": pid,
            "category": cat,
            "turn_index": len(exchanges),
            "turn_count": len(exchanges),
            "rf_screened": int(feat_end["rf_screened"]),
            "is_hard_negative": False,
            "input_text": feat_end["input_text"],
            "stop_label": stop_lbl_end,
            "triage_label": triage_end,
            "noul_targets": noul_end,
            "prio_left": len(feat_end["dialogue_state"].get("missing_priority_pool", [])),
        })

    if add_hard_negatives:
        rows.extend(_synth_train_hard_negatives(records, router, ref_norms or []))

    return rows


def _sha256_items(items: List[str]) -> str:
    payload = "\n".join(sorted(items)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_and_audit_siaz_splits(
    clean_jsonl: str = "output/clean_12spec_validated.jsonl",
    sft_train: str = "02_schemas_and_data/sft_clean_train.jsonl",
    sft_val: str = "02_schemas_and_data/sft_clean_val.jsonl",
    eval_100_path: str = "02_schemas_and_data/evaluation_dataset.json",
    out_dir: str = "output",
    add_train_hard_negatives: bool = True,
) -> Dict[str, Any]:
    """
    Runs all 5 Zero-Leakage Gates and writes:
      - output/siaz_train.jsonl
      - output/siaz_val.jsonl
      - output/siaz_split_manifest.json
    """
    clean_recs = [json.loads(l) for l in open(clean_jsonl, "r", encoding="utf-8") if l.strip()]
    train_rids = {json.loads(l)["record_id"] for l in open(sft_train, "r", encoding="utf-8") if l.strip()}
    val_rids = {json.loads(l)["record_id"] for l in open(sft_val, "r", encoding="utf-8") if l.strip()}

    # Gate 1: Strict Split & Held-Out Disjointness
    if train_rids & val_rids:
        raise AssertionError(f"[Gate 1] Train/Val record_id overlap: {train_rids & val_rids}")

    train_recs: List[Dict[str, Any]] = []
    val_recs: List[Dict[str, Any]] = []
    for r in clean_recs:
        rid = (r.get("meta") or {}).get("record_id")
        if rid in train_rids:
            train_recs.append(r)
        elif rid in val_rids:
            val_recs.append(r)

    train_pids = {(r.get("patient") or {}).get("patient_id") for r in train_recs if (r.get("patient") or {}).get("patient_id")}
    val_pids = {(r.get("patient") or {}).get("patient_id") for r in val_recs if (r.get("patient") or {}).get("patient_id")}
    if train_pids & val_pids:
        raise AssertionError(f"[Gate 1] Train/Val patient_id overlap: {train_pids & val_pids}")

    eval_blocked_pids: Set[str] = set()
    eval_blocked_cat_rids: Set[Tuple[str, str]] = set()
    eval_blocked_cat_pids: Set[Tuple[str, str]] = set()
    if os.path.exists(eval_100_path):
        eval_data = json.load(open(eval_100_path, "r", encoding="utf-8"))
        for pat in eval_data.get("patients", []):
            ev_cat = (pat.get("category") or "").lower()
            if pat.get("patient_id"):
                eval_blocked_pids.add(pat["patient_id"])
            src = pat.get("source") or {}
            if src.get("record_id"):
                eval_blocked_cat_rids.add((ev_cat, src["record_id"]))
            if src.get("source_patient_id"):
                eval_blocked_cat_pids.add((ev_cat, src["source_patient_id"]))

    siaz_cat_rids = {(r.get("category", "").lower(), (r.get("meta") or {}).get("record_id", "")) for r in train_recs + val_recs}
    siaz_cat_pids = {(r.get("category", "").lower(), (r.get("patient") or {}).get("patient_id", "")) for r in train_recs + val_recs}
    if (train_pids | val_pids) & eval_blocked_pids:
        raise AssertionError(f"[Gate 1] Eval patient_id overlap in SIAZ splits: {(train_pids | val_pids) & eval_blocked_pids}")
    if siaz_cat_rids & eval_blocked_cat_rids:
        raise AssertionError(f"[Gate 1] Eval (category, record_id) overlap in SIAZ splits: {siaz_cat_rids & eval_blocked_cat_rids}")
    if siaz_cat_pids & eval_blocked_cat_pids:
        raise AssertionError(f"[Gate 1] Eval (category, patient_id) overlap in SIAZ splits: {siaz_cat_pids & eval_blocked_cat_pids}")

    # Gate 2: Layer-4 Dual Utterance Leak Audit against ALL held-out files
    validator = ClinicalRecordValidator(check_leakage=True)
    ref_norms = [_norm_for_leak(t) for t in validator.reference_texts if len(_norm_for_leak(t)) >= 15]
    leaked_records: List[str] = []
    for r in train_recs + val_recs:
        ok, errs = validator.validate_record(r, check_leakage=True)
        leak_errs = [e for e in errs if "[Leakage L4]" in e]
        if leak_errs:
            leaked_records.append(f"{r.get('meta', {}).get('record_id')}: {leak_errs[0]}")
    if leaked_records:
        raise AssertionError(f"[Gate 2] Found {len(leaked_records)} utterance leaks: {leaked_records[:3]}")

    router = ClinicalSystem1Router()
    train_rows = slice_records_to_siaz_rows(
        train_recs, router=router, add_hard_negatives=add_train_hard_negatives, ref_norms=ref_norms
    )
    val_rows = slice_records_to_siaz_rows(
        val_recs, router=router, add_hard_negatives=False, ref_norms=ref_norms
    )

    # Gate 2b: Double-check generated hard negatives against ref_norms
    for row in train_rows:
        if row.get("is_hard_negative"):
            txt_norm = _norm_for_leak(row["input_text"])
            for rn in ref_norms:
                if rn in txt_norm:
                    raise AssertionError(f"[Gate 2b] Hard negative overlapped held-out text: {rn}")

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    train_file = out_path / "siaz_train.jsonl"
    val_file = out_path / "siaz_val.jsonl"
    manifest_file = out_path / "siaz_split_manifest.json"

    with open(train_file, "w", encoding="utf-8") as f:
        for row in train_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    with open(val_file, "w", encoding="utf-8") as f:
        for row in val_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # Gate 5: SHA-256 Split Manifest Seal
    manifest = {
        "schema_version": "siaz_manifest_v1_noslot",
        "siaz_tasks": ["stop", "triage", "noul", "emergency"],
        "slot_selection_owner": "gemma_system2",
        "train_records": len(train_recs),
        "val_records": len(val_recs),
        "train_rows": len(train_rows),
        "val_rows": len(val_rows),
        "train_hard_negatives": sum(1 for r in train_rows if r.get("is_hard_negative")),
        "train_manifest_sha256": _sha256_items(list(train_rids)),
        "cal_manifest_sha256": _sha256_items(list(val_rids)),
        "heldout_refs_sha256": _sha256_items(validator.reference_texts),
        "train_record_ids": sorted(list(train_rids)),
        "val_record_ids": sorted(list(val_rids)),
        "train_stop_distribution": dict(Counter(r["stop_label"] for r in train_rows)),
        "val_stop_distribution": dict(Counter(r["stop_label"] for r in val_rows)),
        "train_triage_distribution": dict(Counter(r["triage_label"] for r in train_rows)),
        "val_triage_distribution": dict(Counter(r["triage_label"] for r in val_rows)),
        "zero_leakage_gates": {
            "gate1_disjoint_records_and_patients": True,
            "gate2_dual_utterance_leak_audit": True,
            "gate3_causal_prefix_only": True,
            "gate4_train_only_hard_negatives": True,
            "gate5_sha256_manifest_sealed": True,
            "leaked_rows": 0,
        },
    }
    manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    summary = build_and_audit_siaz_splits()
    print("=== SIAZ 5-GATE ZERO-LEAKAGE DATASET BUILD COMPLETE ===")
    print(f"  Train records / rows : {summary['train_records']} / {summary['train_rows']} (hard negs: {summary['train_hard_negatives']})")
    print(f"  Val records / rows   : {summary['val_records']} / {summary['val_rows']}")
    print(f"  Train SHA-256        : {summary['train_manifest_sha256']}")
    print(f"  Val/Cal SHA-256      : {summary['cal_manifest_sha256']}")
    print(f"  Train Stop Dist      : {summary['train_stop_distribution']}")
    print(f"  Val Stop Dist        : {summary['val_stop_distribution']}")
    print(f"  Zero Leakage Gates   : {summary['zero_leakage_gates']}")
