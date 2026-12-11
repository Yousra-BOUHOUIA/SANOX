"""
DEVELOPMENT ADAPTER. Not a clinical system and never to be used with real patients.

It exists so the whole patient journey can be built and tested before the final models are connected.
What is real here: the deterministic clinical state tracker and warning-sign lexicon of the project
(src/system1_router.py, ClinicalSystem1Router, driven by configs/clinical_interview_config.json), so the
order of fields, the specialty allowlist and the escalation path follow the actual configuration.
What is synthetic: the question wording (fixed templates), the reading of answers (the raw text is kept as the
value, with no extraction model) and the summary (no French rewriting; `summary` lines are left out on purpose
so the doctor portal shows them as pending instead of showing invented text).

Swap it for PipelineInterviewEngine by setting SANOX_INTERVIEW_ENGINE=pipeline once that engine is connected.
"""

from typing import Any, Dict, List, Optional

from . import paths
from .engine import InterviewContext

MAX_TURNS = 25  # same cap as the RulesLayer in SANOX_notebooks/elhal_shared/pipeline.py

QUESTIONS = {
    "chief_complaint": ("Qu'est-ce qui vous amène aujourd'hui ? Décrivez-le avec vos mots.",
                        "واش اللي جابك اليوم؟ احكيلي بكلامك."),
    "onset_duration": ("Depuis quand cela a-t-il commencé ?", "من وقتاش بدا هاد الشي؟"),
    "severity": ("Sur une échelle de 0 à 10, à combien évaluez-vous la gêne ?", "من 0 حتى 10، قداش راه يقلقك؟"),
    "location": ("Où exactement le ressentez-vous ?", "وين بالضبط راك تحس بيه؟"),
    "character": ("Comment décririez-vous ce que vous ressentez ?", "كيفاش توصف واش راك تحس؟"),
    "triggers": ("Qu'est-ce qui le déclenche ou l'aggrave ?", "واش اللي يخليه يبدا ولا يزيد؟"),
    "relieving_factors": ("Qu'est-ce qui le soulage ?", "واش اللي يخففو عليك؟"),
    "frequency": ("À quelle fréquence cela arrive-t-il ?", "قداش من مرة يجيك؟"),
    "progression": ("Depuis le début, est-ce que cela s'améliore, s'aggrave ou reste pareil ?",
                    "من النهار اللي بدا، راه يتحسن، يزيد ولا كيف كيف؟"),
    "associated_symptoms": ("Ressentez-vous autre chose en même temps ?", "كاين حاجة أخرى راك تحس بيها معاه؟"),
    "previous_episodes": ("Est-ce que cela vous est déjà arrivé avant ?", "صراتلك هاد الحالة قبل؟"),
    "treatments_taken": ("Avez-vous déjà pris quelque chose pour vous soulager ? Quoi et quand ?",
                         "شربت شي دوا ولا درت شي حاجة باش يخف؟ واش وامتى؟"),
    "medication_adherence": ("Prenez-vous vos traitements habituels comme prévu ?", "راك تشرب الدوا تاعك كيما قالك الطبيب؟"),
    "impact_daily_life": ("Est-ce que cela vous gêne dans vos activités de tous les jours ?",
                          "هاد الشي راه يقلقك في خدمتك ولا حياتك اليومية؟"),
    "red_flags": ("Avez-vous eu une douleur très forte dans la poitrine, une grande difficulté à respirer ou un malaise ?",
                  "صرالك وجع قوي بزاف في الصدر، ولا ضيق كبير في النفس، ولا طحت مغمى عليك؟"),
}

CLOSINGS = {
    "completed": ("Merci, j'ai noté vos réponses. Elles seront transmises au médecin qui va vous recevoir.",
                  "شكرا، سجلت الأجوبة تاعك. راح نبعثهم للطبيب اللي راح يشوفك."),
    "escalated": ("Ce que vous décrivez doit être vu rapidement. Signalez-vous tout de suite à l'accueil.",
                  "واش راك تحكي لازم يتشاف بالزربة. روح دركا للاستقبال."),
    "incomplete": ("D'accord, nous arrêtons ici. Ce que vous avez déjà dit sera transmis au médecin.",
                   "مليح، نحبسو هنا. واش قلتلي راح يوصل للطبيب."),
    "abandoned": ("L'entretien n'a pas été terminé. Ce que vous avez déjà dit sera transmis au médecin.",
                  "المحادثة ما كملتش. واش قلتلي راح يوصل للطبيب."),
}

SKIP_FIELDS = {"other_symptom"}  # needs a free label the adapter cannot produce without a model


# Development routing only: plain keywords in French, Arabizi and Arabic script. Unknown means "for the doctor".
PRACTICAL_WORDS = {
    "payment": ("payer", "paiement", "carte", "cib", "edahabia", "dahabia", "espèces", "cash", "nkhales", "nkhaless",
                "نخلص", "الدفع", "كارط", "بطاقة الذهبية", "الذهبية", "كاش"),
    "hours": ("horaire", "heures d'ouverture", "ouvert", "fermé", "ferme à", "wa9tach tsaker", "wa9tach t7al",
              "وقتاش تسكر", "وقتاش تحل", "تسكرو", "تحلو"),
    "documents": ("carte chifa", "chifa", "quels documents", "papiers", "chno nejib", "واش نجيب", "الشفاء", "الوراق"),
}
MEDICAL_WORDS = ("dwa", "دوا", "médicament", "medicament", "comprimé", "doliprane", "paracétamol", "paracetamol",
                 "douleur", "mal", "wja3", "وجع", "يوجع", "سخانة", "fièvre", "traitement", "ordonnance", "analyse",
                 "tension", "سكر", "diabète", "enceinte", "حاملة")


class DevInterviewEngine:
    name = "dev"
    development = True

    def __init__(self):
        from src.system1_router import ClinicalSystem1Router
        import report_generator as rg
        self.router = ClinicalSystem1Router(config_path=str(paths.CONFIG_PATH))
        self.labels = rg.FIELD_LABELS_FR

    # ---------------------------------------------------------------- decisions
    def next_step(self, ctx: InterviewContext) -> Dict[str, Any]:
        ex = ctx.exchanges
        if ex:
            last = ex[-1]["answer"]
            flags = self.router.screen_red_flags_fast(last["text"]) if self._answered(last) else {"is_red_flag": False}
            state = self.router.compute_dialogue_state(ctx.category, ex, patient_profile=ctx.profile)
            if flags.get("is_red_flag") or state.get("red_flag_reported"):
                phrases = flags.get("matched_phrases") or []
                reason = ("Signe d'alerte rapporté : " + ", ".join(phrases) + ".") if phrases \
                    else "Signe d'alerte rapporté par le patient."
                return {"closing": self.close(ctx, "escalated", reason)}
            if self._refusal_streak(ex) >= 2:
                return {"closing": self.close(ctx, "incomplete", "patient_refused")}
            if len(ex) >= MAX_TURNS:
                return {"closing": self.close(ctx, "incomplete", "time_limit")}
        field = self._next_field(ctx)
        if field is None:
            return {"closing": self.close(ctx, "completed")}
        return {"question": {"text": self._question_text(field, ctx.ui_language), "asks": field,
                             "kind": "question", "profile_fields_used": []}}

    def read_answer(self, ctx: InterviewContext, question: Dict[str, Any], text: str,
                    response_status: str) -> Dict[str, Any]:
        item: Dict[str, Any] = {"field": question["asks"], "response_status": response_status}
        if response_status == "answered":
            if self.router.is_unknown_answer(text):
                item["status"] = "unknown"
            elif self.router.is_pure_denial(text):
                item["status"] = "denied"
            else:
                item["status"] = "reported"
            item["value"] = text
        return {"text": text, "extracted": [item]}

    def close(self, ctx: InterviewContext, closing_type: str, reason: Optional[str] = None) -> Dict[str, Any]:
        fr, ar = CLOSINGS[closing_type]
        closing: Dict[str, Any] = {"type": closing_type, "text": ar if ctx.ui_language == "ar" else fr}
        if closing_type == "escalated":
            closing["escalation_reason"] = reason or "Signe d'alerte rapporté par le patient."
        if closing_type == "incomplete":
            closing["incomplete_reason"] = reason or "other"
        return closing

    def summarize(self, ctx: InterviewContext, closing: Dict[str, Any]) -> Dict[str, Any]:
        collected, refused, skipped, seen = [], [], [], set()
        for ex in ctx.exchanges:
            original = ex["answer"]["text"]
            for it in ex["answer"]["extracted"]:
                f, label = it["field"], self.labels.get(it["field"], it["field"])
                seen.add(f)
                if it["response_status"] == "answered":
                    row = {"field": f, "response_status": "answered", "status": it["status"]}
                    if original.strip():
                        row["original_answer"] = original
                    collected.append(row)
                elif it["response_status"] == "refused":
                    refused.append({"field": f, "label": label})
                else:
                    skipped.append({"field": f, "label": label})
        missing = [f for f in self.router.get_priority_fields(ctx.category) if f not in seen]
        return {
            "conversation_status": closing["type"],
            "text": (f"Synthèse de développement, sans modèle de langage : {len(collected)} réponse(s) recueillie(s), "
                     f"{len(refused)} refus, {len(skipped)} question(s) passée(s). Les réponses sont conservées "
                     "telles que le patient les a écrites."),
            "collected_information": collected,
            "unanswered_fields": missing,
            "refused_information": refused,
            "skipped_information": skipped,
            "medical_questions_forwarded": [],
            "profile_discrepancies": [],
        }

    def progress(self, ctx: InterviewContext) -> Dict[str, Optional[int]]:
        return {"answered": len(ctx.exchanges), "planned": len(self.router.get_priority_fields(ctx.category))}

    # ---------------------------------------------------------------- helpers
    def route_message(self, ctx: InterviewContext, text: str, topics: List[str]) -> Dict[str, Any]:
        out: Dict[str, Any] = {"kind": "for_doctor"}
        flag = self.router.screen_red_flags_fast(text)
        if flag.get("is_red_flag"):
            out["red_flag"] = ", ".join(flag.get("matched_phrases") or []) or "signe d'alerte"
            return out
        low = text.lower()
        # Health words always go to the doctor, even inside a practical-looking sentence.
        if not any(w in low for w in MEDICAL_WORDS):
            for topic in topics:
                if any(w in low for w in PRACTICAL_WORDS.get(topic, ())):
                    return {"kind": "practical", "topic": topic}
        return out

    def _next_field(self, ctx: InterviewContext) -> Optional[str]:
        allowed = set(self.router.get_allowed_fields(ctx.category))
        asked = {ex["question"]["asks"] for ex in ctx.exchanges}
        if not ctx.exchanges:
            return "chief_complaint" if "chief_complaint" in allowed else None
        state = self.router.compute_dialogue_state(ctx.category, ctx.exchanges, patient_profile=ctx.profile)
        pool: List[str] = (list(state.get("needs_clarification", [])) + list(state.get("needs_follow_up", []))
                           + list(state.get("missing_priority_pool", [])) + list(state.get("triggered_optional_fields", [])))
        # The development adapter asks each field once: without an extraction model it cannot judge
        # whether a clarification really landed, and asking again would loop.
        return next((f for f in pool if f in allowed and f not in asked and f not in SKIP_FIELDS), None)

    def _question_text(self, field: str, lang: str) -> str:
        if field in QUESTIONS:
            fr, ar = QUESTIONS[field]
            return ar if lang == "ar" else fr
        label = self.labels.get(field, field.replace("_", " ")).lower()
        return f"احكيلي أكثر على: {label}" if lang == "ar" else f"Pouvez-vous m'en dire plus : {label} ?"

    @staticmethod
    def _answered(answer: Dict[str, Any]) -> bool:
        return any(i["response_status"] == "answered" for i in answer.get("extracted", []))

    @staticmethod
    def _refusal_streak(exchanges: List[Dict[str, Any]]) -> int:
        streak = 0
        for ex in reversed(exchanges):
            if any(i["response_status"] == "refused" for i in ex["answer"]["extracted"]):
                streak += 1
            else:
                break
        return streak
