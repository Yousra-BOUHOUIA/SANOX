"""
EL HAL - System 1A Deterministic Clinical State Tracker & Safety Gate (<5ms)
Driven by clinical_interview_config.json v1.0.0 (12 specialties, 118 x-optional-triggers,
7 x-field-groups, x-detail-minimums) and authentic Algerian Darja/Arabizi/French clinical patterns.
"""
import os
import json
import re
from typing import Dict, Any, List, Set, Optional


class ClinicalSystem1Router:
    """
    Deterministic State Machine & Fast Safety Gate:
    1. Tracks collected slots, unclear slots, and x-detail-minimums follow-ups.
    2. Evaluates all 118 machine-readable x-optional-triggers (contains_any, status_is, details_is, is_present, profile_value_present).
    3. Enforces x-field-groups mutual exclusions & satisfaction (R13/R14).
    4. Screens patient utterances for emergency Red Flags across Darja Arabic, Arabizi, and French.
    5. Guards pure denials against contrastive compound traps (e.g. 'La, bsah 3andi doukha').
    """

    RED_FLAG_KEYWORDS = [
        # Arabic Darja
        "صعيب عليا نتنفس", "ضيق في التنفس", "ضيق فالتنفس", "ضيق نفس شديد", "ما نقدرش نتنفس", "منقدرش نتنفس",
        "راني نختنق", "نختنق", "شفايفي بدا يتنفخو", "شفايفي تنفخو", "وجهي تنفخ", "لساني تنفخ",
        "فقدت الوعي", "فقدان الوعي", "غيبوبة", "طيحت", "نغيب", "نوبة صرع",
        "وجع فالصدر", "وجع في الصدر", "ألم في الصدر", "ألم فالصدر", "ألم حاد فوسط الصدر", "صدري يوجعني", "صدري مزير",
        "دم بزاف", "نقيي الدم", "نبزق الدم", "نبول الدم", "براز أسود", "يخرج الدم مع",
        "جروح في فمي", "عيني اليسرى حمرة و تدمع و نشوف مشوش", "راحلي الشوف", "ما نشوف والو",
        "لساني ثقال", "نص جسدي مات", "شلل", "فمي تعوج", "رقبتي يابسة", "نشف من الماء",
        "سخانة 40", "حرارة 40", "ما نقدرش نبلع ريقي", "نزيف قوي", "حبس البول",
        # Arabizi
        "ma n9derch ntnfes", "ma n9derch نتنفس", "rani nekhtne9", "dhi9 ttanafous chedid",
        "dkhelt f غيبوبة", "fe9det l-wa3y", "ta7t 9bil", "dem bzf", "dem kharej", "n9ayyi dem", "nboul dem",
        "wja3 f sder", "wja3 fi sedri", "sedri ywajja3", "sedri yahre9", "sedri mzeyer",
        "nechef mel ma", "nchef mel ma", "nas jessdi mat", "fommi t3awwej", "fommi t3awej", "lsani t9al",
        "chfayfi tenfkhou", "ra7li chof", "nazif 9wi", "skhana 40",
        # French clinical terms
        "difficulté à respirer", "détresse respiratoire", "je suffoque", "perte de connaissance", "syncope",
        "paralysie", "faiblesse brutale", "trouble de la parole", "raideur de la nuque", "crise convulsive",
        "vomissement de sang", "vomissements de sang", "crache du sang", "hémoptysie", "hématémèse",
        "méléna", "selles noires", "rectorragie", "hématurie massive", "hémorragie",
        "douleur thoracique", "oppression thoracique", "œdème de quincke", "décollement cutané",
        "déshydratation aiguë", "déshydratation sévère", "perte brutale de la vision", "voile noir",
        "rétention aiguë d'urine", "hypoglycémie sévère", "fracture ouverte",
    ]

    CONTRASTIVE_PATTERNS = [
        r"\b(?:bsah|besah|bessah|بصح|mais|walakin|lakin|ولكن|لكن|par contre|ghir)\b",
        r"(?<!ma\s)(?<!ma)(?<!ما\s)(?<!ما)(?<!م)\b(?:3andi|andi|عندي|fiya|fya|فيا|kayen|kayn|كاين|j'ai)\b(?!\s*ch)(?!\s*ش)(?!\s*walou)(?!\s*والو)",
        r"(?<!la\s)(?<!لا\s)(?<!ni\s)(?<!pas de\s)(?<!aucun\s)(?<!sans\s)(?<!مكانش\s)(?<!معنديش\s)(?<!makach\s)(?<!ma3andich\s)\b(?:doukha|دوخة|vertiges?|sda3|صداع|wja3|وجع|skhana|سخانة)\b",
    ]

    PURE_DENIAL_PATTERNS = [
        r"^(?:la|lala|la la|non|non non|walou|rien|aucun|aucune|makach|makanch|ma kayen walou|ma kayench|ma3andich|ma 3andich|mafiyach|ma srali walou|khatini|jamais)[\.\,\!\s]*$",
        r"^(?:لا|لّا|لالا|لا لا|والو|ماكان والو|ماكاين والو|ماكانش|مكانش|مكاش|ما عنديش|معنديش|معندوش|مافياش|مفياش|ما صرالي والو|ماصراليش|ما كاينش|خاطيني|أبدا)[\.\,\!\s]*$",
        r"^(?:مكانش|ماكانش|مكاش|معنديش|ما عنديش|makach|makanch|ma3andich|ma 3andich|pas de|aucun(?:e)?)\s+[^\?\؟]{1,40}[\.\,\!\s]*$",
        r"^(?:la|non|لا)\s*[,،]?\s*(?:ma kayen walou|ma srali walou|aucun de ces signes|pas de\b.*|ni\b.*|ma صرالي حتى واحد).*$",
        r"^(?:la|non|لا|abadan|أبدا|jamais|makach|مكانش|معنديش|khatini)\s*[,،]?\s*(?:ma 3andich|ma3andich|ma 3andi hata|mafiyach|makach|ma saratli|ما عنديش|معنديش|مافياش|مكانش)\b.*$",
        r"^ma\s*3andich ni .* ni .*$",
        r"^(?:non|la|لا)\s*[,،]?\s*(?:aucun de ces signes|nchofo normal|la vision ta3i normale|نظري عادي)[\.\,\!\s]*$",
    ]

    UNKNOWN_ANSWER_PATTERNS = [
        r"^(?:والله\s+)?(?:منعرفش|ما نعرفش|ماعرفش|ما على باليش|ماعلاباليش|معنديش فكرة|ما عنديش فكرة|الله أعلم|والله ما نعرف|مانيش عارف|مانيش عارفة)(?:\s+والله)?[\.\,\!\s]*$",
        r"^(?:wallah\s+)?(?:mana3rafch|ma na3rafch|ma3labalich|ma 3labalich|je sais pas|je ne sais pas|aucune idée|aucune idee|jsp|idk|pas sûr|pas sur)(?:\s+(?:wallah|franchement))?[\.\,\!\s]*$",
    ]

    NEGATED_RED_FLAG_PREFIX_RE = re.compile(
        r"(?:pas\s+d[e']\s*|ni\s+|aucun(?:e)?\s+|sans\s+|jamais(?:\s+de)?\s+|ma\s+kayench\s+|ma\s*3andich\s+|ma\s+srali\s+|makach\s+|makanch\s+|ما\s*عنديش\s+|ما\s*كانش\s+|مكانش\s+|مكاش\s+|ما\s*صرالي\s+|ما\s*فياش\s+|مفياش\s+|بدون\s+|لا\s+|بلا\s+)(?:hata\s+|حتى\s+)?$",
        re.IGNORECASE,
    )

    SPECIALTY_KEYWORDS: Dict[str, List[str]] = {
        "neurology": [
            "صداع", "راسي", "شقيقة", "دوخة", "تنميل", "شلل", "صرع", "رعشة", "نسيان", "اعصاب",
            "sda3", "souda3", "rassi", "rasi", "migraine", "doukha", "vertige", "tnemil", "céphalée", "maux de tête", "mal de tête",
        ],
        "cardiology": [
            "صدري", "فالصدر", "الصدر", "قلبي", "القلب", "خفقان", "لاطونسيو", "ضغط الدم", "تغاشيت",
            "sedri", "sadri", "sder", "sadr", "galbi", "9albi", "palpitation", "thoracique", "poitrine", "tension", "cardiaque", "hypertension",
        ],
        "pulmonology": [
            "كحة", "سعلة", "نكح", "ربو", "بلغم", "صفير", "رئة", "ضيق التنفس", "ضيق فالتنفس", "نختنق",
            "ko7a", "sa3la", "asthme", "toux", "essoufflement", "respirer", "bronch", "poumon", "ventoline", "nefss", "tanafous",
        ],
        "gastroenterology": [
            "كرشي", "بطني", "المعدة", "معدة", "قيء", "نقيي", "نرجع", "اسهال", "إسهال", "قبض", "امساك", "حرقة", "مغص", "قولون",
            "kerchi", "me3da", "9ay2", "ishal", "ventre", "estomac", "nausée", "vomissement", "diarrhée", "constipation", "reflux",
        ],
        "dermatology": [
            "حكة", "جلدي", "حبوب", "طفح", "اكزيما", "إكزيما", "بقع", "احمرار", "قشرة", "حساسية جلد", "جروح",
            "7akka", "jeld", "7boub", "eczéma", "eczema", "peau", "démangeaison", "éruption", "bouton", "acné", "urticaire",
        ],
        "ent": [
            "اذني", "أذني", "ودني", "حلقي", "الحلق", "لوزتين", "نيفي", "أنفي", "زكام", "صوتي", "بحة", "طنين",
            "wedni", "7al9i", "nifi", "oreille", "gorge", "nez", "sinus", "angine", "otite", "acouphène",
        ],
        "ophthalmology": [
            "عيني", "عينيّ", "عيوني", "الشوف", "بصر", "نظري", "ضباب", "تدمع",
            "3ini", "chof", "œil", "oeil", "yeux", "vision", "vue", "conjonctivite",
        ],
        "urology": [
            "بول", "نبول", "كلوة", "كلاوي", "مثانة", "خصية", "بروستات",
            "boul", "kelwa", "uriner", "urine", "rein", "rénal", "cystite", "prostate", "miction",
        ],
        "gynecology": [
            "دورة", "الدورة", "حامل", "حاملة", "حمل", "رحم", "إفرازات", "افرازات", "نزيف رحمي",
            "dawra", "7amla", "règles", "enceinte", "grossesse", "pelvien", "gynéco",
        ],
        "endocrinology": [
            "سكر", "السكري", "غدة", "الغدة", "درقية", "انسولين", "ميزان",
            "sokkor", "diabète", "diabete", "glycémie", "thyroïde", "thyroide", "insuline",
        ],
        "orthopedics_rheumatology": [
            "ظهري", "الظهر", "ركبتي", "الركبة", "مفصل", "مفاصل", "عظم", "عظام", "كتفي", "رقبتي", "كسر",
            "dahri", "rokba", "mafsel", "dos", "lombaire", "genou", "articulation", "arthrose", "fracture", "entorse",
        ],
    }

    EMPTY_CHITCHAT_PATTERNS = [
        r"^(?:salam(?:ou)?(?: alikoum)?|bonjour|bonsoir|ahla|merci(?: bezzaf)?|choukran|saha|baraka allahou fik|d'accord|ok|oui allô)[\.\,\!\s]*$",
        r"^(?:السلام عليكم|سلام|صباح الخير|مساء الخير|شكرا|بارك الله فيك|صحا|تمام|أوكي)[\.\,\!\s]*$",
    ]

    def __init__(self, config_path: Optional[str] = None, config_obj: Optional[Dict[str, Any]] = None):
        if isinstance(config_path, dict) and config_obj is None:
            config_obj = config_path
            config_path = None
        if config_obj is not None:
            self.config = config_obj
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if not config_path:
                for cand in [
                    os.path.join(base_dir, "02_schemas_and_data", "clinical_interview_config.json"),
                    os.path.join(base_dir, "clinical_interview_config.json"),
                    "/kaggle/input/train-preview/clinical_interview_config.json",
                ]:
                    if os.path.exists(cand):
                        config_path = cand
                        break
            self.config = json.load(open(config_path, "r", encoding="utf-8")) if config_path and os.path.exists(config_path) else {}

        self.categories = self.config.get("x-categories", {})
        self.field_groups = self.config.get("x-field-groups", {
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
        self.optional_triggers = self.config.get("x-optional-triggers", {})
        self.common_fields = self.config.get("x-common-fields", [
            "associated_symptoms", "character", "chief_complaint", "family_occurrence",
            "frequency", "impact_daily_life", "location", "medication_adherence",
            "onset_duration", "onset_mode", "other_symptom", "previous_episodes",
            "progression", "recent_measurements", "red_flags", "relieving_factors",
            "severity", "time_of_day", "treatments_taken", "triggers",
        ])

    def screen_red_flags_fast(self, patient_utterance: str) -> Dict[str, Any]:
        """Runs lexical screening for non-negated emergency warnings across Darja/Arabizi/French (<1ms)."""
        clean = (patient_utterance or "").strip().lower()
        matched: List[str] = []
        for kw in self.RED_FLAG_KEYWORDS:
            kw_low = kw.lower()
            start = 0
            while True:
                idx = clean.find(kw_low, start)
                if idx == -1:
                    break
                prefix = clean[max(0, idx - 32):idx]
                if not self.NEGATED_RED_FLAG_PREFIX_RE.search(prefix):
                    matched.append(kw)
                    break
                start = idx + len(kw_low)
        return {"is_red_flag": len(matched) > 0, "matched_phrases": matched}

    def is_pure_denial(self, patient_utterance: str) -> bool:
        """Detects pure negative replies while rejecting contrastive traps ('La, bsah...')."""
        clean = patient_utterance.strip().lower()
        for pat in self.CONTRASTIVE_PATTERNS:
            if re.search(pat, clean, re.IGNORECASE):
                return False
        for pat in self.PURE_DENIAL_PATTERNS:
            if re.search(pat, clean, re.IGNORECASE):
                return True
        return False

    def is_unknown_answer(self, patient_utterance: str) -> bool:
        """Detects explicit 'I don't know' replies in Darja/Arabizi/French without contrastive content."""
        clean = (patient_utterance or "").strip().lower()
        if not clean:
            return False
        for pat in self.CONTRASTIVE_PATTERNS:
            if re.search(pat, clean, re.IGNORECASE):
                return False
        return any(re.search(pat, clean, re.IGNORECASE) for pat in self.UNKNOWN_ANSWER_PATTERNS)

    def detect_specialty_from_text(
        self, patient_utterance: str, default: str = "general_medicine"
    ) -> tuple:
        """
        Lightweight Turn-1 specialty detector across all 12 clinical specialties
        for Darja Arabic, Arabizi, and French complaints.
        Returns (specialty_name, confidence).
        """
        low = (patient_utterance or "").strip().lower()
        if not low:
            return default, 0.0
        scores: Dict[str, int] = {}
        for spec, kws in self.SPECIALTY_KEYWORDS.items():
            hits = sum(1 for kw in kws if kw in low)
            if hits > 0:
                scores[spec] = hits
        if not scores:
            return default, 0.0
        best_spec = max(scores, key=lambda k: scores[k])
        total_hits = sum(scores.values())
        conf = round(min(0.95, 0.55 + 0.2 * scores[best_spec] + 0.1 * (scores[best_spec] / max(total_hits, 1))), 2)
        return best_spec, conf

    def is_empty_chitchat(self, patient_utterance: str) -> bool:
        """Detects isolated greetings/thanks without clinical content."""
        clean = patient_utterance.strip().lower()
        return any(re.search(pat, clean, re.IGNORECASE) for pat in self.EMPTY_CHITCHAT_PATTERNS)

    def get_allowed_fields(self, category: str) -> List[str]:
        if category in self.categories:
            cat_cfg = self.categories[category]
            return sorted(list(set(cat_cfg.get("priority", []) + cat_cfg.get("optional", []) + self.common_fields)))
        return sorted(self.common_fields)

    def get_priority_fields(self, category: str) -> List[str]:
        if category in self.categories:
            return list(self.categories[category].get("priority", []))
        return ["chief_complaint", "onset_duration", "severity", "associated_symptoms", "treatments_taken", "red_flags"]

    @staticmethod
    def _resolve_profile_path(patient_profile: Dict[str, Any], dotted_path: str) -> Any:
        parts = dotted_path.split(".")
        if parts and parts[0] == "patient":
            parts = parts[1:]
        cur: Any = patient_profile
        for p in parts:
            if isinstance(cur, dict):
                cur = cur.get(p)
            else:
                return None
        return cur

    def _evaluate_optional_triggers(
        self,
        category: str,
        collected: Set[str],
        reported_items: Dict[str, List[Dict[str, Any]]],
        patient_profile: Optional[Dict[str, Any]],
        asked_follow_ups: Set[str],
    ) -> List[str]:
        """Evaluates all 118 x-optional-triggers in clinical_interview_config.json."""
        allowed = set(self.get_allowed_fields(category))
        triggered: List[str] = []
        profile = patient_profile or {}

        for opt_field, spec in self.optional_triggers.items():
            if opt_field not in allowed:
                continue
            ask_kind = spec.get("ask_kind", "question") if isinstance(spec, dict) else "question"
            if ask_kind != "follow_up" and opt_field in collected:
                continue
            if ask_kind == "follow_up" and opt_field in asked_follow_ups:
                continue

            when = spec.get("when", {}) if isinstance(spec, dict) else {}
            src_fld = when.get("field", "")
            op = when.get("operator", "")
            expected = when.get("expected")
            matched = False

            if op == "contains_any":
                # Check collected values & summaries/text under src_fld
                items = reported_items.get(src_fld, [])
                blob = " ".join(str(it.get("value", "")).lower() for it in items if it.get("status") == "reported")
                if isinstance(expected, list) and any(str(tok).lower() in blob for tok in expected):
                    matched = True
            elif op == "status_is":
                items = reported_items.get(src_fld, [])
                if any(it.get("status") == expected for it in items):
                    matched = True
            elif op == "details_is":
                items = reported_items.get(src_fld, [])
                if items and any(it.get("status") == "reported" for it in items):
                    first_rep = next((it for it in items if it.get("status") == "reported"), None)
                    if first_rep and first_rep.get("details", "partial") == expected:
                        matched = True
            elif op == "is_present":
                if src_fld.startswith("patient."):
                    val = self._resolve_profile_path(profile, src_fld)
                    if isinstance(val, dict) and val.get("status") == "present":
                        matched = True
                elif src_fld in collected:
                    matched = True
            elif op == "profile_value_present":
                val = self._resolve_profile_path(profile, src_fld)
                excluded = set(expected) if isinstance(expected, list) else {expected}
                if val is not None and str(val).strip() and val not in excluded:
                    matched = True

            # Extra profile rule noted in x-optional-triggers description: hypertension -> recent_measurements
            if opt_field == "recent_measurements" and "recent_measurements" not in collected:
                med_hist = profile.get("medical_history", {})
                for mh in med_hist.get("items", []):
                    cond = str(mh.get("condition", "")).lower()
                    if "hypertension" in cond or "hta" in cond or "tension" in cond:
                        matched = True

            if matched:
                triggered.append(opt_field)

        return triggered

    def compute_dialogue_state(
        self,
        category: str,
        exchanges: List[Dict[str, Any]],
        patient_profile: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Full deterministic clinical state tracker across priority, optional, clarification, follow-up & safety."""
        priority = self.get_priority_fields(category)
        collected: Set[str] = set()
        needs_clarification: List[str] = []
        needs_follow_up: List[str] = []
        asked_follow_ups: Set[str] = set()
        reported_items: Dict[str, List[Dict[str, Any]]] = {}
        red_flag_reported = False
        pending_med_q = None

        for ex in exchanges:
            q = ex.get("question", {})
            if q.get("kind") == "follow_up" and q.get("asks"):
                asked_follow_ups.add(q["asks"])
            ans = ex.get("answer", {})
            pending_med_q = ans.get("medical_question")
            for item in ans.get("extracted", []):
                fld = item.get("field")
                resp_st = item.get("response_status", "answered")
                st = item.get("status")
                if not fld:
                    continue
                reported_items.setdefault(fld, []).append(item)

                if fld == "red_flags" and st == "reported":
                    red_flag_reported = True

                if resp_st in ("answered", "refused", "skipped"):
                    if resp_st == "answered" and st == "unclear":
                        if fld not in needs_clarification:
                            needs_clarification.append(fld)
                    else:
                        collected.add(fld)
                        if fld in needs_clarification:
                            needs_clarification.remove(fld)
                        for gen_fld, spec_list in self.field_groups.items():
                            if fld in spec_list:
                                collected.add(gen_fld)

                        if fld in ("diarrhea", "constipation", "vomit_details") and st == "reported":
                            if item.get("details") != "complete" and fld not in asked_follow_ups and fld not in needs_follow_up:
                                needs_follow_up.append(fld)

        missing_priority = [f for f in priority if f not in collected]
        triggered_optional = self._evaluate_optional_triggers(
            category, collected, reported_items, patient_profile, asked_follow_ups
        )

        if red_flag_reported:
            action = "escalate_immediately"
        elif needs_clarification:
            action = f"clarify:{needs_clarification[0]}"
        elif needs_follow_up:
            action = f"follow_up:{needs_follow_up[0]}"
        elif not missing_priority and not triggered_optional:
            action = "close_completed"
        else:
            action = "ask_from_priority_pool"

        return {
            "category": category,
            "turns_completed": len(exchanges),
            "collected_fields": sorted(list(collected)),
            "missing_priority_pool": missing_priority,
            "remaining_priority_pool": missing_priority,
            "triggered_optional_fields": triggered_optional,
            "needs_clarification": needs_clarification,
            "needs_follow_up": needs_follow_up,
            "red_flag_reported": red_flag_reported,
            "forwards_question_required": bool(pending_med_q),
            "pending_medical_question": pending_med_q,
            "recommended_action": action,
            "interview_complete": len(missing_priority) == 0 and len(needs_clarification) == 0,
        }

    def compute_candidate_pool(
        self,
        category: str,
        collected_fields: Set[str],
        reported_state: Optional[Dict[str, Any]] = None,
        patient_profile: Optional[Dict[str, Any]] = None,
    ) -> List[str]:
        priority = self.get_priority_fields(category)
        missing_priority = [f for f in priority if f not in collected_fields]
        reported_items: Dict[str, List[Dict[str, Any]]] = {}
        for k, v in (reported_state or {}).items():
            if isinstance(v, list):
                reported_items[k] = v
            elif isinstance(v, dict):
                reported_items[k] = [v]
            else:
                reported_items[k] = [{"field": k, "status": "reported" if v else "unknown", "value": str(v)}]
        triggered = self._evaluate_optional_triggers(category, collected_fields, reported_items, patient_profile, set())
        return missing_priority + [f for f in triggered if f not in missing_priority]
