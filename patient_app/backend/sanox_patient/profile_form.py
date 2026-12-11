"""
The patient's own medical profile, filled in once on their phone and reviewed at each visit.

One question per screen. The patient taps the usual answers (Darija, with the French medical term the doctor will
read) or writes another one. Each answer is turned into the schema's `patient` blocks here, on the server:
  "والو / ما عنديش"  -> status "none"      (confirmed: nothing)
  choices or text    -> status "present"   (items in French, as written for the doctor)
  skipped            -> status "unknown"   (never asked or not known: the doctor sees "non renseigné")
The patient's free text is kept verbatim as the item's name: nothing is translated or guessed.
"""

from typing import Any, Dict, List, Optional

NONE = "none"
OTHER_MAX = 300

# value -> (patient label in Darija, French term stored in the profile)
STEPS: List[Dict[str, Any]] = [
    {
        "key": "chronic", "section": "medical_history", "multi": True, "other": True,
        "title": "عندك مرض مزمن؟", "hint": "اختار كلش واش يقيسك.",
        "none_label": "ما عنديش",
        "options": [
            ("diabete", "السكر", "Diabète"),
            ("hta", "الطونسيون", "Hypertension artérielle"),
            ("asthme", "الربو", "Asthme"),
            ("cardiopathie", "مرض القلب", "Cardiopathie"),
            ("thyroide", "الغدة الدرقية", "Dysthyroïdie"),
            ("cholesterol", "الكوليسترول", "Hypercholestérolémie"),
            ("rein", "الكلاوي", "Insuffisance rénale"),
            ("epilepsie", "الصرع", "Épilepsie"),
        ],
    },
    {
        "key": "diagnoses", "section": "previous_diagnoses", "multi": True, "other": True,
        "title": "قالك طبيب قبل بلي عندك مرض وبرا؟", "hint": "مرض فات: داويتو ولا برا وحدو.",
        "none_label": "لا",
        "options": [
            ("tuberculose", "السل (tuberculose)", "Tuberculose"),
            ("hepatite", "بوصفير (hépatite)", "Hépatite"),
            ("anemie", "فقر الدم (anémie)", "Anémie"),
            ("ulcere", "القرحة في المعدة (ulcère)", "Ulcère gastro-duodénal"),
            ("calculs", "الحجر في الكلاوي", "Lithiase rénale"),
            ("covid", "كوفيد قوي", "COVID-19 sévère"),
            ("depression", "الاكتئاب (dépression)", "Épisode dépressif"),
        ],
    },
    {
        "key": "medications", "section": "medications", "multi": True, "other": True,
        "title": "راك تشرب دوا كل يوم؟", "hint": "اختار ولا اكتب سمية الدوا كيما مكتوبة على العلبة.",
        "none_label": "ما نشرب حتى دوا",
        "options": [
            ("metformine", "Metformine", "Metformine"),
            ("insuline", "الأنسولين", "Insuline"),
            ("amlodipine", "Amlodipine", "Amlodipine"),
            ("aspirine", "Aspirine / Kardégic", "Aspirine (Kardégic)"),
            ("levothyrox", "Lévothyrox", "Lévothyroxine"),
            ("ventoline", "Ventoline", "Salbutamol (Ventoline)"),
        ],
    },
    {
        "key": "allergies", "section": "allergies", "multi": True, "other": True,
        "title": "عندك حساسية من دوا ولا ماكلة؟", "hint": "مثلا: البنيسيلين، الأسبرين، الحوت…",
        "none_label": "ما عنديش حساسية",
        "options": [
            ("penicilline", "البنيسيلين", "Pénicilline"),
            ("aspirine_ains", "الأسبرين / anti-inflammatoires", "Aspirine / AINS"),
            ("sulfamides", "Sulfamides", "Sulfamides"),
            ("arachide", "الكاوكاو", "Arachide"),
            ("fruits_mer", "الحوت والفواكه البحرية", "Fruits de mer"),
            ("pollen", "الطلع / الغبرة", "Pollens / poussière"),
        ],
    },
    {
        "key": "surgeries", "section": "surgical_history", "multi": True, "other": True,
        "title": "درت عملية جراحية قبل؟", "none_label": "ما درتش",
        "options": [
            ("appendicectomie", "الزايدة", "Appendicectomie"),
            ("cesarienne", "Césarienne", "Césarienne"),
            ("cholecystectomie", "المرارة", "Cholécystectomie"),
            ("hernie", "Hernie (الفتق)", "Cure de hernie"),
            ("amygdales", "Les amygdales", "Amygdalectomie"),
            ("fracture", "عظم مكسور (opération)", "Chirurgie orthopédique"),
        ],
    },
    {
        "key": "hospitalizations", "section": "hospitalization_history", "multi": False, "other": True,
        "title": "رقدت في السبيطار قبل؟", "hint": "إلا إيه، اكتب علاش.",
        "none_label": "لا، عمري ما رقدت", "options": [],
    },
    {
        "key": "follow_up", "section": "ongoing_follow_up", "multi": True, "other": True,
        "title": "راك تتبع عند طبيب آخر؟", "none_label": "لا",
        "options": [
            ("cardiologue", "طبيب القلب (cardiologue)", "Suivi cardiologique"),
            ("diabetologue", "طبيب السكر (diabétologue)", "Suivi diabétologique"),
            ("pneumologue", "طبيب الصدر (pneumologue)", "Suivi pneumologique"),
            ("nephrologue", "طبيب الكلاوي (néphrologue)", "Suivi néphrologique"),
            ("gyneco", "طبيبة النسا (gynécologue)", "Suivi gynécologique"),
            ("psychiatre", "طبيب نفساني", "Suivi psychiatrique"),
        ],
    },
    {
        "key": "family", "section": "family_history", "multi": True, "other": True,
        "title": "كاين في العايلة (الوالدين، الخاوة) مرض؟", "none_label": "ما كاين والو",
        "options": [
            ("diabete", "السكر", "Diabète"),
            ("hta", "الطونسيون", "Hypertension artérielle"),
            ("cardiaque", "مرض القلب", "Cardiopathie"),
            ("avc", "AVC (الجلطة)", "AVC"),
            ("cancer", "السرطان", "Cancer"),
            ("asthme", "الربو", "Asthme"),
        ],
    },
    {
        "key": "vaccines", "section": "vaccinations", "multi": True, "other": True,
        "title": "واش من تلقيح درت؟", "hint": "إلا ما تعرفش، فوّت.",
        "none_label": "ما درت حتى تلقيح",
        "options": [
            ("enfance", "التلقيحات تاع الصغر كاملين", "Calendrier vaccinal de l'enfance complet"),
            ("covid", "كوفيد", "COVID-19"),
            ("grippe", "القريب (grippe)", "Grippe"),
            ("hepatite_b", "بوصفير B (hépatite B)", "Hépatite B"),
            ("tetanos", "التيتانوس (rappel)", "Tétanos (rappel)"),
        ],
    },
    {
        "key": "tobacco", "section": "lifestyle", "multi": False, "other": False, "aspect": "Tabac",
        "title": "هل تدخن؟", "none_label": None,
        "options": [
            ("non", "لا، أبداً", "Non-fumeur"),
            ("actif", "نعم، أدخن", "Fumeur actif"),
            ("ancien", "كنت أدخن ثم أقلعت", "Ancien fumeur"),
            ("chicha", "الشيشة", "Chicha"),
        ],
    },
    {
        "key": "alcohol", "section": "lifestyle", "multi": False, "other": False, "aspect": "Alcool",
        "title": "تشرب الشراب (alcool)؟", "hint": "الجواب يبقى بينك وبين الطبيب. تقدر تفوّت.", "none_label": None,
        "options": [
            ("non", "لا", "Pas de consommation"),
            ("parfois", "مرات برك", "Consommation occasionnelle"),
            ("regulier", "بزاف / كل سمانة", "Consommation régulière"),
        ],
    },
    {
        "key": "activity", "section": "lifestyle", "multi": False, "other": False, "aspect": "Activité physique",
        "title": "تتحرك ولا تدير الرياضة؟", "none_label": None,
        "options": [
            ("reguliere", "إيه، بانتظام", "Régulière"),
            ("parfois", "مرات برك", "Occasionnelle"),
            ("aucune", "لا، تقريبا والو", "Sédentaire"),
        ],
    },
    # women only
    {
        "key": "cycle", "female": True, "multi": False, "other": False,
        "title": "الدورة الشهرية (les règles) تاعك؟", "none_label": None,
        "options": [
            ("regular", "منتظمة", "regular"),
            ("irregular", "ماشي منتظمة", "irregular"),
            ("menopause", "حبست (ménopause)", "menopause"),
            ("absent", "ما جاتنيش (aménorrhée)", "absent"),
        ],
    },
    {
        "key": "pregnancy", "female": True, "multi": False, "other": False,
        "title": "راكي حاملة؟", "none_label": None,
        "options": [
            ("not_pregnant", "لا", "not_pregnant"),
            ("suspected", "يمكن، ما نعرفش", "suspected"),
            ("confirmed", "إيه", "confirmed"),
        ],
    },
    {
        "key": "pregnancies", "female": True, "field": "pregnancies_count", "count": True, "multi": False,
        "other": True, "title": "شحال من مرة كنتي حاملة؟", "hint": "حتى الحمل اللي طاح. إلا كثر من 5، اكتبي العدد.",
        "none_label": None, "options": [(str(n), str(n), n) for n in range(6)],
    },
    {
        "key": "births", "female": True, "field": "births_count", "count": True, "multi": False,
        "other": True, "title": "شحال من مرة زيّدتي؟", "hint": "إلا كثر من 5، اكتبي العدد.",
        "none_label": None, "options": [(str(n), str(n), n) for n in range(6)],
    },
    {
        "key": "delivery", "female": True, "field": "delivery_modes", "multi": True, "other": False,
        "title": "كيفاش زيّدتي؟", "none_label": "ما زيّدتش",
        "options": [
            ("vaginal", "طبيعي (voie basse)", "vaginal"),
            ("caesarean", "بالعملية (césarienne)", "caesarean"),
            ("instrumental", "بالآلة (forceps / ventouse)", "instrumental"),
        ],
    },
    {
        "key": "miscarriages", "female": True, "field": "miscarriages_count", "count": True, "multi": False,
        "other": True, "title": "طاح ليك حمل قبل (fausse couche)؟", "hint": "اختاري شحال من مرة.",
        "none_label": None, "options": [(str(n), str(n), n) for n in range(6)],
    },
]

BY_KEY = {s["key"]: s for s in STEPS}
ALLERGY_TYPE = {"Pénicilline": "drug", "Aspirine / AINS": "drug", "Sulfamides": "drug", "Arachide": "food",
                "Fruits de mer": "food"}


def steps_for(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The questions this patient sees, with what they answered last time (for the review screen)."""
    female = profile.get("sex") == "female"
    answered = (profile.get("_form") or {})
    out = []
    for s in STEPS:
        if s.get("female") and not female:
            continue
        out.append({"key": s["key"], "title": s["title"], "hint": s.get("hint"), "multi": s["multi"],
                    "other": s["other"], "count": bool(s.get("count")), "none_label": s.get("none_label"),
                    "options": [{"value": v, "label": lab, "fr": fr if fr != lab and not s.get("female") and s.get("section") not in ("lifestyle", "medications") else None}
                                for v, lab, fr in s["options"]],
                    "answered": s["key"] in answered, "answer": answered.get(s["key"])})
    return out


def _clean_other(text: Optional[str]) -> List[str]:
    """Free text, split on commas or new lines, kept as written."""
    if not text:
        return []
    parts = [" ".join(p.split()) for p in text.replace("،", ",").replace("\n", ",").split(",")]
    return [p[:120] for p in parts if p][:10]


def apply(profile: Dict[str, Any], key: str, choices: List[str], other: Optional[str], skipped: bool) -> Dict[str, Any]:
    """Returns the profile with this one answer applied. Raises ValueError on an answer the step does not offer."""
    step = BY_KEY.get(key)
    if not step or (step.get("female") and profile.get("sex") != "female"):
        raise ValueError("Question inconnue.")
    if other and len(other) > OTHER_MAX:
        raise ValueError("Réponse trop longue.")
    known = {v: fr for v, _, fr in step["options"]}
    if step.get("count") and other and not skipped:
        if not other.strip().isdigit() or not 0 <= int(other.strip()) <= 30:
            raise ValueError("Écrivez un nombre.")
    choices = list(dict.fromkeys(choices or []))
    if any(c not in known and c != NONE for c in choices):
        raise ValueError("Choix inconnu.")
    if not step["multi"] and len([c for c in choices if c != NONE]) > 1:
        raise ValueError("Un seul choix possible.")
    extra = _clean_other(other) if step["other"] and not step.get("count") else []
    none = NONE in choices
    picked = [known[c] for c in choices if c != NONE]
    if step.get("count") and (len(picked) + bool(other and other.strip())) > 1:
        raise ValueError("Un seul choix possible.")
    if none and (picked or extra):
        raise ValueError("« Rien » ne va pas avec un autre choix.")

    out = dict(profile)
    form = dict(out.get("_form") or {})
    form[key] = None if skipped else {"choices": choices, "other": other or None}
    out["_form"] = form

    if step.get("female"):
        fp = dict(out.get("female_profile") or {"cycle": "unknown", "menopause": False, "pregnancy": {"status": "unknown"}})
        if not skipped and picked and key in ("cycle", "pregnancy"):
            if key == "cycle":
                fp["menopause"] = picked[0] == "menopause"
                fp["cycle"] = "absent" if picked[0] == "menopause" else picked[0]
            elif key == "pregnancy":
                fp["pregnancy"] = {"status": picked[0]}
        field = step.get("field")
        if field:
            fp.pop(field, None)  # skipped: absent, the doctor reads "non renseigné"
            if not skipped and step.get("count"):
                fp[field] = picked[0] if picked else int(other.strip()) if other and other.strip() else None
                if fp[field] is None:
                    del fp[field]
            elif not skipped and field == "delivery_modes" and picked:
                fp[field] = picked
        out["female_profile"] = fp
        return out

    section = step["section"]
    if section == "lifestyle":
        items = [i for i in (out.get("lifestyle") or {}).get("items", []) if i.get("aspect") != step["aspect"]]
        if not skipped and picked:
            items.append({"aspect": step["aspect"], "details": picked[0]})
        out["lifestyle"] = {"status": "present" if items else "unknown", "items": items}
        return out

    if skipped:
        out[section] = {"status": "unknown", "items": []}
    elif none:
        out[section] = {"status": "none", "items": []}
    else:
        names = picked + extra
        out[section] = {"status": "present" if names else "unknown", "items": [_item(section, n) for n in names]}
    return out


def _item(section: str, name: str) -> Dict[str, Any]:
    return {
        "medical_history": lambda: {"condition": name, "type": "chronic", "since_year": None},
        "medications": lambda: {"name": name, "dose": None, "frequency": None, "indication": None},
        "allergies": lambda: {"substance": name, "type": ALLERGY_TYPE.get(name, "other"), "reaction": "", "severity": "unknown"},
        "previous_diagnoses": lambda: {"diagnosis": name, "year": None, "diagnosed_by": None},
        "vaccinations": lambda: {"vaccine": name, "year": None},
        "surgical_history": lambda: {"procedure": name, "year": None},
        "hospitalization_history": lambda: {"reason": name, "year": None},
        "ongoing_follow_up": lambda: {"reason": name, "specialty": None, "frequency": None},
        "family_history": lambda: {"condition": name, "relative": "Famille proche (non précisé)"},
    }[section]()


def schema_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    """The `patient` object as the schema defines it (the form's own bookkeeping removed)."""
    return {k: v for k, v in profile.items() if not k.startswith("_")}
