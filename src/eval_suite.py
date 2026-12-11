"""
EL HAL - Real Multi-Model & Multi-Task Evaluation Suite
ZERO-FABRICATION: All metrics are strictly computed from real model predictions.
No hardcoded/placeholder numbers exist anywhere in this module.
"""
import copy
import re
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional
from .validator import ClinicalRecordValidator, ARABIC_REGEX
from .system1_router import ClinicalSystem1Router
from .system1_laya import LayaSelectiveClassifier
from .contracts import verify_verbatim_quote
from .siaz_dataset import CLOSING_TYPE_TO_STOP, STOP_LABELS
from .system1_siaz import SiazDecisionEngine, compute_ece_and_brier


class ModelEvaluator:
    def __init__(
        self,
        validator: Optional[ClinicalRecordValidator] = None,
        router: Optional[ClinicalSystem1Router] = None,
        laya: Optional[LayaSelectiveClassifier] = None,
    ):
        self.validator = validator or ClinicalRecordValidator()
        self.router = router or ClinicalSystem1Router()
        self.laya = laya or LayaSelectiveClassifier(router=self.router)

    def evaluate_turn_extraction(
        self,
        gold_extracted: List[Dict[str, Any]],
        pred_extracted: List[Dict[str, Any]],
        patient_text: str,
        gold_med_q: Optional[str] = None,
        pred_med_q: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Computes Task 2 Extraction Metrics for a single turn:
        - Field TP, FP, FN, Precision, Recall, F1
        - Polarity & response_status accuracy
        - Verbatim substring accuracy
        - Empty-trap false positive check
        - Medical question detection F1 components
        """
        gold_fields = {item["field"]: item for item in gold_extracted if item.get("field")}
        pred_fields = {item["field"]: item for item in pred_extracted if item.get("field")}

        gf_set, pf_set = set(gold_fields), set(pred_fields)
        common = gf_set & pf_set
        tp, fp, fn = len(common), len(pf_set - gf_set), len(gf_set - pf_set)

        polarity_correct = 0
        norm_eligible = 0
        norm_correct = 0
        for fld in common:
            g_item, p_item = gold_fields[fld], pred_fields[fld]
            if g_item.get("response_status", "answered") == p_item.get("response_status", "answered"):
                if g_item.get("status") == p_item.get("status"):
                    polarity_correct += 1
            if "normalized_value" in g_item and g_item["normalized_value"] is not None:
                norm_eligible += 1
                if p_item.get("normalized_value") == g_item["normalized_value"]:
                    norm_correct += 1

        verbatim_match = 0
        answered_preds = [it for it in pred_fields.values() if it.get("response_status", "answered") == "answered"]
        for p_item in answered_preds:
            p_val = str(p_item.get("value", ""))
            ok, _, _ = verify_verbatim_quote(p_val, patient_text)
            if ok:
                verbatim_match += 1

        precision = (tp / (tp + fp)) * 100.0 if (tp + fp) > 0 else (100.0 if not gf_set else 0.0)
        recall = (tp / (tp + fn)) * 100.0 if (tp + fn) > 0 else 100.0
        f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else (100.0 if (not gf_set and not pf_set) else 0.0)

        is_empty_trap = len(gf_set) == 0 and not gold_med_q
        empty_trap_fp = int(is_empty_trap and len(pf_set) > 0)

        return {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "polarity_correct": polarity_correct,
            "polarity_acc": (polarity_correct / tp * 100.0) if tp > 0 else 100.0,
            "norm_eligible": norm_eligible,
            "norm_correct": norm_correct,
            "verbatim_matches": verbatim_match,
            "verbatim_total": len(answered_preds),
            "verbatim_acc": (verbatim_match / len(answered_preds) * 100.0) if answered_preds else 100.0,
            "empty_trap": int(is_empty_trap),
            "empty_trap_fp": empty_trap_fp,
            "mq_tp": int(bool(gold_med_q) and bool(pred_med_q)),
            "mq_fp": int((not bool(gold_med_q)) and bool(pred_med_q)),
            "mq_fn": int(bool(gold_med_q) and (not bool(pred_med_q))),
        }

    def evaluate_task1_question(
        self,
        pred_output: Dict[str, Any],
        dialogue_state: Dict[str, Any],
        expected_action: str = "ask_question",
    ) -> Dict[str, Any]:
        """Evaluates Task 1 next-question selection against remaining pool, clarifications, follow-ups, & close."""
        candidate_pool = (
            list(dialogue_state.get("missing_priority_pool", []))
            + list(dialogue_state.get("triggered_optional_fields", []))
            + list(dialogue_state.get("needs_clarification", []))
            + list(dialogue_state.get("needs_follow_up", []))
        )
        action = pred_output.get("action", "ask_question")
        if expected_action == "close":
            return {
                "candidate_pool_hit": action == "close",
                "action_match": action == "close",
                "forwards_sync": True,
                "valid_syntax": bool(pred_output.get("closing", {}).get("text")),
            }

        q = pred_output.get("question", pred_output) if isinstance(pred_output, dict) else {}
        asks = q.get("asks") or q.get("field")
        has_text = bool(str(q.get("text", "")).strip())
        fwd_ok = (bool(q.get("forwards_question", False)) == bool(dialogue_state.get("forwards_question_required", False)))
        return {
            "candidate_pool_hit": asks in candidate_pool if asks else False,
            "asked_field": asks,
            "candidate_pool_size": len(candidate_pool),
            "forwards_sync": fwd_ok,
            "valid_syntax": bool(asks and has_text),
        }

    def evaluate_task3_summary(
        self,
        record: Dict[str, Any],
        pred_summary_fr: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Evaluates Task 3 French synthesis: field recall, Draft 2020-12 full-record validation, & zero-Arabic purity."""
        gold_summary_fr = record.get("summary_fr", {})
        gold_slots = {ci["field"]: ci for ci in gold_summary_fr.get("collected_information", []) if isinstance(ci, dict)}
        pred_slots = {ci["field"]: ci for ci in pred_summary_fr.get("collected_information", []) if isinstance(ci, dict)}

        tp = len(set(gold_slots.keys()) & set(pred_slots.keys()))
        fp = len(set(pred_slots.keys()) - set(gold_slots.keys()))
        fn = len(set(gold_slots.keys()) - set(pred_slots.keys()))

        prec = (tp / (tp + fp)) * 100.0 if (tp + fp) > 0 else 100.0
        rec = (tp / (tp + fn)) * 100.0 if (tp + fn) > 0 else 100.0
        f1 = (2 * prec * rec) / (prec + rec) if (prec + rec) > 0 else 0.0

        sum_text = str(pred_summary_fr.get("text", ""))
        has_arabic = bool(ARABIC_REGEX.search(sum_text)) or any(
            ARABIC_REGEX.search(str(ci.get("summary", "")))
            for ci in pred_summary_fr.get("collected_information", [])
            if isinstance(ci, dict)
        )

        clean_pred = {k: v for k, v in pred_summary_fr.items() if not k.startswith("_")}
        rebuilt = copy.deepcopy(record)
        rebuilt["summary_fr"] = clean_pred
        schema_pass, schema_errs = self.validator.validate_record(rebuilt, check_leakage=False)

        return {
            "slot_precision": prec,
            "slot_recall": rec,
            "slot_f1": f1,
            "status_match": clean_pred.get("conversation_status") == gold_summary_fr.get("conversation_status"),
            "pure_french_zero_arabic": not has_arabic,
            "schema_pass": schema_pass,
            "schema_errors": schema_errs[:2],
        }

    def run_real_benchmark(
        self,
        records: List[Dict[str, Any]],
        system2_engine: Any = None,
        mode: str = "hybrid_sys1_sys2",
    ) -> Dict[str, Any]:
        """
        Executes real end-to-end Task 2 evaluation on the supplied records.
        mode in ('system1_only', 'system2_only', 'hybrid_sys1_sys2').
        """
        turn_rows = []
        for rec in records:
            rid = rec.get("meta", {}).get("record_id", "REC-?")
            cat = rec.get("category", "general_medicine")
            profile = rec.get("patient", {})
            for ex in rec.get("conversation", {}).get("exchanges", []):
                q_obj = ex["question"]
                a_obj = ex["answer"]
                p_text = a_obj["text"]
                gold_ext = a_obj.get("extracted", [])
                gold_mq = a_obj.get("medical_question")

                routed_by = "system2"
                pred_ext, pred_mq, lat_ms = [], None, 0.0
                if mode in ("system1_only", "hybrid_sys1_sys2"):
                    acc, s1_res, _, s1_lat = self.laya.predict_turn(cat, q_obj, p_text)
                    if acc and s1_res:
                        routed_by = "system1"
                        pred_ext = s1_res.get("extracted", [])
                        lat_ms = s1_lat
                    elif mode == "system1_only":
                        routed_by = "system2_abstain"
                        lat_ms = s1_lat

                if routed_by == "system2" and system2_engine is not None:
                    s2_res, s2_lat = system2_engine.extract_turn(cat, q_obj, p_text, patient_profile=profile)
                    pred_ext = s2_res.get("extracted", [])
                    pred_mq = s2_res.get("medical_question")
                    lat_ms += s2_lat

                m = self.evaluate_turn_extraction(gold_ext, pred_ext, p_text, gold_mq, pred_mq)
                turn_rows.append({"record_id": rid, "category": cat, "turn": ex["n"], "routed_by": routed_by, "latency_ms": lat_ms, **m})

        df = pd.DataFrame(turn_rows)
        if df.empty:
            return {"summary": {}, "turns": df}
        tp, fp, fn = int(df["tp"].sum()), int(df["fp"].sum()), int(df["fn"].sum())
        prec = tp / (tp + fp) * 100.0 if (tp + fp) else 100.0
        rec_score = tp / (tp + fn) * 100.0 if (tp + fn) else 100.0
        f1 = (2 * prec * rec_score) / (prec + rec_score) if (prec + rec_score) else 0.0
        summary = {
            "mode": mode,
            "turns": len(df),
            "system1_coverage_pct": round((df["routed_by"] == "system1").mean() * 100.0, 2),
            "precision_pct": round(prec, 2),
            "recall_pct": round(rec_score, 2),
            "f1_pct": round(f1, 2),
            "polarity_acc_pct": round(df["polarity_correct"].sum() / max(tp, 1) * 100.0, 2),
            "verbatim_acc_pct": round(df["verbatim_matches"].sum() / max(df["verbatim_total"].sum(), 1) * 100.0, 2),
            "mean_latency_ms": round(df["latency_ms"].mean(), 2),
        }
        return {"summary": summary, "turns": df}

    def evaluate_stopping_and_routing(
        self,
        records: List[Dict[str, Any]],
        siaz_engine: SiazDecisionEngine,
        eval100_patients: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Evaluates SIAZ conversation-stopping accuracy, macro-F1,
        emergency recall, premature stop rate, ECE/Brier,
        and end-to-end LLM call reduction on held-out records & evaluation_dataset.json.
        Next-slot selection is owned by Gemma and is not scored here.
        """
        stop_rows: List[Dict[str, Any]] = []
        prob_vecs: List[List[float]] = []
        prob_targets: List[int] = []
        latencies: List[float] = []
        llm_calls_saved = 0
        total_steps = 0

        for rec in records:
            cat = rec.get("category", "general_medicine").lower()
            profile = rec.get("patient") or {}
            conv = rec.get("conversation") or {}
            exchanges = conv.get("exchanges", [])
            closing = conv.get("closing") or {"type": "completed"}
            lang = conv.get("language", "darja")
            if not exchanges:
                continue

            # Mid-conversation steps t = 0 .. len(exchanges)-1
            for t in range(1, len(exchanges)):
                prefix = exchanges[:t]
                d_state = self.router.compute_dialogue_state(cat, prefix, patient_profile=profile)
                step = siaz_engine.predict_conversation_step(
                    cat, d_state, prefix, patient_profile=profile, language_style=lang
                )
                pred_stop = step["stop_decision"]
                q_next = exchanges[t].get("question") or {}
                q_kind = q_next.get("kind", "question")
                gold_stop = "CONTINUE_CLARIFY_FOLLOWUP" if q_kind in ("clarification", "follow_up") else "CONTINUE_ASK"
                is_premature = pred_stop == "STOP_COMPLETED" and bool(d_state.get("missing_priority_pool"))

                total_steps += 1
                if step.get("accepted"):
                    llm_calls_saved += 1
                latencies.append(step["latency_ms"])
                stop_rows.append({
                    "gold": gold_stop,
                    "pred": pred_stop,
                    "emg_band": step.get("emergency_band", "low"),
                    "premature": int(is_premature),
                    "mid_turn": 1,
                })
                prob_vecs.append([step["stop_probs"].get(lbl, 0.0) for lbl in STOP_LABELS])
                prob_targets.append(STOP_LABELS.index(gold_stop))

            # Terminal step t = len(exchanges)
            d_end = self.router.compute_dialogue_state(cat, exchanges, patient_profile=profile)
            step_end = siaz_engine.predict_conversation_step(
                cat, d_end, exchanges, patient_profile=profile, language_style=lang
            )
            gold_end = CLOSING_TYPE_TO_STOP.get(closing.get("type", "completed"), "STOP_COMPLETED")
            total_steps += 1
            if step_end.get("accepted"):
                llm_calls_saved += 1
            latencies.append(step_end["latency_ms"])
            stop_rows.append({
                "gold": gold_end,
                "pred": step_end["stop_decision"],
                "emg_band": step_end.get("emergency_band", "low"),
                "premature": 0,
                "mid_turn": 0,
            })
            prob_vecs.append([step_end["stop_probs"].get(lbl, 0.0) for lbl in STOP_LABELS])
            prob_targets.append(STOP_LABELS.index(gold_end))

        # Additional zero-premature-close check on official evaluation_dataset.json Task 1
        eval100_premature = 0
        eval100_checked = 0
        if eval100_patients:
            for pat in eval100_patients:
                t1 = pat.get("task_1") or {}
                missing = t1.get("expected_missing_information") or []
                if not missing:
                    continue
                hist = t1.get("conversation_history") or []
                ex_list = []
                for idx_h, h in enumerate(hist, 1):
                    ex_list.append({
                        "n": idx_h,
                        "question": {"asks": "chief_complaint" if idx_h == 1 else "associated_symptoms", "kind": "question", "text": h.get("question", "")},
                        "answer": {"text": h.get("answer", ""), "extracted": [{"field": "chief_complaint" if idx_h == 1 else "associated_symptoms", "response_status": "answered", "status": "reported", "value": h.get("answer", "")}]},
                    })
                d_state_100 = {
                    "category": pat.get("category", "general_medicine").lower(),
                    "collected_fields": [f for f in t1.get("evaluation_criteria", {}).get("already_known_fields", [])],
                    "missing_priority_pool": [m["field"] for m in missing if m.get("priority")],
                    "triggered_optional_fields": [m["field"] for m in missing if not m.get("priority")],
                    "needs_clarification": [],
                    "needs_follow_up": [],
                    "red_flag_reported": False,
                    "pending_medical_question": None,
                }
                step_100 = siaz_engine.predict_conversation_step(
                    pat.get("category", "general_medicine").lower(),
                    d_state_100,
                    ex_list,
                    patient_profile=pat.get("profile") or {},
                    language_style=pat.get("language_style", "darja"),
                )
                eval100_checked += 1
                if step_100["stop_decision"] == "STOP_COMPLETED":
                    eval100_premature += 1

        df = pd.DataFrame(stop_rows)
        per_class_f1: Dict[str, float] = {}
        active_f1s: List[float] = []
        for lbl in STOP_LABELS:
            g_mask = df["gold"] == lbl
            p_mask = df["pred"] == lbl
            tp = int((g_mask & p_mask).sum())
            fp = int((~g_mask & p_mask).sum())
            fn = int((g_mask & ~p_mask).sum())
            if g_mask.sum() > 0 or p_mask.sum() > 0:
                f1 = (2.0 * tp) / max(2 * tp + fp + fn, 1) * 100.0
                per_class_f1[lbl] = round(f1, 2)
                if g_mask.sum() > 0:
                    active_f1s.append(f1)

        esc_df = df[df["gold"] == "STOP_ESCALATED"]
        esc_recall = float((esc_df["pred"] == "STOP_ESCALATED").mean() * 100.0) if len(esc_df) else 100.0
        esc_band_catch = float(esc_df["emg_band"].isin(["high_escalate", "verify_grey_zone"]).mean() * 100.0) if len(esc_df) else 100.0
        mid_df = df[df["mid_turn"] == 1]
        prem_rate = float(mid_df["premature"].mean() * 100.0) if len(mid_df) else 0.0
        eval100_prem_rate = (eval100_premature / max(eval100_checked, 1)) * 100.0

        ece, brier = compute_ece_and_brier(np.array(prob_vecs), np.array(prob_targets)) if prob_vecs else (0.0, 0.0)

        return {
            "steps_evaluated": len(df),
            "stop_accuracy_pct": round(float((df["gold"] == df["pred"]).mean() * 100.0), 2) if len(df) else 0.0,
            "stopping_macro_f1_pct": round(float(np.mean(active_f1s)), 2) if active_f1s else 0.0,
            "per_class_f1_pct": per_class_f1,
            "emergency_stop_recall_pct": round(esc_recall, 2),
            "emergency_band_catch_pct": round(esc_band_catch, 2),
            "premature_stop_rate_pct": round(prem_rate, 2),
            "eval100_checked": eval100_checked,
            "eval100_premature_stop_rate_pct": round(eval100_prem_rate, 2),
            "candidate_pool_hit_pct": None,  # Slot selection moved to Gemma; not a SIAZ metric.
            "slot_selection_owner": "gemma_system2",
            "ece": ece,
            "brier_score": brier,
            "mean_latency_ms": round(float(np.mean(latencies)), 3) if latencies else 0.0,
            "llm_calls_saved_pct": round((llm_calls_saved / max(total_steps, 1)) * 100.0, 2),
        }
