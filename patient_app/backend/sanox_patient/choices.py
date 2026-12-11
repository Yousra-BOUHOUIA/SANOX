"""
Suggested answers shown under an interview question, so the patient taps instead of typing.

They are only shortcuts: the label the patient taps becomes their answer text, word for word, and goes through the
same reading (engine.read_answer) as a typed answer. "حاجة أخرى" always lets them write their own words, and the
refuse / skip buttons stay. Labels are Darija in Arabic script, with the French medical term where a doctor would
use one; never English.

The question decides which list is shown, from the field it asks about (schema question.asks). Clarifications and
follow-ups ask for details, so they get no list. A field
without a list gets no suggestions, so the patient writes.
"""

from typing import Any, Dict, List, Optional

YES_NO = ["إيه", "لا", "مرات برك", "ما نعرفش"]

COMMON: Dict[str, Dict[str, Any]] = {
    "onset_duration": {"options": ["اليوم", "من 2 ولا 3 أيام", "من سيمانة", "من شهر", "من بزاف (plus de 3 mois)"]},
    "onset_mode": {"options": ["جات فجأة (brutal)", "شوية بشوية (progressif)", "ما نعرفش"]},
    "severity": {"options": ["خفيفة", "متوسطة", "قوية", "قوية بزاف، ما نقدرش نصبر"]},
    "frequency": {"options": ["مرة وحدة برك", "كل يوم", "مرات في السيمانة", "ديما، ما تحبسش"]},
    "progression": {"options": ["راهي تزيد", "كيما هي", "راهي تنقص", "تروح وتولي"]},
    "time_of_day": {"options": ["في الصباح", "في النهار", "في الليل", "ماشي وقت محدد"]},
    "previous_episodes": {"options": ["إيه، جاتني قبل", "لا، أول مرة"]},
    "family_occurrence": {"options": ["إيه، كاين في العايلة", "لا", "ما نعرفش"]},
    "treatments_taken": {"multi": True, "options": ["Doliprane / Paracétamol", "Anti-inflammatoire (ibuprofène…)",
                                                    "Antibiotique", "دوا تاع الدار (أعشاب)", "ما شربت والو"]},
    "medication_adherence": {"options": ["نشربو كل يوم", "مرات ننسى", "حبستو", "ما عنديش دوا"]},
    "impact_daily_life": {"options": ["ما يبدل والو", "يقلقني شوية", "ما نقدرش نخدم ولا نتحرك مليح", "راقد، ما نقدرش نوض"]},
    "relieving_factors": {"multi": True, "options": ["الراحة", "الدوا", "الماكلة", "ما كاين والو يريحني"]},
    "triggers": {"multi": True, "options": ["التعب (effort)", "الماكلة", "القلق (stress)", "البرد", "ما كاين سبب"]},
    "character": {"options": ["كي الضغط (serrement)", "كي الحرقة (brûlure)", "كي الطعن (coup de couteau)",
                              "تخبط (pulsatile)", "ثقل"]},
    "fever": {"options": ["إيه، سخانة قوية", "شوية سخانة", "لا", "ما قستش"]},
    "cough": {"options": ["كحة يابسة (toux sèche)", "كحة بالبلغم (toux grasse)", "لا"]},
    "recent_measurements": {"options": ["قست الطونسيون", "قست السكر", "قست السخانة", "ما قست والو"]},
}

CHIEF_COMPLAINT: Dict[str, List[str]] = {
    "general_medicine": ["سخانة (fièvre)", "وجع الراس (céphalées)", "عيا بزاف (fatigue)", "وجع الكرش", "كحة ولا زكام", "contrôle / تحاليل"],
    "cardiology": ["وجع في الصدر (douleur thoracique)", "ضيق في النفس (essoufflement)", "القلب يخبط (palpitations)",
                   "الطونسيون (HTA)", "الرجلين منفخين (œdème)", "contrôle"],
    "neurology": ["وجع الراس (céphalées)", "الدوخة (vertiges)", "تنمال في اليد ولا الرجل", "طحت ولا غبت (malaise)",
                  "رعشة (tremblement)", "النسيان (troubles de mémoire)"],
    "gastroenterology": ["وجع الكرش (douleur abdominale)", "الحرقة (brûlures d'estomac)", "الإسهال (diarrhée)",
                         "الإمساك (constipation)", "الترجيع (vomissements)", "دم في الخروج"],
    "pulmonology": ["كحة (toux)", "ضيق في النفس (dyspnée)", "الربو (asthme)", "وجع في الصدر", "بلغم بالدم"],
    "gynecology": ["الدورة ماشي منتظمة", "وجع في الكرش اللوطاني", "pertes (إفرازات)", "حمل / suivi de grossesse",
                   "contraception", "contrôle"],
    "urology": ["حرقة في البول (brûlures mictionnelles)", "نبول بزاف (pollakiurie)", "دم في البول (hématurie)",
                "وجع في الكلاوي (colique néphrétique)", "صعوبة في البول"],
    "dermatology": ["حكة (démangeaisons)", "حبوب ولا بقع في الجلد", "حب الشباب (acné)", "طيحان الشعر", "الأظافر"],
    "ent": ["وجع الودن (otalgie)", "وجع الحلق (angine)", "الخشم مسدود", "ما نسمعش مليح", "صوت في الودن (acouphènes)"],
    "ophthalmology": ["ما نشوفش مليح (baisse de vision)", "العين حمرا", "وجع في العين", "العين تدمع",
                      "نشوف نقاط ولا ضو (mouches volantes)"],
    "orthopedics_rheumatology": ["وجع الظهر (lombalgie)", "وجع الركبة", "وجع في المفاصل (arthralgies)",
                                 "طحت ولا تضربت (traumatisme)", "وجع الرقبة"],
    "endocrinology": ["السكر (diabète)", "الغدة (thyroïde)", "نشرب الما بزاف ونبول بزاف", "الوزن تبدل", "contrôle"],
}

SYMPTOM_FIELDS_WITHOUT_LIST = {"chief_complaint", "location", "associated_symptoms", "other_symptom", "red_flags",
                               "exposure", "radiation", "vomit_details", "lesion_onset_evolution", "contraception_effects"}


def for_question(question: Optional[Dict[str, Any]], category: str) -> Optional[Dict[str, Any]]:
    """{"options": [...], "multi": bool} or None. Only for real questions (not for a confirmation or a notice)."""
    if not question or question.get("kind", "question") != "question":
        return None
    field = question.get("asks")
    if field == "chief_complaint":
        opts = CHIEF_COMPLAINT.get(category)
        return {"options": opts, "multi": False} if opts else None
    if field in COMMON:
        spec = COMMON[field]
        return {"options": spec["options"], "multi": bool(spec.get("multi"))}
    if field and field not in SYMPTOM_FIELDS_WITHOUT_LIST:
        return {"options": YES_NO, "multi": False}  # a yes/no symptom check ("عندك ... ؟")
    return None
