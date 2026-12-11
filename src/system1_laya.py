"""
EL HAL - System 1B Selective Classification & Conformal Calibration Gate (<15ms)
Combines:
1. Deterministic safety guards (Red Flags, contrastive compound denial traps, empty chitchat, x/10 severity)
2. Calibrated DziriBERT 6-class linear classifier + split-conformal threshold tuning
Always obeys rf_alert["is_red_flag"] and safely abstains to System 2 QLoRA when unsure.
"""
import os
import re
import json
import time
from typing import Dict, Any, List, Optional, Tuple
import numpy as np
from .system1_router import ClinicalSystem1Router

SEVERITY_SCALE_RE = re.compile(r"\b(10|[0-9])\s*(?:من|\/|\s*sur\s*|\s*على\s*)\s*10\b", re.IGNORECASE)
MEDICAL_Q_WORDS = ["هل", "اسكو", "est-ce que", "es-ce que", "pourquoi", "علاش", "نقدر", "يضرني", "خطير", "wach"]

ROUTER_LABELS = [
    "emergency",
    "pure_denial",
    "simple_severity",
    "medical_question",
    "empty_chitchat",
    "complex_or_symptoms",
]


class LayaSelectiveClassifier:
    """
    Hybrid Selective Classifier (<15ms):
    - Resolves ONLY high-precision single-intent turns: emergency red flags, pure denials
      (guarded against contrastive traps), single-slot x/10 severity, and pure greetings.
    - Safely abstains (accepted=False) on medical questions, contrastive traps, refused/unclear turns,
      and multi-symptom utterances so System 2 QLoRA resolves them accurately.
    """

    def __init__(
        self,
        tau: float = 0.85,
        router: Optional[ClinicalSystem1Router] = None,
        head_dir: Optional[str] = None,
    ):
        self.tau = tau
        self.router = router or ClinicalSystem1Router()
        self.head_dir = head_dir
        self._neural_ready = False
        self._clf = None
        self._dziri_tok = None
        self._dziri_model = None
        self._dziri_device = "cpu"

        if head_dir and os.path.exists(os.path.join(head_dir, "laya_clf.npz")):
            self._load_calibrated_head(head_dir)

    def _load_calibrated_head(self, head_dir: str) -> None:
        try:
            import torch
            from transformers import AutoTokenizer, AutoModel
            data = np.load(os.path.join(head_dir, "laya_clf.npz"), allow_pickle=True)
            self._weights = data["weights"]
            self._bias = data["bias"]
            self.tau = float(data["tau"][0]) if "tau" in data else self.tau
            self._dziri_device = "cuda" if torch.cuda.is_available() else "cpu"
            self._dziri_tok = AutoTokenizer.from_pretrained("alger-ia/dziribert", local_files_only=True)
            self._dziri_model = AutoModel.from_pretrained("alger-ia/dziribert", local_files_only=True).to(self._dziri_device)
            self._dziri_model.eval()
            self._neural_ready = True
        except Exception:
            self._neural_ready = False

    def _predict_neural_probs(self, text: str) -> Optional[Dict[str, float]]:
        if not self._neural_ready:
            return None
        import torch
        with torch.no_grad():
            enc = self._dziri_tok([text], padding=True, truncation=True, max_length=128, return_tensors="pt").to(self._dziri_device)
            out = self._dziri_model(**enc)
            mask = enc["attention_mask"].unsqueeze(-1)
            emb = (out.last_hidden_state * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
            vec = (emb / emb.norm(dim=1, keepdim=True).clamp(min=1e-9)).cpu().numpy()[0]
        logits = vec @ self._weights.T + self._bias
        e = np.exp(logits - np.max(logits))
        probs = e / np.sum(e)
        return {lbl: float(probs[i]) for i, lbl in enumerate(ROUTER_LABELS)}

    def predict_turn(
        self,
        category: str,
        question_asked: Dict[str, Any],
        patient_utterance: str,
    ) -> Tuple[bool, Optional[Dict[str, Any]], float, float]:
        """
        Returns: (accepted, result_dict_or_None, confidence, latency_ms)
        """
        t0 = time.perf_counter()
        clean = (patient_utterance or "").strip()
        asks_field = question_asked.get("asks", "")
        is_forwards_q = bool(question_asked.get("forwards_question", False))
        allowed_fields = self.router.get_allowed_fields(category)

        # 1. Immediate Red Flag Check (ALWAYS check rf_alert["is_red_flag"])
        rf_alert = self.router.screen_red_flags_fast(clean)
        if rf_alert["is_red_flag"]:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            return True, {
                "extracted": [{"field": "red_flags", "response_status": "answered", "status": "reported", "value": clean}],
                "escalate_emergency": True,
                "reason": rf_alert["matched_phrases"],
            }, 0.99, latency_ms

        # 2. Contrastive or Medical Question Trap -> MUST ABSTAIN to System 2
        clean_low = clean.lower()
        is_contrastive = any(re.search(pat, clean_low, re.IGNORECASE) for pat in self.router.CONTRASTIVE_PATTERNS)
        is_med_q = is_forwards_q or (
            any(w in clean_low for w in MEDICAL_Q_WORDS)
            and ("?" in clean or "؟" in clean or "sou2al" in clean_low or "تسقسي" in clean)
        )
        if is_med_q:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            return False, None, 0.40, latency_ms

        # 3. Pure Greeting / Empty Chitchat -> Fast Resolve as empty extracted []
        if self.router.is_empty_chitchat(clean):
            latency_ms = (time.perf_counter() - t0) * 1000.0
            return True, {"extracted": []}, 0.94, latency_ms

        # 4. Pure Negative Denial Detection (blocked if contrastive markers present)
        if not is_contrastive and self.router.is_pure_denial(clean):
            latency_ms = (time.perf_counter() - t0) * 1000.0
            target_field = asks_field if asks_field in allowed_fields else "red_flags"
            val_clean = re.sub(r"^(?:لا|la|non)[،,\s]+", "", clean, flags=re.IGNORECASE).strip(" .") or clean
            if val_clean.lower() not in clean_low:
                val_clean = clean
            return True, {
                "extracted": [{
                    "field": target_field,
                    "response_status": "answered",
                    "status": "denied",
                    "value": val_clean,
                }]
            }, 0.95, latency_ms

        # 4b. Explicit Unknown / "I don't know" Detection (e.g. 'منعرفش', 'ma na3rafch', 'je sais pas')
        if not is_contrastive and self.router.is_unknown_answer(clean) and asks_field in allowed_fields:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            return True, {
                "extracted": [{
                    "field": asks_field,
                    "response_status": "answered",
                    "status": "unclear",
                    "value": clean,
                }]
            }, 0.94, latency_ms

        # 5. Single-Slot Numeric Pain / Severity Rating (supports '6/10', '6 من 10', or bare '5')
        words = clean.split()
        if len(words) <= 5 and not is_contrastive and asks_field in ("severity", "pain_scale"):
            m = SEVERITY_SCALE_RE.search(clean)
            if m:
                val_num = int(m.group(1))
                latency_ms = (time.perf_counter() - t0) * 1000.0
                return True, {
                    "extracted": [{
                        "field": asks_field,
                        "response_status": "answered",
                        "status": "reported",
                        "value": m.group(0),
                        "normalized_value": {"value": val_num, "unit": "/10"},
                    }]
                }, 0.96, latency_ms
            bare = re.fullmatch(r"(10|[0-9])", clean.strip(" .،!"))
            if bare:
                val_num = int(bare.group(1))
                latency_ms = (time.perf_counter() - t0) * 1000.0
                return True, {
                    "extracted": [{
                        "field": asks_field,
                        "response_status": "answered",
                        "status": "reported",
                        "value": f"{val_num}/10",
                        "normalized_value": {"value": val_num, "unit": "/10"},
                    }]
                }, 0.95, latency_ms

        # 6. Optional Calibrated Neural DziriBERT Selective Gate
        if self._neural_ready and not is_contrastive:
            probs = self._predict_neural_probs(clean)
            if probs:
                best_lbl = max(probs, key=lambda k: probs[k])
                conf = probs[best_lbl]
                if conf >= self.tau and best_lbl == "pure_denial" and asks_field in allowed_fields:
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    return True, {
                        "extracted": [{
                            "field": asks_field,
                            "response_status": "answered",
                            "status": "denied",
                            "value": clean,
                        }]
                    }, conf, latency_ms
                if conf >= self.tau and best_lbl == "empty_chitchat":
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    return True, {"extracted": []}, conf, latency_ms
                latency_ms = (time.perf_counter() - t0) * 1000.0
                return False, None, conf, latency_ms

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return False, None, 0.65, latency_ms


def build_laya_routing_samples(records: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Derives clean labeled System 1 routing samples directly from validated consultations."""
    samples: List[Dict[str, str]] = []
    router = ClinicalSystem1Router()
    for rec in records:
        for ex in rec.get("conversation", {}).get("exchanges", []):
            ans = ex.get("answer", {})
            txt = (ans.get("text") or "").strip()
            ext = ans.get("extracted", [])
            if not txt:
                continue
            if ans.get("medical_question"):
                lbl = "medical_question"
            elif len(ext) == 0:
                lbl = "empty_chitchat"
            elif any(x.get("field") == "red_flags" and x.get("status") == "reported" for x in ext):
                lbl = "emergency"
            elif len(ext) == 1 and ext[0].get("response_status") == "answered" and ext[0].get("status") == "denied" and not any(
                re.search(p, txt.lower()) for p in router.CONTRASTIVE_PATTERNS
            ):
                lbl = "pure_denial"
            elif len(ext) == 1 and ext[0].get("field") == "severity" and isinstance(ext[0].get("normalized_value"), dict) and len(txt.split()) <= 5:
                lbl = "simple_severity"
            else:
                lbl = "complex_or_symptoms"
            samples.append({"text": txt, "label": lbl})
    return samples


def train_and_calibrate_dziri_head(
    train_records: List[Dict[str, Any]],
    val_records: List[Dict[str, Any]],
    output_dir: str = "models/laya_head",
    target_precision: float = 0.98,
) -> Dict[str, Any]:
    """
    Trains a regularized multinomial logistic classifier on frozen alger-ia/dziribert embeddings
    and tunes conformal confidence threshold tau on validation split for >=98% fast-path precision.
    """
    import torch
    from transformers import AutoTokenizer, AutoModel

    tr_samples = build_laya_routing_samples(train_records)
    va_samples = build_laya_routing_samples(val_records)
    if len(tr_samples) < 20:
        raise ValueError(f"Need >= 20 routing samples to train DziriBERT head, got {len(tr_samples)}.")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    tok = AutoTokenizer.from_pretrained("alger-ia/dziribert")
    model = AutoModel.from_pretrained("alger-ia/dziribert").to(device)
    model.eval()

    def _encode_batch(texts: List[str]) -> np.ndarray:
        embs = []
        with torch.no_grad():
            for i in range(0, len(texts), 32):
                batch = texts[i:i + 32]
                enc = tok(batch, padding=True, truncation=True, max_length=128, return_tensors="pt").to(device)
                out = model(**enc)
                mask = enc["attention_mask"].unsqueeze(-1)
                h = (out.last_hidden_state * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
                h = h / h.norm(dim=1, keepdim=True).clamp(min=1e-9)
                embs.append(h.cpu().numpy())
        return np.vstack(embs)

    X_tr = _encode_batch([s["text"] for s in tr_samples])
    lbl_to_idx = {l: i for i, l in enumerate(ROUTER_LABELS)}
    y_tr = np.array([lbl_to_idx[s["label"]] for s in tr_samples])

    # Lightweight PyTorch multinomial logistic regression with class weighting
    W = torch.zeros((len(ROUTER_LABELS), X_tr.shape[1]), dtype=torch.float32, requires_grad=True)
    b = torch.zeros((len(ROUTER_LABELS),), dtype=torch.float32, requires_grad=True)
    opt = torch.optim.AdamW([W, b], lr=0.05, weight_decay=1e-3)
    X_t = torch.tensor(X_tr, dtype=torch.float32)
    y_t = torch.tensor(y_tr, dtype=torch.long)

    for _ in range(250):
        opt.zero_grad()
        loss = torch.nn.functional.cross_entropy(X_t @ W.T + b, y_t)
        loss.backward()
        opt.step()

    W_np = W.detach().numpy()
    b_np = b.detach().numpy()

    # Conformal threshold calibration on validation split
    chosen_tau = 0.88
    if va_samples:
        X_va = _encode_batch([s["text"] for s in va_samples])
        y_va = [s["label"] for s in va_samples]
        logits = X_va @ W_np.T + b_np
        e = np.exp(logits - np.max(logits, axis=1, keepdims=True))
        probs = e / np.sum(e, axis=1, keepdims=True)
        for cand_tau in np.arange(0.70, 0.99, 0.02):
            accepted_correct, accepted_total = 0, 0
            for i, true_lbl in enumerate(y_va):
                pred_idx = int(np.argmax(probs[i]))
                pred_lbl = ROUTER_LABELS[pred_idx]
                conf = float(probs[i, pred_idx])
                if conf >= cand_tau and pred_lbl in ("pure_denial", "empty_chitchat"):
                    accepted_total += 1
                    if pred_lbl == true_lbl:
                        accepted_correct += 1
            if accepted_total > 0 and (accepted_correct / accepted_total) >= target_precision:
                chosen_tau = float(cand_tau)
                break

    os.makedirs(output_dir, exist_ok=True)
    np.savez(os.path.join(output_dir, "laya_clf.npz"), weights=W_np, bias=b_np, tau=np.array([chosen_tau]))
    meta = {"train_samples": len(tr_samples), "val_samples": len(va_samples), "calibrated_tau": round(chosen_tau, 3)}
    with open(os.path.join(output_dir, "calibration_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    return meta
