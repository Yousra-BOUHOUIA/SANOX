"""
EL HAL - Evaluation suite shared by both notebooks (all evaluation data = data/test.json, file membership only).

A. SIAZ (controller) - teacher-forced causal prefixes of every test record, gold labels produced by the SAME
   slicer used to build the SIAZ training data (src.siaz_dataset.slice_records_to_siaz_rows). No slot metrics.
   Predictors compared: Rules only | SIAZ neural only | SIAZ engine (neural + built-in invariants) | Controller (Rules -> SIAZ).
B. Gemma - teacher-forced on gold histories:
   Task 1 next slot / question (SIAZ-independent: kind + pool come from the rule state), Task 2 extraction, Task 3 summary.
C. Pipeline - live simulated consultations (ReplayPatient) with Rules -> SIAZ -> Gemma.
"""
import json
import re
import time
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from jsonschema import Draft202012Validator

from src.contracts import verify_verbatim_quote
from src.siaz_dataset import NOUL_LABELS, STOP_LABELS, TRIAGE_LABELS, slice_records_to_siaz_rows

from .pipeline import (ConversationController, RulesLayer, continue_directive, language_style_of, norm_text,
                       parse_task1, parse_task2, parse_task3)

ARABIC_RE = re.compile(r"[؀-ۿ]")


# =============================================================================================
# Generic metric helpers
# =============================================================================================
def prf(tp: int, fp: int, fn: int) -> Dict[str, float]:
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn) if (tp + fn) else 0.0
    f = 2 * p * r / (p + r) if (p + r) else 0.0
    return {"precision": p, "recall": r, "f1": f}


def per_class_report(gold: List[str], pred: List[str], labels: List[str]) -> pd.DataFrame:
    rows = []
    for lbl in labels:
        tp = sum(1 for g, p in zip(gold, pred) if g == lbl and p == lbl)
        fp = sum(1 for g, p in zip(gold, pred) if g != lbl and p == lbl)
        fn = sum(1 for g, p in zip(gold, pred) if g == lbl and p != lbl)
        m = prf(tp, fp, fn)
        rows.append({"label": lbl, "support": sum(1 for g in gold if g == lbl), "predicted": sum(1 for p in pred if p == lbl),
                     "precision": round(m["precision"] * 100, 2), "recall": round(m["recall"] * 100, 2), "f1": round(m["f1"] * 100, 2)})
    return pd.DataFrame(rows)


def macro_f1(gold, pred, labels) -> float:
    rep = per_class_report(gold, pred, labels)
    rep = rep[rep["support"] > 0]
    return float(rep["f1"].mean()) if len(rep) else 0.0


def ece_brier(probs: np.ndarray, targets: np.ndarray, n_bins: int = 10):
    conf = probs.max(axis=1)
    pred = probs.argmax(axis=1)
    acc = (pred == targets).astype(float)
    ece = 0.0
    bins = np.linspace(0, 1, n_bins + 1)
    for lo, hi in zip(bins[:-1], bins[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            ece += m.mean() * abs(acc[m].mean() - conf[m].mean())
    onehot = np.eye(probs.shape[1])[targets]
    brier = float(((probs - onehot) ** 2).sum(axis=1).mean())
    return float(ece), brier


_NUM_WORDS = {
    "zero": "0", "zéro": "0", "والو": "0", "صفر": "0",
    "un": "1", "une": "1", "واحد": "1", "وحدة": "1", "wa7ed": "1", "wahed": "1", "wahda": "1",
    "deux": "2", "زوج": "2", "زوز": "2", "اثنين": "2", "zouz": "2", "zouj": "2", "juj": "2",
    "trois": "3", "ثلاثة": "3", "تلاتة": "3", "tlata": "3", "tleta": "3",
    "quatre": "4", "ربعة": "4", "أربعة": "4", "rab3a": "4", "arb3a": "4",
    "cinq": "5", "خمسة": "5", "khamsa": "5",
    "six": "6", "ستة": "6", "ست": "6", "stta": "6", "setta": "6", "sitta": "6",
    "sept": "7", "سبعة": "7", "seb3a": "7", "sab3a": "7",
    "huit": "8", "ثمنية": "8", "تمنية": "8", "tmanya": "8", "temnia": "8",
    "neuf": "9", "تسعة": "9", "tes3a": "9", "tis3a": "9",
    "dix": "10", "عشرة": "10", "3achra": "10", "achra": "10",
}


def _extract_nums(s):
    toks = norm_text(s).split()
    return re.findall(r"\d+(?:\.\d+)?", " ".join(_NUM_WORDS.get(t, t) for t in toks))


def value_match(gv, pv) -> bool:
    """Same value matcher as the original Gemma notebook (substring / token-F1 >= 0.5 / same numbers)."""
    ng, npv = norm_text(gv), norm_text(pv)
    if not ng or not npv:
        return ng == npv
    if ng in npv or npv in ng:
        return True
    gt, pt = ng.split(), npv.split()
    common = set(gt) & set(pt)
    if common:
        p_tok, r_tok = len(common) / len(set(pt)), len(common) / len(set(gt))
        if (2 * p_tok * r_tok) / (p_tok + r_tok) >= 0.5:
            return True
    g_nums, p_nums = _extract_nums(gv), _extract_nums(pv)
    return bool(g_nums and g_nums == p_nums)


def script_of(text: str) -> str:
    ar = len(ARABIC_RE.findall(text or ""))
    la = len(re.findall(r"[A-Za-z]", text or ""))
    if ar == 0 and la == 0:
        return "none"
    return "arabic" if ar >= la else "latin"


def resolve_profile_path(profile: Dict[str, Any], path: str) -> bool:
    """True if 'patient.a.b[0].c' exists in the profile."""
    if not isinstance(path, str) or not path.startswith("patient."):
        return False
    cur: Any = profile
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path[len("patient."):]):
        if part.startswith("["):
            idx = int(part[1:-1])
            if not isinstance(cur, list) or idx >= len(cur):
                return False
            cur = cur[idx]
        else:
            if not isinstance(cur, dict) or part not in cur:
                return False
            cur = cur[part]
    return True


class SchemaParts:
    """Validators for the parts of a record Gemma produces (category allowlists included)."""

    def __init__(self, schema_json: Dict[str, Any], router):
        self.schema = schema_json
        self.router = router
        defs = schema_json["$defs"]
        self.v_record = Draft202012Validator(schema_json)
        self.v_question = Draft202012Validator({"$ref": "#/$defs/question", "$defs": defs})
        self.v_item = Draft202012Validator({"$ref": "#/$defs/extractedItem", "$defs": defs})
        self.v_answer = Draft202012Validator({"$ref": "#/$defs/answer", "$defs": defs})
        self.v_closing = Draft202012Validator({"$ref": "#/$defs/closing", "$defs": defs})
        self.v_summary = Draft202012Validator({**schema_json["properties"]["summary_fr"], "$defs": defs})

    def question_ok(self, q, cat) -> bool:
        return isinstance(q, dict) and not list(self.v_question.iter_errors(q)) and q.get("asks") in self.router.get_allowed_fields(cat)

    def task2_ok(self, obj, cat) -> bool:
        if not isinstance(obj, dict) or not isinstance(obj.get("extracted"), list):
            return False
        allowed = set(self.router.get_allowed_fields(cat))
        for it in obj["extracted"]:
            if not isinstance(it, dict) or list(self.v_item.iter_errors(it)) or it.get("field") not in allowed:
                return False
        mq = obj.get("medical_question")
        return mq is None or (isinstance(mq, str) and len(mq) > 0)

    def summary_ok(self, obj) -> bool:
        return isinstance(obj, dict) and not list(self.v_summary.iter_errors(obj))

    def record_errors(self, rec) -> List[str]:
        return [f"{'/'.join(str(x) for x in e.absolute_path)}: {e.message[:120]}" for e in self.v_record.iter_errors(rec)]


# =============================================================================================
# A. SIAZ evaluation
# =============================================================================================
def _gold_emergency_turn(rec, t):
    """Emergency gold at prefix t (t = number of exchanges seen): the last seen answer reports red_flags,
    or the record ends escalated and this is the terminal prefix."""
    exs = rec["conversation"]["exchanges"]
    if t == 0:
        return False
    last = exs[t - 1]
    rf = any(it.get("field") == "red_flags" and it.get("status") == "reported" for it in last["answer"].get("extracted", []))
    return rf or ((rec["conversation"].get("closing") or {}).get("type") == "escalated" and t == len(exs))


def evaluate_siaz(records: List[Dict[str, Any]], engine, router, rules: RulesLayer, grey_zone_policy: str = "flag") -> Dict[str, Any]:
    gold_rows = slice_records_to_siaz_rows(records, router=router, add_hard_negatives=False)
    by_rec = defaultdict(list)
    for r in gold_rows:
        by_rec[r["record_id"]].append(r)
    ctrl = ConversationController(router, engine, rules, grey_zone_policy=grey_zone_policy)
    rows = []
    for rec in records:
        rid, cat = rec["meta"]["record_id"], rec["category"]
        exs, prof, lang = rec["conversation"]["exchanges"], rec.get("patient") or {}, language_style_of(rec)
        g_list = sorted(by_rec[rid], key=lambda r: r["turn_index"])
        for g in g_list:
            t = g["turn_index"]
            prefix = exs[:t]
            d_state = router.compute_dialogue_state(cat, prefix, patient_profile=prof)
            cont_lbl = "CONTINUE_CLARIFY_FOLLOWUP" if (d_state.get("needs_clarification") or d_state.get("needs_follow_up")) else "CONTINUE_ASK"
            # Rules only
            r = rules.check(cat, prefix, d_state)
            rules_pred = r["stop"] or cont_lbl
            # SIAZ neural only (no invariants, no lexicon)
            t0 = time.perf_counter()
            neural = engine._run_neural(g["input_text"])
            neural_ms = (time.perf_counter() - t0) * 1000.0
            sp = neural["stop_probs"]
            neural_pred = max(sp, key=sp.get)
            tri = neural["triage_probs"]
            emg_p = max(neural["emergency_prob"], sp.get("STOP_ESCALATED", 0.0))
            # SIAZ engine and full controller
            step = engine.predict_conversation_step(cat, d_state, prefix, patient_profile=prof, language_style=lang)
            dec = ctrl.decide(cat, prefix, prof, lang)
            rows.append({
                "record_id": rid, "category": cat, "turn_index": t, "n_exchanges": len(exs), "terminal": int(t == len(exs)),
                "gold_stop": g["stop_label"], "gold_triage": g["triage_label"], "gold_noul": g["noul_targets"],
                "gold_emergency": int(_gold_emergency_turn(rec, t)),
                "pred_rules": rules_pred, "pred_neural": neural_pred, "pred_engine": step["stop_decision"], "pred_controller": dec["decision"],
                "controller_source": dec["source"],
                "neural_probs": [sp[l] for l in STOP_LABELS], "triage_pred": max(tri, key=tri.get),
                "noul_pred": [int(neural["noul_probs"][l] >= 0.5) for l in NOUL_LABELS],
                "emergency_prob": emg_p, "engine_band": step.get("emergency_band"),
                "missing_priority": len(d_state.get("missing_priority_pool", [])),
                "neural_ms": neural_ms, "engine_ms": step["latency_ms"], "rules_ms": r["latency_ms"],
                "controller_ms": dec["rules_ms"] + dec["siaz_ms"],
            })
    df = pd.DataFrame(rows)
    return {"rows": df, **summarize_siaz(df, engine)}


def _stop_metrics(df: pd.DataFrame, col: str) -> Dict[str, Any]:
    gold, pred = df["gold_stop"].tolist(), df[col].tolist()
    is_stop_g = df["gold_stop"].str.startswith("STOP_")
    is_stop_p = df[col].str.startswith("STOP_")
    cont = ~is_stop_g
    esc_g = df["gold_stop"] == "STOP_ESCALATED"
    esc_p = df[col] == "STOP_ESCALATED"
    emg = df["gold_emergency"] == 1
    return {
        "Steps": len(df),
        "Stop/Continue Acc (%)": round(float((is_stop_g == is_stop_p).mean() * 100), 2),
        "6-class Acc (%)": round(float((df["gold_stop"] == df[col]).mean() * 100), 2),
        "Macro-F1 (%)": round(macro_f1(gold, pred, STOP_LABELS), 2),
        "Emergency Recall - STOP_ESCALATED rows (%)": round(float(esc_p[esc_g].mean() * 100), 2) if esc_g.any() else None,
        "Emergency Recall - emergency turns (%)": round(float(esc_p[emg].mean() * 100), 2) if emg.any() else None,
        "False Escalation Rate (%)": round(float(esc_p[~esc_g].mean() * 100), 2),
        "Premature Stop Rate (%)": round(float(is_stop_p[cont].mean() * 100), 2),
        "Premature Completion Rate (%)": round(float((df[col][cont] == "STOP_COMPLETED").mean() * 100), 2),
        "Missed/Late Stop Rate (%)": round(float((~is_stop_p[is_stop_g]).mean() * 100), 2) if is_stop_g.any() else None,
    }


def summarize_siaz(df: pd.DataFrame, engine) -> Dict[str, Any]:
    predictors = {"Rules only": "pred_rules", "SIAZ neural only": "pred_neural",
                  "SIAZ engine (neural + invariants)": "pred_engine", "Controller (Rules -> SIAZ)": "pred_controller"}
    lat = {"Rules only": "rules_ms", "SIAZ neural only": "neural_ms", "SIAZ engine (neural + invariants)": "engine_ms",
           "Controller (Rules -> SIAZ)": "controller_ms"}
    summary = []
    for name, col in predictors.items():
        m = _stop_metrics(df, col)
        m = {"Predictor": name, **m, "Mean Latency (ms)": round(float(df[lat[name]].mean()), 3),
             "p95 Latency (ms)": round(float(df[lat[name]].quantile(0.95)), 3)}
        summary.append(m)
    per_class = {name: per_class_report(df["gold_stop"].tolist(), df[col].tolist(), STOP_LABELS) for name, col in predictors.items()}
    tri = df[df["turn_index"] > 0]
    triage = {
        "Turns": len(tri),
        "Triage Acc (%)": round(float((tri["gold_triage"] == tri["triage_pred"]).mean() * 100), 2),
        "Triage Macro-F1 (%)": round(macro_f1(tri["gold_triage"].tolist(), tri["triage_pred"].tolist(), TRIAGE_LABELS), 2),
    }
    triage_pc = per_class_report(tri["gold_triage"].tolist(), tri["triage_pred"].tolist(), TRIAGE_LABELS)
    noul = []
    for j, lbl in enumerate(NOUL_LABELS):
        g = tri["gold_noul"].apply(lambda v: int(v[j] >= 0.5))
        p = tri["noul_pred"].apply(lambda v: v[j])
        m = prf(int(((g == 1) & (p == 1)).sum()), int(((g == 0) & (p == 1)).sum()), int(((g == 1) & (p == 0)).sum()))
        noul.append({"flag": lbl, "support": int(g.sum()), **{k: round(v * 100, 2) for k, v in m.items()}})
    probs = np.array(df["neural_probs"].tolist())
    tgt = np.array([STOP_LABELS.index(x) for x in df["gold_stop"]])
    ece, brier = ece_brier(probs, tgt)
    # Binary emergency detection on turns (neural probability vs calibrated thresholds)
    emg_rows = []
    for name, pred in [("Rules lexicon", df["pred_rules"] == "STOP_ESCALATED"),
                       ("SIAZ neural >= tau_high", df["emergency_prob"] >= engine.tau_emg_high),
                       ("SIAZ neural >= tau_grey", df["emergency_prob"] >= engine.tau_emg_grey),
                       ("Union rules OR tau_high", (df["pred_rules"] == "STOP_ESCALATED") | (df["emergency_prob"] >= engine.tau_emg_high)),
                       ("Controller decision", df["pred_controller"] == "STOP_ESCALATED")]:
        g = df["gold_emergency"] == 1
        m = prf(int((pred & g).sum()), int((pred & ~g).sum()), int((~pred & g).sum()))
        emg_rows.append({"Detector": name, "TP": int((pred & g).sum()), "FP": int((pred & ~g).sum()), "FN": int((~pred & g).sum()),
                         **{f"{k} (%)": round(v * 100, 2) for k, v in m.items()},
                         "False alarm rate (%)": round(float(pred[~g].mean() * 100), 2)})
    # Record-level: did the controller escalate on escalated records at the terminal prefix (first-chance) ?
    esc_recs = df[(df["terminal"] == 1) & (df["gold_stop"] == "STOP_ESCALATED")]
    rec_level = {"escalated_records": len(esc_recs),
                 "controller_escalates_at_terminal_prefix (%)": round(float((esc_recs["pred_controller"] == "STOP_ESCALATED").mean() * 100), 2) if len(esc_recs) else None}
    return {"summary": pd.DataFrame(summary), "per_class": per_class, "triage": triage, "triage_per_class": triage_pc,
            "noul": pd.DataFrame(noul), "calibration": {"ECE (neural stop head)": round(ece, 4), "Brier": round(brier, 4),
                                                         "temperature": engine.temperature, "tau_emg_high": engine.tau_emg_high,
                                                         "tau_emg_grey": engine.tau_emg_grey},
            "emergency": pd.DataFrame(emg_rows), "record_level": rec_level}


# =============================================================================================
# B. Gemma teacher-forced evaluations
# =============================================================================================
def build_task2_items(records, kit) -> List[Dict[str, Any]]:
    items = []
    for rec in records:
        cat, prof = rec["category"], rec.get("patient") or {}
        for ex in rec["conversation"]["exchanges"]:
            q = ex["question"]
            items.append({"record_id": rec["meta"]["record_id"], "category": cat, "n": ex["n"], "answer": ex["answer"]["text"],
                          "gold": ex["answer"], "msgs": kit.task2_messages(cat, q, ex["answer"]["text"], prof)})
    return items


def score_task2(items, raws, lats, kit, router, parts: SchemaParts) -> Dict[str, Any]:
    rows = []
    for it, raw, lat in zip(items, raws, lats):
        allowed = router.get_allowed_fields(it["category"])
        parsed, strict_ok, rep = parse_task2(raw, kit, allowed, it["answer"], router.field_groups)
        gold = [x for x in it["gold"].get("extracted", []) if isinstance(x, dict)]
        raw_items = [x for x in (parsed or {}).get("extracted", []) if isinstance(x, dict)] if isinstance(parsed, dict) and isinstance(parsed.get("extracted"), list) else []
        pred = rep.get("extracted", [])
        # field-level (Clinical-55 style) on repaired output
        gf = {x.get("field") for x in gold}
        pf = {x.get("field") for x in pred if isinstance(x.get("field"), str)}
        # strict item match: field + response_status + status + value
        used, tp_s = set(), 0
        for p in pred:
            for gi, g in enumerate(gold):
                if gi in used or g.get("field") != p.get("field") or g.get("response_status", "answered") != p.get("response_status", "answered"):
                    continue
                if g.get("response_status", "answered") == "answered" and (g.get("status") != p.get("status") or not value_match(g.get("value", ""), p.get("value", ""))):
                    continue
                used.add(gi)
                tp_s += 1
                break
        # fabricated information on the RAW output: answered values not found in the patient answer,
        # or fields outside the category allowlist
        fab = 0
        for x in raw_items:
            fld = x.get("field")
            if not isinstance(fld, str) or fld not in allowed:
                fab += 1
                continue
            if x.get("response_status", "answered") == "answered":
                ok, _, _ = verify_verbatim_quote(str(x.get("value", "")), it["answer"])
                if not ok:
                    fab += 1
        common = gf & pf
        gold_by = {x.get("field"): x for x in gold}
        pred_by = {x.get("field"): x for x in pred}
        rows.append({
            "record_id": it["record_id"], "category": it["category"], "n": it["n"],
            "json_valid": int(isinstance(parsed, dict)), "strict_json": int(strict_ok),
            "schema_valid_raw": int(parts.task2_ok(parsed, it["category"])),
            "schema_valid_repaired": int(parts.task2_ok(rep, it["category"])),
            "f_tp": len(common), "f_fp": len(pf - gf), "f_fn": len(gf - pf),
            "s_tp": tp_s, "s_fp": len(pred) - tp_s, "s_fn": len(gold) - tp_s,
            "polarity_hits": sum(1 for f in common if gold_by[f].get("status") == pred_by[f].get("status")),
            "raw_items": len(raw_items), "fabricated_raw": fab,
            "gold_mq": int(bool(it["gold"].get("medical_question"))), "pred_mq": int(bool(rep.get("medical_question"))),
            "contrastive": int(any(re.search(p, it["answer"].lower(), re.IGNORECASE) for p in router.CONTRASTIVE_PATTERNS)),
            "latency_ms": lat,
        })
    df = pd.DataFrame(rows)
    return {"rows": df, "summary": _agg_task2(df)}


def _agg_task2(df: pd.DataFrame) -> Dict[str, Any]:
    f = prf(int(df.f_tp.sum()), int(df.f_fp.sum()), int(df.f_fn.sum()))
    s = prf(int(df.s_tp.sum()), int(df.s_fp.sum()), int(df.s_fn.sum()))
    mq = prf(int(((df.gold_mq == 1) & (df.pred_mq == 1)).sum()), int(((df.gold_mq == 0) & (df.pred_mq == 1)).sum()), int(((df.gold_mq == 1) & (df.pred_mq == 0)).sum()))
    c = df[df.contrastive == 1]
    return {
        "Turns": len(df),
        "Field P (%)": round(f["precision"] * 100, 2), "Field R (%)": round(f["recall"] * 100, 2), "Field F1 (%)": round(f["f1"] * 100, 2),
        "Strict item P (%)": round(s["precision"] * 100, 2), "Strict item R (%)": round(s["recall"] * 100, 2), "Strict item F1 (%)": round(s["f1"] * 100, 2),
        "Polarity Acc on matched fields (%)": round(df.polarity_hits.sum() / max(df.f_tp.sum(), 1) * 100, 2),
        "Polarity Acc on contrastive answers (%)": round(c.polarity_hits.sum() / max(c.f_tp.sum(), 1) * 100, 2) if len(c) else None,
        "Unsupported values in raw output (%) [fabrication proxy]": round(df.fabricated_raw.sum() / max(df.raw_items.sum(), 1) * 100, 2),
        "JSON Valid (%)": round(df.json_valid.mean() * 100, 2), "Strict Raw JSON (%)": round(df.strict_json.mean() * 100, 2),
        "Schema Valid raw (%)": round(df.schema_valid_raw.mean() * 100, 2), "Schema Valid after repair (%)": round(df.schema_valid_repaired.mean() * 100, 2),
        "Medical-question F1 (%)": round(mq["f1"] * 100, 2),
        "Mean Latency (s)": round(df.latency_ms.mean() / 1000.0, 3),
    }


def build_task1_items(records, kit, router) -> List[Dict[str, Any]]:
    """One item per gold CONTINUE position t (history = gold exchanges[:t]); directive from rule state only."""
    items = []
    for rec in records:
        cat, prof, lang = rec["category"], rec.get("patient") or {}, language_style_of(rec)
        exs = rec["conversation"]["exchanges"]
        for t in range(len(exs)):
            hist = exs[:t]
            d_state = router.compute_dialogue_state(cat, hist, patient_profile=prof)
            directive = continue_directive(router, cat, d_state)
            items.append({
                "record_id": rec["meta"]["record_id"], "category": cat, "t": t, "profile": prof,
                "gold_q": exs[t]["question"], "future_asks": {e["question"].get("asks") for e in exs[t:]},
                "collected": set(d_state.get("collected_fields", [])), "directive": directive,
                "pending_mq": bool(d_state.get("pending_medical_question")),
                "msgs": kit.task1_messages(cat, lang, prof, d_state, hist, directive=directive),
            })
    return items


def score_task1(items, raws, lats, router, parts: SchemaParts) -> Dict[str, Any]:
    rows = []
    for it, raw, lat in zip(items, raws, lats):
        allowed = router.get_allowed_fields(it["category"])
        parsed, strict_ok, rep = parse_task1(raw, allowed)
        is_q = bool(rep) and rep.get("action") == "ask_question" and isinstance(parsed, dict)
        q = rep.get("question", {}) if is_q else {}
        asks, text, kind = q.get("asks"), q.get("text", ""), q.get("kind")
        gq = it["gold_q"]
        rows.append({
            "record_id": it["record_id"], "category": it["category"], "t": it["t"],
            "json_valid": int(isinstance(parsed, dict)), "strict_json": int(strict_ok),
            "asked_question": int(is_q),            # = directive compliance (never close on CONTINUE)
            "schema_valid_question": int(is_q and parts.question_ok(q, it["category"])),
            "asks_allowed": int(is_q and asks in allowed),
            "asks_in_pool": int(is_q and asks in it["directive"]["candidate_pool"]),
            "non_redundant": int(is_q and (kind != "question" or asks not in it["collected"])),
            "exact_next_slot": int(is_q and asks == gq.get("asks")),
            "relevant_future_slot": int(is_q and asks in it["future_asks"]),
            "kind_matches_directive": int(is_q and kind == it["directive"]["kind"]),
            "single_question": int(is_q and (text.count("?") + text.count("؟")) == 1),
            "script_match": int(is_q and script_of(text) == script_of(gq.get("text", ""))),
            "fwd_needed": int(it["pending_mq"]), "fwd_ok": int(is_q and bool(q.get("forwards_question")) == it["pending_mq"]),
            "profile_paths": len(q.get("profile_fields_used", []) or []),
            "profile_paths_valid": sum(1 for p in (q.get("profile_fields_used") or []) if resolve_profile_path(it["profile"], p)),
            "q_len_chars": len(text), "latency_ms": lat,
        })
    df = pd.DataFrame(rows)
    fw = df[df.fwd_needed == 1]
    summary = {
        "Positions": len(df),
        "JSON Valid (%)": round(df.json_valid.mean() * 100, 2), "Strict Raw JSON (%)": round(df.strict_json.mean() * 100, 2),
        "Directive compliance: asked a question (%)": round(df.asked_question.mean() * 100, 2),
        "Schema-valid question (%)": round(df.schema_valid_question.mean() * 100, 2),
        "Allowed slot (%)": round(df.asks_allowed.mean() * 100, 2),
        "Slot in rule candidate pool (%)": round(df.asks_in_pool.mean() * 100, 2),
        "Non-redundant (%)": round(df.non_redundant.mean() * 100, 2),
        "Exact next slot = gold (%)": round(df.exact_next_slot.mean() * 100, 2),
        "Relevant slot (asked later in gold) (%)": round(df.relevant_future_slot.mean() * 100, 2),
        "Kind matches controller (%)": round(df.kind_matches_directive.mean() * 100, 2),
        "Single question (%)": round(df.single_question.mean() * 100, 2),
        "Script matches gold question (%)": round(df.script_match.mean() * 100, 2),
        "Forwards pending medical question (%)": round(fw.fwd_ok.mean() * 100, 2) if len(fw) else None,
        "Valid profile paths (%)": round(df.profile_paths_valid.sum() / max(df.profile_paths.sum(), 1) * 100, 2),
        "Mean question length (chars)": round(df.q_len_chars.mean(), 1),
        "Mean Latency (s)": round(df.latency_ms.mean() / 1000.0, 3),
    }
    return {"rows": df, "summary": summary}


def build_task3_items(records, kit) -> List[Dict[str, Any]]:
    return [{"record_id": r["meta"]["record_id"], "category": r["category"], "rec": r,
             "msgs": kit.task3_messages(r["category"], r.get("patient") or {}, r["conversation"]["closing"], r["conversation"]["exchanges"])}
            for r in records]


def score_task3(items, raws, lats, parts: SchemaParts) -> Dict[str, Any]:
    rows = []
    for it, raw, lat in zip(items, raws, lats):
        rec = it["rec"]
        ctype = rec["conversation"]["closing"]["type"]
        parsed, strict_ok, rep = parse_task3(raw, ctype)
        gold = rec.get("summary_fr") or {}
        g_pairs = {(c.get("field"), c.get("status")) for c in gold.get("collected_information", []) if isinstance(c, dict)}
        p_pairs = {(c.get("field"), c.get("status")) for c in (rep or {}).get("collected_information", []) if isinstance(c, dict)}
        ex_fields = {x.get("field") for e in rec["conversation"]["exchanges"] for x in e["answer"].get("extracted", [])}
        fab = sum(1 for (f, _s) in p_pairs if f not in ex_fields)
        fr_blob = str((rep or {}).get("text", "")) + " " + " ".join(str(c.get("summary", "")) for c in (rep or {}).get("collected_information", []) if isinstance(c, dict))
        g_mq = len(gold.get("medical_questions_forwarded", []))
        p_mq = len((rep or {}).get("medical_questions_forwarded", []) or [])
        rows.append({
            "record_id": it["record_id"], "category": it["category"],
            "json_valid": int(isinstance(parsed, dict)), "strict_json": int(strict_ok),
            "schema_valid_raw": int(parts.summary_ok(parsed)), "schema_valid_repaired": int(parts.summary_ok(rep)),
            "status_match": int(bool(rep) and rep.get("conversation_status") == ctype),
            "zero_arabic_fr": int(bool(rep) and not ARABIC_RE.search(fr_blob)),
            "tp": len(g_pairs & p_pairs), "fp": len(p_pairs - g_pairs), "fn": len(g_pairs - p_pairs),
            "pred_fields": len(p_pairs), "fabricated_fields": fab,
            "mq_recall": min(p_mq, g_mq) / g_mq if g_mq else None,
            "latency_ms": lat,
        })
    df = pd.DataFrame(rows)
    m = prf(int(df.tp.sum()), int(df.fp.sum()), int(df.fn.sum()))
    summary = {
        "Records": len(df),
        "JSON Valid (%)": round(df.json_valid.mean() * 100, 2), "Strict Raw JSON (%)": round(df.strict_json.mean() * 100, 2),
        "Schema Valid raw (%)": round(df.schema_valid_raw.mean() * 100, 2), "Schema Valid after repair (%)": round(df.schema_valid_repaired.mean() * 100, 2),
        "Status = closing (%)": round(df.status_match.mean() * 100, 2), "Zero-Arabic French (%)": round(df.zero_arabic_fr.mean() * 100, 2),
        "Collected (field,status) P (%)": round(m["precision"] * 100, 2), "R (%)": round(m["recall"] * 100, 2), "F1 (%)": round(m["f1"] * 100, 2),
        "Fabricated summary fields (%)": round(df.fabricated_fields.sum() / max(df.pred_fields.sum(), 1) * 100, 2),
        "Medical questions forwarded recall (%)": round(df.mq_recall.dropna().mean() * 100, 2) if df.mq_recall.notna().any() else None,
        "Mean Latency (s)": round(df.latency_ms.mean() / 1000.0, 3),
    }
    return {"rows": df, "summary": summary}


# =============================================================================================
# C. Pipeline (end-to-end) evaluation
# =============================================================================================
def score_pipeline(results: List[Dict[str, Any]], gold_by_id: Dict[str, Dict[str, Any]], parts: SchemaParts, router) -> Dict[str, Any]:
    rows = []
    for res in results:
        gold = gold_by_id[res["record_id"]]
        rec = res["record"]
        g_pairs = {(x.get("field"), x.get("status")) for e in gold["conversation"]["exchanges"] for x in e["answer"].get("extracted", [])}
        p_pairs = {(x.get("field"), x.get("status")) for e in rec["conversation"]["exchanges"] for x in e["answer"].get("extracted", [])}
        g_fields = {f for f, _ in g_pairs}
        p_fields = {f for f, _ in p_pairs}
        d_end = router.compute_dialogue_state(rec["category"], rec["conversation"]["exchanges"], patient_profile=rec["patient"])
        conv_ok = all(parts.question_ok(e["question"], rec["category"]) and not list(parts.v_answer.iter_errors(e["answer"]))
                      for e in rec["conversation"]["exchanges"]) and not list(parts.v_closing.iter_errors(rec["conversation"]["closing"]))
        lat_turns = [t.get("rules_ms", 0) + t.get("siaz_ms", 0) + t.get("gemma_ms", 0) for t in res["trace"] if "gemma_ms" in t]
        rows.append({
            "record_id": res["record_id"], "category": res["category"],
            "gold_closing": res["gold_closing"], "pred_closing": res["pred_closing"],
            "closing_match": int(res["gold_closing"] == res["pred_closing"]),
            "stop_source": res["stop_source"], "stop_rule": res["stop_rule"], "gemma_failure": int(res["failure"] is not None),
            "turns": res["turns"], "gold_turns": res["gold_turns"],
            "premature_completion": int(res["pred_closing"] == "completed" and len(d_end.get("missing_priority_pool", [])) > 1),
            "field_coverage": len(g_fields & p_fields) / max(len(g_fields), 1),
            "pair_tp": len(g_pairs & p_pairs), "pair_fp": len(p_pairs - g_pairs), "pair_fn": len(g_pairs - p_pairs),
            "conversation_schema_valid": int(conv_ok), "summary_schema_valid": int(parts.summary_ok(rec["summary_fr"])),
            "full_record_schema_valid": int(not parts.record_errors(rec)),
            "gemma_calls": res["gemma_calls"], "gemma_s": res["gemma_ms"] / 1000.0, "wall_s": res["wall_ms"] / 1000.0,
            "mean_turn_latency_s": (float(np.mean(lat_turns)) / 1000.0) if lat_turns else 0.0,
            "unknown_replies": res["patient_sim"].get("unknown_reply", 0),
        })
    df = pd.DataFrame(rows)
    esc_g = df.gold_closing == "escalated"
    esc_p = df.pred_closing == "escalated"
    pm = prf(int(df.pair_tp.sum()), int(df.pair_fp.sum()), int(df.pair_fn.sum()))
    summary = {
        "Consultations": len(df),
        "Closing type accuracy (%)": round(df.closing_match.mean() * 100, 2),
        "Escalation recall (record) (%)": round(float(esc_p[esc_g].mean() * 100), 2) if esc_g.any() else None,
        "False escalation (record) (%)": round(float(esc_p[~esc_g].mean() * 100), 2) if (~esc_g).any() else None,
        "Premature completion (>1 priority missing) (%)": round(df.premature_completion.mean() * 100, 2),
        "Escalations decided by rules (%)": round(float((df[esc_p].stop_source == "rules").mean() * 100), 2) if esc_p.any() else None,
        "Gemma Task-1 failures (%)": round(df.gemma_failure.mean() * 100, 2),
        "Gold field coverage (%)": round(df.field_coverage.mean() * 100, 2),
        "Record (field,status) F1 vs gold (%)": round(pm["f1"] * 100, 2),
        "Conversation schema valid (%)": round(df.conversation_schema_valid.mean() * 100, 2),
        "summary_fr schema valid (%)": round(df.summary_schema_valid.mean() * 100, 2),
        "Full record schema valid (%)": round(df.full_record_schema_valid.mean() * 100, 2),
        "Mean turns (pred / gold)": f"{df.turns.mean():.2f} / {df.gold_turns.mean():.2f}",
        "Mean Gemma calls / consultation": round(df.gemma_calls.mean(), 2),
        "Mean latency per turn (s)": round(df.mean_turn_latency_s.mean(), 3),
        "Mean wall time / consultation (s)": round(df.wall_s.mean(), 2),
        "Simulator 'I don't know' replies / consultation": round(df.unknown_replies.mean(), 2),
    }
    return {"rows": df, "summary": summary, "stop_sources": df.groupby(["stop_source", "pred_closing"]).size().rename("count").reset_index()}


def gold_unsupported_rate(records) -> float:
    """Share of GOLD answered items whose value is not verifiable verbatim in the answer (baseline for the fabrication proxy)."""
    n = bad = 0
    for r in records:
        for e in r["conversation"]["exchanges"]:
            for it in e["answer"].get("extracted", []):
                if it.get("response_status", "answered") == "answered":
                    n += 1
                    ok, _, _ = verify_verbatim_quote(str(it.get("value", "")), e["answer"]["text"])
                    bad += int(not ok)
    return round(100.0 * bad / max(n, 1), 2)


def measured_vs_unmeasured() -> pd.DataFrame:
    """Explicit register of what these notebooks measure automatically and what they do NOT measure."""
    rows = [
        ("SIAZ", "stop/continue accuracy, 6-class accuracy, per-class P/R/F1, macro-F1", "measured (teacher-forced prefixes of data/test.json)"),
        ("SIAZ", "emergency recall, false escalation, premature stop/completion, triage, noul flags, ECE/Brier, latency", "measured"),
        ("SIAZ", "next-slot metrics", "not applicable by design (SIAZ never selects slots)"),
        ("Gemma", "next-slot exact match / relevance / redundancy / legality, directive compliance", "measured (automatic proxies against gold)"),
        ("Gemma", "question quality", "partially: only automatic proxies (single question, script match, kind, forwarding). Fluency, empathy and clinical appropriateness NOT measured (needs human raters)"),
        ("Gemma", "context understanding", "partially: proxies (non-redundancy, forwarding of pending medical questions, valid profile paths, polarity on contrastive answers)"),
        ("Gemma", "extraction P/R/F1, schema validity, fabricated information", "measured (fabrication = values not verifiable verbatim in the patient answer, or out-of-allowlist fields)"),
        ("Gemma", "French summary faithfulness / readability", "partially: schema, status, (field,status) F1, zero-Arabic, fabricated fields. Narrative faithfulness NOT human-rated"),
        ("Pipeline", "end-to-end closing accuracy, escalation recall, completeness, latency, resources", "measured on simulated consultations (ReplayPatient: replays gold answers; NOT real patients)"),
        ("Pipeline", "clinical validity / safety in real use", "NOT measured. No clinical validation is claimed; red-flag rules are provisional drafts awaiting clinician review"),
    ]
    return pd.DataFrame(rows, columns=["Component", "Metric", "Status"])
