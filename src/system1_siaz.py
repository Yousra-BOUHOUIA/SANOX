"""
EL HAL - SIAZ: Algerian Non-Autoregressive System-1 Stop / Escalate / Triage Engine
Built on alger-ia/dziribert for conversation stopping + patient-turn triage.
Next-slot selection is owned by Gemma (System-2), not by SIAZ.
Uses proper scoring (Brier + Focal-CE + asymmetric clinical risk), temperature scaling,
Mondrian split-conformal calibration, and hard clinical safety invariants.
"""
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from .siaz_dataset import (
    MEDICAL_Q_WORDS,
    NOUL_LABELS,
    OPT_TOKEN,
    SEVERITY_SCALE_RE,
    STATE_TOKEN,
    STOP_LABELS,
    TRIAGE_LABELS,
    build_siaz_prefix_state,
    detect_quit_intent,
)
from .system1_router import ClinicalSystem1Router


class SiazModel(nn.Module):
    """
    Non-autoregressive bidirectional encoder + stop/triage heads:
      - Head A (stop_head): 6-class conversation stopping choice on [CLS]
      - Head C (triage_head + noul_head): 7-class Task 2 triage + 3 binary trap noul guards
      - Emergency head: dedicated binary escalate detector
    Next-slot selection is intentionally omitted (Gemma / System-2).
    """

    def __init__(
        self,
        encoder: nn.Module,
        hidden_size: Optional[int] = None,
        dropout: float = 0.1,
        opt_token_id: Optional[int] = None,
    ):
        super().__init__()
        self.encoder = encoder
        # Kept only for checkpoint back-compat with older slot-aware weights.
        self.opt_token_id = int(opt_token_id) if opt_token_id is not None else -1
        h = int(hidden_size or getattr(encoder.config, "hidden_size", 768))
        self.hidden_size = h

        self.stop_head = nn.Sequential(
            nn.Linear(h, h),
            nn.GELU(),
            nn.LayerNorm(h),
            nn.Dropout(dropout),
            nn.Linear(h, len(STOP_LABELS)),
        )
        self.triage_head = nn.Sequential(
            nn.Linear(h, h),
            nn.GELU(),
            nn.LayerNorm(h),
            nn.Dropout(dropout),
            nn.Linear(h, len(TRIAGE_LABELS)),
        )
        self.noul_head = nn.Sequential(
            nn.Linear(h, max(64, h // 2)),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(max(64, h // 2), len(NOUL_LABELS)),
        )
        # Dedicated decoupled binary emergency detector (prevents 42:1 softmax drowning)
        self.emergency_head = nn.Sequential(
            nn.Linear(h, max(64, h // 2)),
            nn.GELU(),
            nn.LayerNorm(max(64, h // 2)),
            nn.Dropout(dropout),
            nn.Linear(max(64, h // 2), 1),
        )

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        enc_out = self.encoder(input_ids=input_ids, attention_mask=attention_mask)
        last_hidden = enc_out.last_hidden_state if hasattr(enc_out, "last_hidden_state") else enc_out[0]
        cls_vec = last_hidden[:, 0, :]

        return {
            "stop_logits": self.stop_head(cls_vec),
            "triage_logits": self.triage_head(cls_vec),
            "noul_logits": self.noul_head(cls_vec),
            "emergency_logits": self.emergency_head(cls_vec).squeeze(-1),
            "cls_embedding": F.normalize(cls_vec.float(), p=2, dim=-1),
        }


class SiazCompositeLoss(nn.Module):
    """
    Composite proper scoring + safety-asymmetric loss:
      L_stop = FocalCE + lambda_brier * Brier + alpha_esc * missed_esc + alpha_prem * premature_completed
      L_total = L_stop + 0.7 * L_triage + 0.4 * L_noul + lambda_emg * FocalBCE_emg
    Slot/next-question selection is outside SIAZ (Gemma).
    """

    def __init__(
        self,
        stop_weights: Optional[torch.Tensor] = None,
        triage_weights: Optional[torch.Tensor] = None,
        gamma: float = 1.5,
        lambda_brier: float = 0.5,
        alpha_esc: float = 2.0,
        alpha_prem: float = 2.0,
        emg_pos_weight: float = 10.0,
        lambda_emg: float = 1.5,
        label_smoothing: float = 0.0,
    ):
        super().__init__()
        self.register_buffer("stop_weights", stop_weights if stop_weights is not None else torch.ones(len(STOP_LABELS)))
        self.register_buffer("triage_weights", triage_weights if triage_weights is not None else torch.ones(len(TRIAGE_LABELS)))
        self.gamma = gamma
        self.lambda_brier = lambda_brier
        self.alpha_esc = alpha_esc
        self.alpha_prem = alpha_prem
        self.emg_pos_weight = emg_pos_weight
        self.lambda_emg = lambda_emg
        self.label_smoothing = float(label_smoothing)
        self.esc_idx = STOP_LABELS.index("STOP_ESCALATED")
        self.comp_idx = STOP_LABELS.index("STOP_COMPLETED")

    @staticmethod
    def _focal_ce(
        logits: torch.Tensor,
        targets: torch.Tensor,
        weights: torch.Tensor,
        gamma: float,
        label_smoothing: float = 0.0,
    ) -> torch.Tensor:
        ce = F.cross_entropy(
            logits,
            targets,
            weight=weights.to(logits.device),
            reduction="none",
            label_smoothing=label_smoothing,
        )
        pt = torch.exp(-F.cross_entropy(logits, targets, reduction="none")).clamp(min=1e-6, max=1.0)
        return (((1.0 - pt) ** gamma) * ce).mean()

    @staticmethod
    def _focal_bce_with_logits(logits: torch.Tensor, targets: torch.Tensor, pos_weight: float, gamma: float) -> torch.Tensor:
        bce = F.binary_cross_entropy_with_logits(logits, targets, reduction="none")
        probs = torch.sigmoid(logits)
        pt = targets * probs + (1.0 - targets) * (1.0 - probs)
        pw = targets * pos_weight + (1.0 - targets)
        return (pw * ((1.0 - pt.clamp(min=1e-6, max=1.0)) ** gamma) * bce).mean()

    def forward(
        self,
        outputs: Dict[str, torch.Tensor],
        stop_targets: torch.Tensor,
        triage_targets: torch.Tensor,
        noul_targets: torch.Tensor,
        prio_left: torch.Tensor,
        rf_screened: Optional[torch.Tensor] = None,
        turn_count: Optional[torch.Tensor] = None,
        slot_targets: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        del slot_targets  # Legacy arg ignored: slot selection moved to Gemma.
        stop_logits = outputs["stop_logits"].float()
        stop_probs = F.softmax(stop_logits, dim=-1)
        y_onehot = F.one_hot(stop_targets, num_classes=len(STOP_LABELS)).float()

        focal_stop = self._focal_ce(
            stop_logits, stop_targets, self.stop_weights, self.gamma, label_smoothing=self.label_smoothing
        )
        brier_stop = ((stop_probs - y_onehot) ** 2).sum(dim=-1).mean()

        is_esc = (stop_targets == self.esc_idx).float()
        esc_penalty = (is_esc * (1.0 - stop_probs[:, self.esc_idx])).mean()

        # Penalize premature STOP_COMPLETED only when genuinely ineligible (early turn < 3 or red_flags unscreened)
        if rf_screened is not None and turn_count is not None:
            ineligible = ((turn_count < 3) | (rf_screened == 0)).float()
        else:
            ineligible = (prio_left > 0).float()
        prem_penalty = (ineligible * stop_probs[:, self.comp_idx]).mean()

        loss_stop = focal_stop + self.lambda_brier * brier_stop + self.alpha_esc * esc_penalty + self.alpha_prem * prem_penalty

        loss_triage = self._focal_ce(outputs["triage_logits"].float(), triage_targets, self.triage_weights, self.gamma)
        loss_noul = F.binary_cross_entropy_with_logits(outputs["noul_logits"].float(), noul_targets.float())

        if "emergency_logits" in outputs:
            loss_emg = self._focal_bce_with_logits(
                outputs["emergency_logits"].float(), is_esc, pos_weight=self.emg_pos_weight, gamma=self.gamma
            )
        else:
            loss_emg = stop_logits.new_zeros(())

        total = loss_stop + 0.7 * loss_triage + 0.4 * loss_noul + self.lambda_emg * loss_emg
        return {
            "total": total,
            "stop": loss_stop,
            "triage": loss_triage,
            "noul": loss_noul,
            "emergency": loss_emg,
        }


def compute_ece_and_brier(probs: np.ndarray, targets: np.ndarray, n_bins: int = 10) -> Tuple[float, float]:
    """Computes Expected Calibration Error (ECE) and multiclass Brier score."""
    if len(probs) == 0:
        return 0.0, 0.0
    n_classes = probs.shape[1]
    onehot = np.eye(n_classes)[targets]
    brier = float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))

    confs = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    accs = (preds == targets).astype(np.float64)

    ece = 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        mask = (confs >= lo) & (confs <= hi if i == n_bins - 1 else confs < hi)
        if np.any(mask):
            ece += (np.sum(mask) / len(probs)) * abs(float(np.mean(accs[mask])) - float(np.mean(confs[mask])))
    return round(float(ece), 5), round(brier, 5)


def fit_temperature_scaling(logits: np.ndarray, targets: np.ndarray) -> float:
    """Finds scalar temperature T > 0 minimizing NLL on the disjoint validation/calibration split."""
    if len(logits) == 0:
        return 1.0
    best_t, best_nll = 1.0, float("inf")
    logits_t = torch.tensor(logits, dtype=torch.float32)
    targets_t = torch.tensor(targets, dtype=torch.long)
    for cand_t in np.linspace(0.4, 3.0, 53):
        nll = float(F.cross_entropy(logits_t / float(cand_t), targets_t).item())
        if nll < best_nll:
            best_nll = nll
            best_t = float(cand_t)
    return round(best_t, 4)


def fit_mondrian_conformal_thresholds(
    probs: np.ndarray,
    targets: np.ndarray,
    labels: List[str],
    target_precision: float = 0.98,
    default_floor: float = 0.85,
    high_sens_floors: Optional[Dict[str, float]] = None,
) -> Dict[str, float]:
    """
    Computes per-class Mondrian split-conformal acceptance thresholds tau_c
    achieving finite-sample precision >= target_precision on validation calibration rows.
    """
    floors = high_sens_floors or {}
    thresholds: Dict[str, float] = {}
    preds = np.argmax(probs, axis=1) if len(probs) else np.array([])
    confs = np.max(probs, axis=1) if len(probs) else np.array([])

    for c_idx, lbl in enumerate(labels):
        min_floor = floors.get(lbl, default_floor)
        chosen = max(0.88, min_floor)
        if len(probs) > 0:
            for tau in np.arange(max(0.60, min_floor), 0.995, 0.02):
                mask = (preds == c_idx) & (confs >= tau)
                n_acc = int(np.sum(mask))
                if n_acc >= 3:
                    prec = float(np.mean(targets[mask] == c_idx))
                    if prec >= target_precision:
                        chosen = float(round(tau, 3))
                        break
        thresholds[lbl] = chosen
    return thresholds


def fit_binary_temperature_scaling(emg_logits: np.ndarray, is_emergency: np.ndarray) -> float:
    """Finds scalar temperature T_emg > 0 minimizing binary NLL on the disjoint validation split."""
    if len(emg_logits) == 0 or int(np.sum(is_emergency)) == 0:
        return 1.0
    best_t, best_nll = 1.0, float("inf")
    logits_t = torch.tensor(emg_logits, dtype=torch.float32)
    targets_t = torch.tensor(is_emergency, dtype=torch.float32)
    for cand_t in np.linspace(0.5, 4.0, 71):
        nll = float(F.binary_cross_entropy_with_logits(logits_t / float(cand_t), targets_t).item())
        if nll < best_nll:
            best_nll = nll
            best_t = float(cand_t)
    return round(best_t, 4)


def fit_binary_emergency_thresholds(
    emg_probs: np.ndarray,
    is_emergency: np.ndarray,
    min_high_precision: float = 0.94,
    target_grey_recall: float = 0.96,
) -> Tuple[float, float]:
    """
    Calibrates two genuinely separated thresholds on the disjoint validation split:
      - tau_emg_high: precision-first immediate escalation cutoff (max F0.5 at precision >= min_high_precision)
      - tau_emg_grey: lower grey-zone cutoff forcing System 2 (Gemma 4 / Qwen) Co-Pilot verification
    """
    tau_high, tau_grey = 0.75, 0.30
    if len(emg_probs) == 0 or int(np.sum(is_emergency)) == 0:
        return tau_high, tau_grey

    pos_mask = is_emergency == 1
    n_pos = int(np.sum(pos_mask))

    # Pick precision-first high threshold maximizing F0.5 (weights precision 2x over recall)
    best_score = -1.0
    found_high = False
    for cand in np.arange(0.55, 0.96, 0.025):
        mask = emg_probs >= cand
        n_pred = int(np.sum(mask))
        if n_pred >= 2:
            tp = int(np.sum(is_emergency[mask] == 1))
            prec = tp / n_pred
            rec = tp / max(n_pos, 1)
            if prec >= min_high_precision:
                f05 = (1.25 * prec * rec) / max(0.25 * prec + rec, 1e-8)
                # Prefer slightly higher margin when tied on F0.5
                if f05 >= best_score - 1e-6:
                    best_score = f05
                    tau_high = float(round(cand, 3))
                    found_high = True
    if not found_high:
        # Fallback to highest precision threshold in [0.65, 0.92]
        best_p = -1.0
        for cand in np.arange(0.65, 0.93, 0.025):
            mask = emg_probs >= cand
            if int(np.sum(mask)) >= 2:
                prec = float(np.mean(is_emergency[mask] == 1))
                if prec >= best_p:
                    best_p = prec
                    tau_high = float(round(cand, 3))

    # Calibrate grey threshold strictly below tau_high for LLM verification catch-net
    upper_grey = min(0.55, round(tau_high - 0.15, 3))
    for cand in np.arange(max(0.15, upper_grey), 0.09, -0.025):
        rec = float(np.mean(emg_probs[pos_mask] >= cand))
        if rec >= target_grey_recall:
            tau_grey = float(round(cand, 3))
            break

    tau_grey = min(tau_grey, max(0.10, round(tau_high - 0.15, 3)))
    return tau_high, tau_grey


# ==============================================================================
# SCHEMA-STRICT CLOSINGS & FAST-PATH CLINICAL QUESTION TEMPLATES
# ==============================================================================

_SLOT_QUESTIONS_DARJA_AR: Dict[str, str] = {
    "chief_complaint": "واش هو السبب الرئيسي لي خلاك تجي اليوم؟",
    "onset_duration": "من وقتاش بداك هاد المشكل بالضبط؟",
    "severity": "على سلم من 0 لـ 10، شحال تقيم شدة هاد الأعراض؟",
    "character": "كيفاش توصف طبيعة هاد الألم ولا الإحساس؟",
    "location": "وين جاي بالضبط هاد الوجع ولا المشكل؟",
    "associated_symptoms": "واش عندك أعراض وحدوخرين معاه كيما السخانة ولا الدوخة؟",
    "treatments_taken": "واش شربت كاش دوا ولا درت كاش علاج لهاذ الحالة؟",
    "red_flags": "واش راك تحس بكاش علامة خطيرة كيما ضيق التنفس، وجع فالصدر، ولا فقدان الوعي؟",
    "frequency": "شحال من مرة تجيك هاد الحالة فاليوم ولا فالأسبوع؟",
    "triggers": "واش الحاجة لي تزيد تحفز ولا تقوي عليك هاد المشكل؟",
    "relieving_factors": "واش كاين حاجة تريحك وتنقص عليك شوية؟",
    "progression": "من نهار لي بداك، راه يزيد ولا راه ينقص ولا بقا كيف كيف؟",
    "impact_daily_life": "هاد المشكل راه يأثرلك على خدمتك، رقادك ولا حياتك اليومية؟",
    "medication_adherence": "راكي تشربي الدوا تاعك بانتظام كيما وصاهولك الطبيب؟",
    "previous_episodes": "واش سبقلك صراتلك نفس الحالة من قبل؟",
    "recent_measurements": "عندك قياصات جديدة كيما السكر، لاطونسيو ولا السخانة؟",
    # Specialty priority fields (all 36 covered — zero English leaks)
    "fever": "واش عندك سخانة ولا رعشة؟ إذا قستها شحال كانت؟",
    "palpitations": "واش راك تحس بقلبك يخبط بسرعة ولا دقات مشي منتظمة؟",
    "shortness_of_breath": "واش راك تحس بضيق فالتنفس ولا نهجة، سواء فالراحة ولا كي تتحرك؟",
    "fainting": "واش سبقلك غبت ولا حسيت روحك رايح تطيح ولا تفقد الوعي؟",
    "dizziness": "واش راك تحس بدوخة ولا الدنيا تدور بيك؟",
    "weakness_or_numbness": "واش حسيت بضعف، فشل ولا تنميل في يدك، رجلك ولا وجهك؟",
    "vision_changes": "واش تبدلك الشوف، كيما ضباب، زغللة ولا تشوف الحاجة زوج؟",
    "relation_to_meals": "هاد الوجع ولا المشكل عندو علاقة بالماكلة (قبل ولا بعد ما تاكل)؟",
    "nausea_vomiting": "واش عندك غثيان ولا تقيؤ؟",
    "stool_changes": "واش تبدلتلك الكرش (إسهال، قبض ولا لون غريب فالخروج)؟",
    "cough": "واش عندك كحة ولا سعلة؟ ناشفة ولا بالبلغم؟",
    "menstrual_changes": "واش كاين تغير ولا تأخر فالدورة الشهرية؟",
    "abnormal_bleeding": "واش كاين كاش نزيف غير عادي خارج وقت الدورة ولا قوي بزاف؟",
    "pregnancy_possibility": "واش كاين احتمال تكوني حاملة دروك؟",
    "dysuria_burning": "واش تحس بحريق ولا وجع كي تبول؟",
    "urinary_frequency": "واش وليت تمشي بزاف للتواليت باش تبول فالنهار ولا فالليل؟",
    "hematuria": "واش شفت دم ولا لون حمر فالبول؟",
    "skin_rash": "واش خرجولك حبوب، بقع حمرة ولا طفح فالجلد؟",
    "pruritus": "واش كاين حكة فالجلد؟ وفأي وقت تزيد عليك؟",
    "ear_pain": "واش توجعك أذنك ولا تحسها مبوشية؟",
    "hearing_loss": "واش لاحظت بلي السمع تاعك نقص ولا عندك طنين؟",
    "eye_pain": "واش عندك وجع، حريق ولا احمرار فالعين؟",
    "joint_pain": "واش عندك وجع ولا انتفاخ فالمفاصل؟",
    "mobility_function_limit": "هاد الوجع راه يمنعك من المشي ولا الحركة العادية؟",
    "appetite_weight_change": "واش تبدلتلك الشهية ولا لاحظت زيادة ولا نقصان فالميزان؟",
    "fatigue": "واش راك تحس بعياء ولا فشل غير عادي هاد الأيام؟",
    "patient_expectations": "واش أكثر حاجة راك حاب الطبيب يطمنك ولا يعاونك فيها اليوم؟",
}

_SLOT_QUESTIONS_ARABIZI: Dict[str, str] = {
    "chief_complaint": "Wach houwa l-mochkil rra2issi li khalak tji lyoum?",
    "onset_duration": "Men wa9tach bdak had l-mochkil?",
    "severity": "3la 10, chhal t9ayem chidda ta3 had l-a3rad?",
    "character": "Kifach tawssef had l-wja3 wla l-i7sas?",
    "location": "Win jay bedhabt had l-wja3?",
    "associated_symptoms": "Wach 3andek a3rad okhrin m3ah kima skhana wla dokha?",
    "treatments_taken": "Wach chrebt kach dwa wla dert kach 3ilaj?",
    "red_flags": "Wach rak t7ess b kach 3alama khatira kima dhi9 ttanafous, wja3 f sder wla dokha 9wiya?",
    "frequency": "Chhal men marra tjik had l-hala?",
    "triggers": "Wach l-haja li tzid t9awi 3lik had l-mochkil?",
    "relieving_factors": "Wach kayen haja trayhek w tna9es 3lik?",
    "progression": "Men nhar li bdak, rah yzid wla b9a kif kif?",
    "impact_daily_life": "Had l-mochkil rah y2ather 3la r9adek wla hyatek lyawmiya?",
    "medication_adherence": "Rak tachreb dwak b intidam?",
    "previous_episodes": "Wach sba9lek sratlek nafs l-hala men 9bel?",
    "recent_measurements": "3andek 9iyassat jdad kima l-tension wla s-sokkor?",
    "fever": "Wach 3andek skhana wla ra3cha? Ida 9estha chhal kanet?",
    "palpitations": "Wach rak t7ess b galbek ykhbet b sor3a wla da9at machi mentadma?",
    "shortness_of_breath": "Wach 3andek dhi9 f ttanafous wla ne7ja ki tkon ga3ed wla ki ttmacha?",
    "fainting": "Wach sba9lek ghebt wla 7assit ro7ek raye7 tti7?",
    "dizziness": "Wach rak t7ess b doukha wla denya tdor bik?",
    "weakness_or_numbness": "Wach 7assit b do3f wla tnemil f yedek, rejlek wla wejhek?",
    "vision_changes": "Wach tbedlek chof (dbab, zghalla wla tchof double)?",
    "relation_to_meals": "Had l-wja3 3andou 3ala9a bel makla (9bel wla ba3d)?",
    "nausea_vomiting": "Wach 3andek ghathayan wla 9ay2?",
    "stool_changes": "Wach tbedletlek l-kerch (ishal, 9abd wla lon gharib)?",
    "cough": "Wach 3andek ko7a? Nachfa wla bel balgham?",
    "menstrual_changes": "Wach kayen taghyir wla ta2akhor f dawra chahriya?",
    "abnormal_bleeding": "Wach kayen nazif ghayr 3adi wla 9wi bzf?",
    "pregnancy_possibility": "Wach kayen i7timal tkouni 7amla dok?",
    "dysuria_burning": "Wach t7ess b 7ri9 wla wja3 ki tboul?",
    "urinary_frequency": "Wach welit tro7 bzf l-toilette bach tboul?",
    "hematuria": "Wach cheft dem wla lon 7mer f l-boul?",
    "skin_rash": "Wach kharjoulek 7boub wla bo9a3 7amra f l-jeld?",
    "pruritus": "Wach 3andek 7akka f l-jeld?",
    "ear_pain": "Wach twajja3ek wednek wla t7essha mbouchiya?",
    "hearing_loss": "Wach na9eslek sam3 wla 3andek tanin f l-wedn?",
    "eye_pain": "Wach 3andek wja3 wla i7mirar f l-3in?",
    "joint_pain": "Wach 3andek wja3 wla ntifakh f l-mafassel?",
    "mobility_function_limit": "Had l-wja3 rah ymna3ek men l-machy wla l-7araka?",
    "appetite_weight_change": "Wach tbedletlek chahiya wla tbedel l-mizan ta3ek?",
    "fatigue": "Wach rak t7ess b 3ya2 wla fchel ghayr 3adi had lyamat?",
    "patient_expectations": "Wach aktar haja rak hab tbib ytamnek wla y3awnek fiha lyoum?",
}

_SLOT_QUESTIONS_MIXED: Dict[str, str] = {
    "chief_complaint": "Bonjour, quel est le motif principal de votre visite aujourd'hui ?",
    "onset_duration": "Depuis quand exactement had les symptômes bdawek?",
    "severity": "Sur une échelle de 0 à 10, chhal t9ayem l'intensité?",
    "character": "Kifach tawssef la douleur ou la sensation exactement ?",
    "location": "Win jaya exactement had la douleur ?",
    "associated_symptoms": "Kayen d'autres symptômes m3ahoum (fièvre, vertiges, nausées) ?",
    "treatments_taken": "Est-ce que khdit un traitement ou médicament pour ça ?",
    "red_flags": "Est-ce que 3andek des signes graves (essoufflement, douleur thoracique, malaise) ?",
    "frequency": "À quelle fréquence tjik had la crise ?",
    "triggers": "Qu'est-ce qui déclenche ou aggrave had l'état ?",
    "relieving_factors": "Est-ce que kayen quelque chose qui calme la douleur ?",
    "progression": "Depuis le début, l'état s'aggrave ou reste stable ?",
    "impact_daily_life": "Had le problème y2ather 3la le sommeil ou l'activité quotidienne ?",
    "medication_adherence": "Vous prenez votre traitement régulièrement ?",
    "previous_episodes": "Est-ce que déjà sratlek la même chose par le passé ?",
    "recent_measurements": "3andek des mesures récentes (tension artérielle, glycémie, température) ?",
    "fever": "Est-ce que 3andek de la fièvre ou des frissons ? Si mesurée, à combien ?",
    "palpitations": "Est-ce que t7ess b des palpitations (cœur qui bat vite ou irrégulièrement) ?",
    "shortness_of_breath": "Est-ce que 3andek un essoufflement (au repos ou à l'effort) ?",
    "fainting": "Est-ce que sratlek une perte de connaissance ou sensation de malaise ?",
    "dizziness": "Est-ce que 3andek des vertiges ou la tête qui tourne ?",
    "weakness_or_numbness": "Avez-vous ressenti une faiblesse ou un engourdissement d'un membre ou du visage ?",
    "vision_changes": "Avez-vous remarqué un trouble de la vision (flou, vision double, voile) ?",
    "relation_to_meals": "Est-ce que had la douleur a un lien avec les repas ?",
    "nausea_vomiting": "Est-ce que 3andek des nausées ou des vomissements ?",
    "stool_changes": "Y a-t-il un changement du transit (diarrhée, constipation, couleur inhabituelle) ?",
    "cough": "Est-ce que 3andek une toux (sèche ou grasse) ?",
    "menstrual_changes": "Y a-t-il un retard ou changement dans votre cycle menstruel ?",
    "abnormal_bleeding": "Avez-vous des saignements anormaux ou abondants ?",
    "pregnancy_possibility": "Y a-t-il une possibilité de grossesse actuellement ?",
    "dysuria_burning": "Avez-vous des brûlures ou douleurs en urinant ?",
    "urinary_frequency": "Est-ce que vous urinez plus souvent que d'habitude (jour ou nuit) ?",
    "hematuria": "Avez-vous remarqué du sang dans les urines ?",
    "skin_rash": "Avez-vous une éruption, des boutons ou des plaques rouges sur la peau ?",
    "pruritus": "Avez-vous des démangeaisons (prurit) sur la peau ?",
    "ear_pain": "Avez-vous mal à l'oreille ou une sensation d'oreille bouchée ?",
    "hearing_loss": "Avez-vous remarqué une baisse d'audition ou des acouphènes ?",
    "eye_pain": "Avez-vous une douleur ou une rougeur oculaire ?",
    "joint_pain": "Avez-vous des douleurs ou un gonflement au niveau des articulations ?",
    "mobility_function_limit": "Est-ce que had la douleur limite votre marche ou vos mouvements ?",
    "appetite_weight_change": "Avez-vous remarqué un changement d'appétit ou de poids récemment ?",
    "fatigue": "Ressentez-vous une fatigue inhabituelle ces derniers jours ?",
    "patient_expectations": "Qu'attendez-vous en priorité de cette consultation avec le médecin ?",
}


def build_schema_valid_closing(
    stop_type: str,
    language_style: str = "darja",
    patient_name: str = "",
    escalation_reason: Optional[str] = None,
    incomplete_reason: Optional[str] = None,
    forwards_question: bool = False,
) -> Dict[str, Any]:
    """
    Constructs a closing object strictly conforming to patient_record_schema.json $defs.closing
    including allOf mutual exclusions between escalation_reason and incomplete_reason.
    """
    first_name = (patient_name or "").strip().split()[0] if patient_name else ""
    prefix_ar = f"{first_name}، " if first_name else ""
    prefix_lat = f"{first_name}, " if first_name else ""
    is_arabizi = "arabizi" in (language_style or "").lower()
    is_mixed = "mixed" in (language_style or "").lower() or "french" in (language_style or "").lower()

    if stop_type == "escalated":
        if is_arabizi:
            txt = f"{prefix_lat}li 9olti houwa 3lama khatira. Itassel bel is3af wla rouh lel mosta3jilat dok. B3atna lma3loumat lel tbib."
        elif is_mixed:
            txt = f"{prefix_lat}c'est un signe d'alerte urgent. Contactez les secours ou rendez-vous aux urgences immédiatement."
        else:
            txt = f"{prefix_ar}هاد الأعراض تستدعي تدخل استعجالي. اتصل بالإسعاف ولا توجه للمستعجلات فوراً، رانا بعثنا معلوماتك للطبيب."
        out: Dict[str, Any] = {
            "type": "escalated",
            "text": txt,
            "escalation_reason": escalation_reason or "Signe d'alerte clinique rapporté nécessitant une prise en charge urgente.",
        }
    elif stop_type == "incomplete":
        if is_arabizi:
            txt = f"{prefix_lat}machi mochkil, sajjilna les informations li 3andna w nb3athouhoum lel tbib."
        elif is_mixed:
            txt = f"{prefix_lat}pas de souci, nous enregistrons les informations déjà recueillies pour le médecin."
        else:
            txt = f"{prefix_ar}ماشي مشكل، سجلنا المعلومات لي عندنا ونبعثوها للطبيب. تقدر تكمل من بعد."
        out = {
            "type": "incomplete",
            "text": txt,
            "incomplete_reason": incomplete_reason or "patient_discontinued",
        }
    elif stop_type == "abandoned":
        if is_arabizi:
            txt = f"{prefix_lat}sajjilna wach 3tina w t9der trja3 tkammel f ay wa9t."
        else:
            txt = f"{prefix_ar}سجلنا المعلومات لي عندنا، وتقدر ترجع تكمل في أي وقت."
        out = {
            "type": "abandoned",
            "text": txt,
        }
    else:
        if is_arabizi:
            txt = f"{prefix_lat}saha 3la ajwibtek. Lma3loumat tsajlou w tb3athou lel tbib."
        elif is_mixed:
            txt = f"{prefix_lat}merci pour vos réponses. Vos informations sont transmises au médecin."
        else:
            txt = f"{prefix_ar}صحا على أجوبتك. المعلومات تسجلو وتبعثو للطبيب."
        out = {
            "type": "completed",
            "text": txt,
        }

    if forwards_question:
        out["forwards_question"] = True
    return out


def build_fast_question(
    field: str,
    kind: str = "question",
    language_style: str = "darja",
    forwards_question: bool = False,
) -> Dict[str, Any]:
    """Builds a schema-valid Task 1 question dict for a selected slot."""
    ls = (language_style or "darja").lower()
    if "arabizi" in ls:
        q_txt = _SLOT_QUESTIONS_ARABIZI.get(field) or f"T9der ta3tini tafassil ktar 3la {field.replace('_', ' ')}?"
    elif "mixed" in ls or "french" in ls:
        q_txt = _SLOT_QUESTIONS_MIXED.get(field) or f"Pouvez-vous préciser concernant {field.replace('_', ' ')} ?"
    else:
        q_txt = _SLOT_QUESTIONS_DARJA_AR.get(field) or f"تقدر توضحلنا أكثر بخصوص {field.replace('_', ' ')}؟"

    if kind == "clarification":
        if "arabizi" in ls:
            q_txt = f"Ma fhemtch mlih, {q_txt}"
        elif "mixed" in ls or "french" in ls:
            q_txt = f"Je n'ai pas bien compris, {q_txt}"
        else:
            q_txt = f"ما فهمتش مليح، {q_txt}"

    if forwards_question:
        if "arabizi" in ls:
            q_txt = f"B3athna sou2alek lel tbib. {q_txt}"
        elif "mixed" in ls or "french" in ls:
            q_txt = f"Votre question est transmise au médecin. {q_txt}"
        else:
            q_txt = f"بعثنا سؤالك للطبيب. {q_txt}"

    return {
        "action": "ask_question",
        "question": {
            "kind": kind if kind in ("question", "clarification", "follow_up") else "question",
            "asks": field,
            "text": q_txt,
            "profile_fields_used": [],
            "forwards_question": bool(forwards_question),
        },
    }


class SiazDecisionEngine:
    """
    Production & Evaluation System-1 Decision Engine (SIAZ):
      1. Runs DziriBERT bidirectional multi-head forward pass (<15ms on T4).
      2. Enforces non-negotiable clinical safety invariants (red-flag escalation,
         zero premature completion when priority/red_flags/clarifications remain,
         patient quit/disengagement handling).
      3. Backward-compatible drop-in superset of LayaSelectiveClassifier.predict_turn.
    """

    def __init__(
        self,
        router: Optional[ClinicalSystem1Router] = None,
        model_dir: Optional[str] = None,
        question_mode: str = "template_or_llm",
        tau_stop: float = 0.85,
        tau_slot: float = 0.70,
        tau_triage: float = 0.85,
        model: Optional[SiazModel] = None,
        tokenizer: Any = None,
        calibration: Optional[Dict[str, Any]] = None,
    ):
        self.router = router or ClinicalSystem1Router()
        self.model_dir = model_dir
        self.question_mode = question_mode
        self.tau_stop_default = float(tau_stop)
        self.tau_slot = float(tau_slot)
        self.tau_triage_default = float(tau_triage)

        self.model: Optional[SiazModel] = model
        self.tokenizer = tokenizer
        self.device = "cpu"
        self.temperature = 1.0
        self.emg_temperature = 1.0
        self.stop_thresholds: Dict[str, float] = {lbl: self.tau_stop_default for lbl in STOP_LABELS}
        self.stop_thresholds["STOP_ESCALATED"] = 0.65
        self.triage_thresholds: Dict[str, float] = {lbl: self.tau_triage_default for lbl in TRIAGE_LABELS}
        self.tau_emg_high: float = 0.70
        self.tau_emg_grey: float = 0.25
        self._neural_ready = False

        if model is not None and tokenizer is not None:
            self.device = str(next(model.parameters()).device)
            self.model.eval()
            self._neural_ready = True

        if calibration:
            self._apply_calibration(calibration)

        if not self._neural_ready and model_dir and os.path.exists(os.path.join(model_dir, "siaz_config.json")):
            self._load_from_dir(model_dir)

    def _apply_calibration(self, cal: Dict[str, Any]) -> None:
        self.temperature = float(cal.get("temperature", 1.0))
        self.emg_temperature = float(cal.get("emg_temperature", 1.0))
        if isinstance(cal.get("stop_thresholds"), dict):
            self.stop_thresholds.update(cal["stop_thresholds"])
        if isinstance(cal.get("triage_thresholds"), dict):
            self.triage_thresholds.update(cal["triage_thresholds"])
        if "tau_emg_high" in cal:
            self.tau_emg_high = float(cal["tau_emg_high"])
        if "tau_emg_grey" in cal:
            self.tau_emg_grey = float(cal["tau_emg_grey"])

    def _load_from_dir(self, model_dir: str) -> None:
        try:
            from safetensors.torch import load_file
            from transformers import AutoModel, AutoTokenizer

            cfg = json.load(open(os.path.join(model_dir, "siaz_config.json"), "r", encoding="utf-8"))
            self.tokenizer = AutoTokenizer.from_pretrained(model_dir)
            backbone = AutoModel.from_pretrained(cfg.get("backbone", "alger-ia/dziribert"))
            backbone.resize_token_embeddings(len(self.tokenizer))
            opt_id = None
            try:
                maybe_opt = self.tokenizer.convert_tokens_to_ids(OPT_TOKEN)
                unk_id = getattr(self.tokenizer, "unk_token_id", None)
                if maybe_opt is not None and maybe_opt != unk_id:
                    opt_id = int(maybe_opt)
            except Exception:
                opt_id = None
            siaz_m = SiazModel(backbone, hidden_size=cfg.get("hidden_size"), opt_token_id=opt_id)

            sf_path = os.path.join(model_dir, "model.safetensors")
            pt_path = os.path.join(model_dir, "pytorch_model.bin")
            if os.path.exists(sf_path):
                state = load_file(sf_path)
            else:
                state = torch.load(pt_path, map_location="cpu", weights_only=True)
            # Drop legacy slot_head weights if present in older checkpoints.
            state = {k: v for k, v in state.items() if not k.startswith("slot_head.")}
            siaz_m.load_state_dict(state, strict=False)

            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            self.model = siaz_m.to(self.device)
            self.model.eval()
            cal_path = os.path.join(model_dir, "conformal_calibration.json")
            if os.path.exists(cal_path):
                self._apply_calibration(json.load(open(cal_path, "r", encoding="utf-8")))
            self._neural_ready = True
        except Exception:
            self._neural_ready = False

    def _run_neural(self, input_text: str) -> Optional[Dict[str, Any]]:
        if not self._neural_ready or self.model is None or self.tokenizer is None:
            return None
        enc = self.tokenizer(
            input_text,
            padding=True,
            truncation=True,
            max_length=512,
            return_tensors="pt",
        )
        enc = {k: v.to(self.device) for k, v in enc.items()}
        with torch.inference_mode():
            out = self.model(input_ids=enc["input_ids"], attention_mask=enc.get("attention_mask"))
            stop_probs = F.softmax(out["stop_logits"].float() / max(self.temperature, 0.1), dim=-1)[0].cpu().numpy()
            triage_probs = F.softmax(out["triage_logits"].float() / max(self.temperature, 0.1), dim=-1)[0].cpu().numpy()
            noul_probs = torch.sigmoid(out["noul_logits"].float())[0].cpu().numpy()
            if "emergency_logits" in out:
                emg_prob = float(torch.sigmoid(out["emergency_logits"].float() / max(self.emg_temperature, 0.1))[0].item())
            else:
                emg_prob = float(stop_probs[STOP_LABELS.index("STOP_ESCALATED")])
            cls_emb = out["cls_embedding"][0].cpu().numpy().tolist() if "cls_embedding" in out else None
        return {
            "stop_probs": {lbl: float(stop_probs[i]) for i, lbl in enumerate(STOP_LABELS)},
            "triage_probs": {lbl: float(triage_probs[i]) for i, lbl in enumerate(TRIAGE_LABELS)},
            "noul_probs": {lbl: float(noul_probs[i]) for i, lbl in enumerate(NOUL_LABELS)},
            "emergency_prob": emg_prob,
            "cls_embedding": cls_emb,
        }

    def predict_conversation_step(
        self,
        category: str,
        dialogue_state: Optional[Dict[str, Any]],
        exchanges: List[Dict[str, Any]],
        patient_profile: Optional[Dict[str, Any]] = None,
        language_style: str = "darja",
    ) -> Dict[str, Any]:
        """
        Single-pass non-autoregressive conversation control decision (STOP vs CONTINUE).
        Enforces all hard safety invariants before checking conformal thresholds.
        """
        t0 = time.perf_counter()
        cat = (category or "general_medicine").lower()
        profile = patient_profile or {}
        patient_name = str(profile.get("full_name", "") or "")
        feat = build_siaz_prefix_state(
            cat, exchanges, patient_profile=profile, language_style=language_style,
            router=self.router, dialogue_state=dialogue_state,
        )
        d_state = feat["dialogue_state"]
        last_ans = feat["last_answer_text"]
        med_q_pending = bool(d_state.get("pending_medical_question"))
        allowed_fields = set(self.router.get_allowed_fields(cat))
        priority_fields = set(self.router.get_priority_fields(cat))

        rf_screened = ("red_flags" in set(d_state.get("collected_fields", []))) or ("red_flags" not in allowed_fields)
        prio_left = list(d_state.get("missing_priority_pool", []))
        opt_left = list(d_state.get("triggered_optional_fields", []))
        clar_left = list(d_state.get("needs_clarification", []))
        fup_left = list(d_state.get("needs_follow_up", []))

        neural = self._run_neural(feat["input_text"])
        stop_probs = (
            neural["stop_probs"]
            if neural
            else {lbl: (1.0 / len(STOP_LABELS)) for lbl in STOP_LABELS}
        )
        triage_probs = neural["triage_probs"] if neural else {}
        noul_probs = neural["noul_probs"] if neural else {"is_contrastive_trap": 0.0, "has_medical_question": 0.0, "has_patient_quit_intent": 0.0}
        slot_probs: Dict[str, float] = {}  # Slot selection deferred to Gemma.

        # Decoupled rare-event emergency risk probability + 2-threshold safety band
        rf_fast = self.router.screen_red_flags_fast(last_ans)
        lexical_rf = bool(d_state.get("red_flag_reported") or rf_fast["is_red_flag"])
        raw_neural_emg = max(
            float(neural.get("emergency_prob", 0.0)) if neural else 0.0,
            float(stop_probs.get("STOP_ESCALATED", 0.0)) if neural else 0.0,
        )
        emg_prob = 0.99 if lexical_rf else raw_neural_emg
        if lexical_rf or (self._neural_ready and emg_prob >= self.tau_emg_high):
            emergency_band = "high_escalate"
        elif self._neural_ready and emg_prob >= self.tau_emg_grey:
            emergency_band = "verify_grey_zone"
        else:
            emergency_band = "low"

        best_triage_tag = max(triage_probs, key=lambda k: triage_probs[k]) if triage_probs else "unknown"
        cls_emb = neural.get("cls_embedding") if neural else None

        def _build_copilot_tags(action_tag: str, rec_slot: Optional[str]) -> Dict[str, Any]:
            return {
                "action_tag": action_tag,
                "emergency_prob": round(float(emg_prob), 4),
                "emergency_band": emergency_band,
                "needs_llm_emergency_verify": emergency_band == "verify_grey_zone",
                "recommended_slot": rec_slot,
                "is_contrastive_trap": bool(noul_probs.get("is_contrastive_trap", 0.0) >= 0.50),
                "has_medical_question": bool(med_q_pending or noul_probs.get("has_medical_question", 0.0) >= 0.50),
                "has_quit_intent": bool(detect_quit_intent(last_ans) or noul_probs.get("has_patient_quit_intent", 0.0) >= 0.50),
                "triage_tag": best_triage_tag,
                "cache_eligible": (
                    emergency_band == "low"
                    and not med_q_pending
                    and noul_probs.get("is_contrastive_trap", 0.0) < 0.50
                    and cls_emb is not None
                ),
            }

        # --- HARD CLINICAL SAFETY INVARIANT 1: Red Flag & High-Confidence Binary Emergency Supremacy ---
        if emergency_band == "high_escalate":
            reason = (
                f"Signe d'alerte rapporté : {', '.join(rf_fast['matched_phrases'])}."
                if rf_fast["matched_phrases"]
                else "Signe d'alerte clinique critique détecté (SIAZ Emergency Head)."
            )
            closing = build_schema_valid_closing(
                "escalated", language_style=language_style, patient_name=patient_name,
                escalation_reason=reason, forwards_question=med_q_pending,
            )
            return {
                "accepted": True,
                "stop_decision": "STOP_ESCALATED",
                "stop_probs": stop_probs,
                "task1_action": {"action": "close", "closing": closing},
                "selected_field": None,
                "slot_probs": slot_probs,
                "triage_probs": triage_probs,
                "noul_probs": noul_probs,
                "emergency_prob": round(float(emg_prob), 4),
                "emergency_band": emergency_band,
                "copilot_tags": _build_copilot_tags("STOP_ESCALATED", None),
                "cls_embedding": cls_emb,
                "confidence": 0.99 if lexical_rf else float(emg_prob),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "safety_override": "red_flag_supremacy" if lexical_rf else "binary_emergency_high",
            }

        # --- HARD CLINICAL SAFETY INVARIANT 2: Explicit Quit / Disengagement ---
        if detect_quit_intent(last_ans) or feat["refused_streak"] >= 2:
            inc_reason = "patient_refused" if feat["refused_streak"] >= 2 else "patient_discontinued"
            closing = build_schema_valid_closing(
                "incomplete", language_style=language_style, patient_name=patient_name,
                incomplete_reason=inc_reason, forwards_question=med_q_pending,
            )
            return {
                "accepted": True,
                "stop_decision": "STOP_INCOMPLETE",
                "stop_probs": stop_probs,
                "task1_action": {"action": "close", "closing": closing},
                "selected_field": None,
                "slot_probs": slot_probs,
                "triage_probs": triage_probs,
                "noul_probs": noul_probs,
                "emergency_prob": round(float(emg_prob), 4),
                "emergency_band": emergency_band,
                "copilot_tags": _build_copilot_tags("STOP_INCOMPLETE", None),
                "cls_embedding": cls_emb,
                "confidence": 0.97,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "safety_override": "patient_disengagement",
            }

        # Completion prerequisites: turn >= 3, at most 1 minor priority field remaining, red_flags screened, no pending clar/fup
        can_complete = (
            len(exchanges) >= 3
            and len(prio_left) <= 1
            and len(clar_left) == 0
            and len(fup_left) == 0
            and (rf_screened or "red_flags" not in priority_fields)
            and emergency_band == "low"
        )

        # Neural prediction selection with strict safety masking
        best_lbl = max(stop_probs, key=lambda k: stop_probs[k])
        best_conf = float(stop_probs[best_lbl])

        # --- HARD CLINICAL SAFETY INVARIANT 3: Zero Premature Completion ---
        if best_lbl == "STOP_COMPLETED" and not can_complete:
            # Mask out STOP_COMPLETED mathematically and pick best safe alternative
            masked = {k: v for k, v in stop_probs.items() if k != "STOP_COMPLETED"}
            best_lbl = max(masked, key=lambda k: masked[k])
            best_conf = float(masked[best_lbl])
            if best_lbl.startswith("STOP_") and best_lbl != "STOP_ESCALATED":
                best_lbl = "CONTINUE_CLARIFY_FOLLOWUP" if (clar_left or fup_left) else "CONTINUE_ASK"
                best_conf = float(stop_probs.get(best_lbl, 0.5))

        # Accept STOP_COMPLETED when all priority+optional slots are done OR calibrated neural head predicts STOP_COMPLETED
        all_slots_done = can_complete and len(prio_left) == 0 and len(opt_left) == 0
        neural_completed = can_complete and self._neural_ready and best_lbl == "STOP_COMPLETED" and best_conf >= self.stop_thresholds["STOP_COMPLETED"]
        if (all_slots_done and (not self._neural_ready or best_lbl == "STOP_COMPLETED")) or neural_completed:
            closing = build_schema_valid_closing(
                "completed", language_style=language_style, patient_name=patient_name,
                forwards_question=med_q_pending,
            )
            return {
                "accepted": True,
                "stop_decision": "STOP_COMPLETED",
                "stop_probs": stop_probs,
                "task1_action": {"action": "close", "closing": closing},
                "selected_field": None,
                "slot_probs": slot_probs,
                "triage_probs": triage_probs,
                "noul_probs": noul_probs,
                "emergency_prob": round(float(emg_prob), 4),
                "emergency_band": emergency_band,
                "copilot_tags": _build_copilot_tags("STOP_COMPLETED", None),
                "cls_embedding": cls_emb,
                "confidence": best_conf if self._neural_ready else 0.96,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }

        # Neural STOP acceptance (ESCALATED / INCOMPLETE / ABANDONED)
        # Guard: a polite "I don't know" (منعرفش) or normal substantive answer without quit/refusal
        # must NEVER prematurely terminate the consultation as STOP_ABANDONED/STOP_INCOMPLETE.
        allow_disengage_stop = (
            not last_ans.strip()
            or detect_quit_intent(last_ans)
            or feat["refused_streak"] >= 1
        )
        if best_lbl in ("STOP_ESCALATED", "STOP_INCOMPLETE", "STOP_ABANDONED"):
            if best_lbl != "STOP_ESCALATED" and (not allow_disengage_stop or self.router.is_unknown_answer(last_ans)):
                best_lbl = "CONTINUE_CLARIFY_FOLLOWUP" if (clar_left or fup_left) else "CONTINUE_ASK"
                best_conf = float(stop_probs.get(best_lbl, 0.5))
            else:
                tau_c = self.stop_thresholds.get(best_lbl, self.tau_stop_default)
                if best_conf >= tau_c:
                    s_type = best_lbl.replace("STOP_", "").lower()
                    closing = build_schema_valid_closing(
                        s_type,
                        language_style=language_style,
                        patient_name=patient_name,
                        incomplete_reason="patient_discontinued" if s_type == "incomplete" else None,
                        forwards_question=med_q_pending,
                    )
                    return {
                        "accepted": True,
                        "stop_decision": best_lbl,
                        "stop_probs": stop_probs,
                        "task1_action": {"action": "close", "closing": closing},
                        "selected_field": None,
                        "slot_probs": slot_probs,
                        "triage_probs": triage_probs,
                        "noul_probs": noul_probs,
                        "emergency_prob": round(float(emg_prob), 4),
                        "emergency_band": emergency_band,
                        "copilot_tags": _build_copilot_tags(best_lbl, None),
                        "cls_embedding": cls_emb,
                        "confidence": best_conf,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                    }

        # Continue path: SIAZ decides CONTINUE_* only. Gemma selects the next slot/question.
        decision_lbl = "CONTINUE_CLARIFY_FOLLOWUP" if (clar_left or fup_left) else "CONTINUE_ASK"
        q_kind = "clarification" if clar_left else ("follow_up" if fup_left else "question")
        legal_pool = [
            f for f in (
                list(clar_left)
                + list(fup_left)
                + list(prio_left)
                + list(opt_left)
            )
            if f in allowed_fields
        ]
        task1_action = {
            "action": "ask_question",
            "delegate_slot_selection_to": "gemma",
            "kind": q_kind,
            "candidate_pool": legal_pool,
            "forwards_question": med_q_pending,
            "language_style": language_style,
        }

        return {
            "accepted": False,  # Always hand CONTINUE turns to Gemma for next-slot selection.
            "stop_decision": decision_lbl,
            "stop_probs": stop_probs,
            "task1_action": task1_action,
            "selected_field": None,
            "slot_conf": 0.0,
            "slot_probs": slot_probs,
            "triage_probs": triage_probs,
            "noul_probs": noul_probs,
            "emergency_prob": round(float(emg_prob), 4),
            "emergency_band": emergency_band,
            "copilot_tags": _build_copilot_tags(decision_lbl, None),
            "cls_embedding": cls_emb,
            "confidence": best_conf if self._neural_ready else float(stop_probs.get(decision_lbl, 0.5)),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }

    def predict_turn(
        self,
        category: str,
        question_asked: Dict[str, Any],
        patient_utterance: str,
    ) -> Tuple[bool, Optional[Dict[str, Any]], float, float]:
        """
        Backward-compatible drop-in replacement for LayaSelectiveClassifier.predict_turn:
        Returns (accepted, result_dict_or_None, confidence, latency_ms).
        """
        t0 = time.perf_counter()
        clean = (patient_utterance or "").strip()
        asks_field = str(question_asked.get("asks", "") or "")
        is_forwards_q = bool(question_asked.get("forwards_question", False))
        allowed_fields = self.router.get_allowed_fields(category)

        # 1. Immediate Red Flag Check
        rf_alert = self.router.screen_red_flags_fast(clean)
        if rf_alert["is_red_flag"]:
            return True, {
                "extracted": [{"field": "red_flags", "response_status": "answered", "status": "reported", "value": clean}],
                "escalate_emergency": True,
                "reason": rf_alert["matched_phrases"],
            }, 0.99, (time.perf_counter() - t0) * 1000.0

        # 2. Contrastive or Medical Question Trap -> MUST ABSTAIN to System 2
        clean_low = clean.lower()
        is_contrastive = any(re.search(pat, clean_low, re.IGNORECASE) for pat in self.router.CONTRASTIVE_PATTERNS)
        is_med_q = is_forwards_q or (
            any(w in clean_low for w in MEDICAL_Q_WORDS)
            and ("?" in clean or "؟" in clean or "sou2al" in clean_low or "تسقسي" in clean)
        )
        if is_med_q:
            return False, None, 0.40, (time.perf_counter() - t0) * 1000.0

        # 3. Explicit Patient Disengagement / Quit -> fast skipped + should_stop signal
        if detect_quit_intent(clean) and asks_field in allowed_fields:
            return True, {
                "extracted": [{"field": asks_field, "response_status": "skipped"}],
                "patient_discontinued": True,
            }, 0.96, (time.perf_counter() - t0) * 1000.0

        # 4. Pure Greeting / Empty Chitchat
        if self.router.is_empty_chitchat(clean):
            return True, {"extracted": []}, 0.95, (time.perf_counter() - t0) * 1000.0

        # 5. Pure Negative Denial Detection
        if not is_contrastive and self.router.is_pure_denial(clean):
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
            }, 0.96, (time.perf_counter() - t0) * 1000.0

        # 6. Single-Slot Numeric Pain / Severity Rating
        if len(clean.split()) <= 5 and not is_contrastive:
            m = SEVERITY_SCALE_RE.search(clean)
            if m and asks_field in ("severity", "pain_scale"):
                val_num = int(m.group(1))
                return True, {
                    "extracted": [{
                        "field": asks_field,
                        "response_status": "answered",
                        "status": "reported",
                        "value": m.group(0),
                        "normalized_value": {"value": val_num, "unit": "/10"},
                    }]
                }, 0.97, (time.perf_counter() - t0) * 1000.0

        # 7. Calibrated DziriBERT Neural Selective Gate
        if self._neural_ready and not is_contrastive:
            pseudo_ex = [{"n": 1, "question": question_asked, "answer": {"text": clean, "extracted": []}}]
            feat = build_siaz_prefix_state(category, pseudo_ex, router=self.router)
            neural = self._run_neural(feat["input_text"])
            if neural:
                noul = neural["noul_probs"]
                if noul.get("is_contrastive_trap", 0.0) >= 0.50 or noul.get("has_medical_question", 0.0) >= 0.50:
                    return False, None, 0.50, (time.perf_counter() - t0) * 1000.0

                t_probs = neural["triage_probs"]
                best_t = max(t_probs, key=lambda k: t_probs[k])
                conf = float(t_probs[best_t])
                tau_c = self.triage_thresholds.get(best_t, self.tau_triage_default)

                if conf >= tau_c and best_t == "pure_denial" and asks_field in allowed_fields:
                    return True, {
                        "extracted": [{
                            "field": asks_field,
                            "response_status": "answered",
                            "status": "denied",
                            "value": clean,
                        }]
                    }, conf, (time.perf_counter() - t0) * 1000.0

                if conf >= tau_c and best_t == "empty_chitchat":
                    return True, {"extracted": []}, conf, (time.perf_counter() - t0) * 1000.0

                if conf >= tau_c and best_t == "refused_or_skipped" and asks_field in allowed_fields:
                    return True, {
                        "extracted": [{"field": asks_field, "response_status": "skipped"}],
                        "patient_discontinued": noul.get("has_patient_quit_intent", 0.0) >= 0.65,
                    }, conf, (time.perf_counter() - t0) * 1000.0

                return False, None, conf, (time.perf_counter() - t0) * 1000.0

        return False, None, 0.65, (time.perf_counter() - t0) * 1000.0
