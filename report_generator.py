"""
SanoX clinical report builder.

Turns a patient record (patient_record_schema.json 1.0.0) into the structured French report the doctor
reviews in the SanoX doctor interface, and still renders the Markdown export (report_template_fr.md.j2).

The builder only reorganises what the record contains: summary_fr (written by Gemma Task 3), the extracted
items with the patient's original words, the closing, and the permanent profile. It never adds a symptom,
a value, an examination finding or a conclusion. Missing information is reported as missing.
"""

import copy
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Tuple

import jinja2

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(HERE, "configs", "clinical_interview_config.json")
DEFAULT_SCHEMA_PATH = os.path.join(HERE, "schemas", "patient_record_schema.json")
DEFAULT_ABBREVIATIONS_PATH = os.path.join(HERE, "abbreviations.json")

ARABIC = re.compile(r"[؀-ۿ]")
AMOUNT_BEFORE = re.compile(r"\d[\d.   ]*$")  # "3 000 DA" is dinars, not an abbreviation; "2019, PA" is not an amount

FRENCH_ENUMS = {
    "reported": "Rapporté",
    "denied": "Non",
    "unknown": "Ne sait pas",
    "unclear": "À clarifier",
    "answered": "Répondu",
    "refused": "Refusé par le patient",
    "skipped": "Non abordé",
    "female": "Femme",
    "male": "Homme",
    "other": "Autre",
    "mild": "Légère",
    "moderate": "Modérée",
    "severe": "Sévère",
    "regular": "Réguliers",
    "irregular": "Irréguliers",
    "absent": "Absents",
    "not_pregnant": "Non enceinte",
    "pregnant": "Enceinte",
    "possible": "Grossesse possible",
    "vaginal": "voie basse",
    "caesarean": "césarienne",
    "instrumental": "instrumental",
    "spaniomenorrhea": "spanioménorrhée",
    "oligomenorrhea": "oligoménorrhée",
    "amenorrhea": "aménorrhée",
    "menorrhagia": "ménorragies",
    "metrorrhagia": "métrorragies",
    "dysmenorrhea": "dysménorrhée",
    "medication": "médicamenteuse",
    "food": "alimentaire",
    "environmental": "environnementale",
    "chronic": "chronique",
}

CLOSING_LABELS = {
    "completed": "Entretien complet",
    "escalated": "Signe d'alerte rapporté, entretien arrêté",
    "incomplete": "Entretien incomplet",
    "abandoned": "Entretien interrompu",
}

INCOMPLETE_REASONS = {
    "patient_discontinued": "le patient a arrêté l'entretien",
    "patient_refused": "le patient a refusé de répondre",
    "off_topic": "réponses hors sujet",
    "technical_issue": "problème technique",
    "time_limit": "durée maximale atteinte",
    "other": "autre raison",
}

LANGUAGE_LABELS = {
    "darja": "darija",
    "french": "français",
    "arabic_msa": "arabe",
    "mixed": "darija et français",
}

UNIT_LABELS = {
    "hour": "heure", "hours": "heures", "day": "jour", "days": "jours", "week": "semaine",
    "weeks": "semaines", "month": "mois", "months": "mois", "year": "an", "years": "ans",
}

FIELD_LABELS_FR = {
    "abnormal_bleeding": "Saignement anormal",
    "appetite_weight_change": "Appétit ou poids",
    "associated_symptoms": "Symptômes associés",
    "back_pain": "Douleur du dos ou du cou",
    "breast_symptoms": "Symptômes mammaires",
    "character": "Type de sensation",
    "chief_complaint": "Motif",
    "confusion": "Confusion",
    "constipation": "Constipation",
    "contact_lens_use": "Lentilles de contact",
    "contraception_effects": "Effets de la contraception",
    "cough": "Toux",
    "cycle_anomalies": "Anomalies du cycle",
    "diarrhea": "Diarrhée",
    "diplopia": "Vision double",
    "dizziness": "Vertiges",
    "dysphagia": "Dysphagie",
    "dysuria_burning": "Brûlures mictionnelles",
    "ear_discharge": "Écoulement de l'oreille",
    "ear_fullness_pressure": "Oreille bouchée",
    "ear_pain": "Douleur de l'oreille",
    "easy_bruising": "Ecchymoses spontanées",
    "effort_tolerance": "Tolérance à l'effort",
    "endocrine_growth_changes": "Croissance ou morphologie",
    "endocrine_reproductive_changes": "Libido, cycle ou fertilité",
    "exposure": "Exposition",
    "eye_discharge": "Écoulement oculaire",
    "eye_pain": "Douleur oculaire",
    "eye_redness": "Rougeur oculaire",
    "eye_trauma_exposure": "Traumatisme ou exposition oculaire",
    "fainting": "Malaise ou perte de connaissance",
    "family_occurrence": "Cas dans la famille",
    "fatigue": "Fatigue",
    "fever": "Fièvre",
    "floaters_flashes": "Corps flottants ou éclairs",
    "frequency": "Fréquence",
    "gait_balance_problems": "Marche et équilibre",
    "genital_symptoms": "Symptômes génitaux",
    "glucose_symptoms": "Signes d'hypo- ou d'hyperglycémie",
    "gum_bleeding": "Saignement des gencives",
    "hair_nail_changes": "Cheveux et ongles",
    "head_injury": "Traumatisme crânien",
    "headache": "Céphalées",
    "hearing_loss": "Baisse de l'audition",
    "heartburn_regurgitation": "Brûlures ou régurgitations",
    "heat_cold_intolerance": "Intolérance au chaud ou au froid",
    "hematemesis": "Hématémèse",
    "hematuria": "Hématurie",
    "hemoptysis": "Hémoptysie",
    "impact_daily_life": "Retentissement au quotidien",
    "jaundice": "Ictère",
    "joint_deformity_instability": "Déformation ou instabilité articulaire",
    "joint_pain": "Douleur articulaire",
    "joint_redness_warmth": "Rougeur ou chaleur articulaire",
    "joint_swelling": "Gonflement articulaire",
    "leg_swelling": "Gonflement des jambes",
    "lesion_onset_evolution": "Apparition et évolution de la lésion",
    "location": "Localisation",
    "loin_pain": "Douleur lombaire",
    "medication_adherence": "Prise du traitement habituel",
    "memory_problems": "Troubles de la mémoire",
    "menstrual_changes": "Changements des règles",
    "mobility_function_limit": "Limitation fonctionnelle",
    "mood_behavior_changes": "Humeur ou comportement",
    "morning_stiffness": "Raideur matinale",
    "muscle_pain_weakness": "Douleur ou faiblesse musculaire",
    "nasal_obstruction": "Obstruction nasale",
    "nausea_vomiting": "Nausées ou vomissements",
    "neck_thyroid_swelling": "Gonflement du cou",
    "nosebleed": "Épistaxis",
    "onset_duration": "Début",
    "onset_mode": "Mode de début",
    "other_symptom": "Autre symptôme",
    "pallor": "Pâleur",
    "palpitations": "Palpitations",
    "photophobia": "Photophobie",
    "photosensitivity": "Photosensibilité",
    "polydipsia": "Polydipsie",
    "polyphagia": "Polyphagie",
    "polyuria": "Polyurie",
    "pregnancy_possibility": "Grossesse possible",
    "previous_episodes": "Épisodes antérieurs",
    "progression": "Évolution",
    "pruritus": "Prurit",
    "pyuria": "Urines troubles",
    "radiation": "Irradiation",
    "recent_measurements": "Mesures récentes",
    "rectal_bleeding": "Rectorragie ou méléna",
    "red_flags": "Signes d'alerte",
    "relation_to_meals": "Lien avec les repas",
    "relieving_factors": "Facteurs soulageants",
    "rhinorrhea": "Rhinorrhée",
    "seizures": "Convulsions",
    "severity": "Intensité",
    "sexual_genital_disorders": "Troubles sexuels",
    "shortness_of_breath": "Essoufflement",
    "sinus_pain_pressure": "Douleur ou pression des sinus",
    "skin_infection_exposure": "Contact ou exposition cutanée",
    "skin_lesion": "Lésion cutanée",
    "skin_pain_tenderness": "Douleur cutanée",
    "skin_rash": "Éruption cutanée",
    "sneezing_nasal_itch": "Éternuements ou prurit nasal",
    "snoring_sleep_breathing": "Ronflement ou pauses respiratoires",
    "sore_throat": "Mal de gorge",
    "speech_language_trouble": "Troubles de la parole",
    "sphincter_disorders": "Troubles sphinctériens",
    "sputum": "Expectorations",
    "stool_changes": "Changement des selles",
    "swallowing_throat_symptoms": "Gêne à la déglutition",
    "sweating_changes": "Transpiration",
    "swollen_lymph_nodes": "Ganglions",
    "tb_contact": "Contact avec la tuberculose",
    "time_of_day": "Moment de la journée",
    "tinnitus": "Acouphènes",
    "trauma_injury": "Traumatisme",
    "treatments_taken": "Traitements déjà pris",
    "tremor": "Tremblements",
    "triggers": "Circonstances de survenue",
    "urinary_frequency": "Pollakiurie",
    "urinary_incontinence": "Incontinence urinaire",
    "urinary_stream": "Jet urinaire",
    "urinary_symptoms": "Symptômes urinaires",
    "urine_volume_change": "Volume des urines",
    "vaginal_discharge": "Pertes vaginales",
    "vision_changes": "Troubles visuels",
    "visual_scotoma": "Scotome",
    "voice_change_hoarseness": "Voix ou enrouement",
    "vomique": "Vomique",
    "vomit_details": "Détails des vomissements",
    "water_food_exposure": "Eau et alimentation",
    "weakness_or_numbness": "Faiblesse ou engourdissement",
    "wheezing": "Sifflements respiratoires",
}

PROFILE_SECTION_TITLES = {
    "allergies": "Allergies",
    "medical_history": "Antécédents",
    "previous_diagnoses": "Diagnostics antérieurs",
    "medications": "Traitements habituels",
    "surgical_history": "Chirurgie",
    "family_history": "Antécédents familiaux",
    "lifestyle": "Mode de vie",
    "hospitalization_history": "Hospitalisations",
    "ongoing_follow_up": "Suivi en cours",
    "vaccinations": "Vaccinations",
    "female_profile": "Profil gynécologique",
}

# Display ranking of the permanent profile, per specialty. Sections listed are open; every other section is
# folded under "Autres éléments du dossier", never removed. Allergies and usual treatments are always open.
# Provisional engineering choice, to be confirmed by the clinicians (a doctor can override it in his profile).
SPECIALTY_PROFILE_ORDER = {
    "general_medicine": ["medical_history", "previous_diagnoses", "medications", "lifestyle", "ongoing_follow_up"],
    "cardiology": ["medical_history", "previous_diagnoses", "medications", "family_history", "lifestyle",
                   "ongoing_follow_up", "hospitalization_history"],
    "neurology": ["medical_history", "previous_diagnoses", "medications", "family_history", "lifestyle",
                  "hospitalization_history", "ongoing_follow_up"],
    "gastroenterology": ["medical_history", "previous_diagnoses", "medications", "surgical_history", "lifestyle",
                         "family_history", "hospitalization_history", "ongoing_follow_up"],
    "pulmonology": ["medical_history", "previous_diagnoses", "medications", "lifestyle", "family_history",
                    "vaccinations", "hospitalization_history", "ongoing_follow_up"],
    "gynecology": ["female_profile", "medical_history", "previous_diagnoses", "medications", "surgical_history",
                   "family_history", "lifestyle", "ongoing_follow_up", "hospitalization_history"],
    "urology": ["medical_history", "previous_diagnoses", "medications", "surgical_history", "lifestyle",
                "ongoing_follow_up", "hospitalization_history", "family_history"],
    "dermatology": ["medical_history", "previous_diagnoses", "medications", "family_history", "lifestyle",
                    "ongoing_follow_up"],
    "ent": ["medical_history", "previous_diagnoses", "medications", "surgical_history", "lifestyle",
            "ongoing_follow_up"],
    "ophthalmology": ["medical_history", "previous_diagnoses", "medications", "surgical_history", "family_history",
                      "ongoing_follow_up"],
    "orthopedics_rheumatology": ["medical_history", "previous_diagnoses", "medications", "surgical_history",
                                 "lifestyle", "family_history", "ongoing_follow_up"],
    "endocrinology": ["medical_history", "previous_diagnoses", "medications", "family_history", "lifestyle",
                      "female_profile", "ongoing_follow_up", "hospitalization_history"],
}
ALWAYS_OPEN = ("allergies", "medications")
ALL_PROFILE_SECTIONS = tuple(PROFILE_SECTION_TITLES)

# Warning signs are not a section: they are shown once, at the top of the brief ("À voir pendant la consultation").
SECTION_TITLES = {
    "record": "Dossier du patient",
    "reported": "Signes rapportés par le patient",
    "chronology": "Chronologie",
    "coverage": "Couverture de l'entretien",
    "note": "Note du médecin",
}
DEFAULT_SECTION_ORDER = list(SECTION_TITLES)
TREATMENT_FIELDS = ("treatments_taken", "medication_adherence")


# ---------------------------------------------------------------------------------------------------------
# Abbreviations
# ---------------------------------------------------------------------------------------------------------

@dataclass
class AbbreviationIndex:
    """Lookup over abbreviations.json. Exact duplicates are merged; an abbreviation with several distinct
    meanings is ambiguous and is never expanded without the doctor's choice."""

    entries: Dict[str, List[Dict[str, Any]]]
    pattern: Optional[re.Pattern]

    @classmethod
    def from_list(cls, raw: Iterable[Dict[str, Any]]) -> "AbbreviationIndex":
        entries: Dict[str, List[Dict[str, Any]]] = {}
        for item in raw:
            for abbr, meaning in _split_compound(item.get("abbreviation", ""), item.get("meaning_fr", "")):
                if not abbr or not meaning:
                    continue
                bucket = entries.setdefault(abbr, [])
                key = _fold(meaning)
                same = next((m for m in bucket if _fold(m["meaning"]) == key), None)
                if same:
                    if item.get("category") and item["category"] not in same["categories"]:
                        same["categories"].append(item["category"])
                else:
                    bucket.append({"meaning": meaning, "categories": [c for c in [item.get("category")] if c]})
        keys = sorted(entries, key=len, reverse=True)
        pattern = re.compile(r"(?<![\w/°])(" + "|".join(re.escape(k) for k in keys) + r")(?![\w/°])") if keys else None
        return cls(entries=entries, pattern=pattern)

    @classmethod
    def load(cls, path: str = DEFAULT_ABBREVIATIONS_PATH) -> "AbbreviationIndex":
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return cls.from_list(data.get("abbreviations", data) if isinstance(data, dict) else data)

    def find(self, text: str) -> List[str]:
        if not text or not self.pattern:
            return []
        seen: List[str] = []
        for m in self.pattern.finditer(text):
            if AMOUNT_BEFORE.search(text[:m.start()]):
                continue
            if m.group(1) not in seen:
                seen.append(m.group(1))
        return seen

    def describe(self, abbr: str, category: Optional[str] = None) -> Dict[str, Any]:
        meanings = copy.deepcopy(self.entries.get(abbr, []))
        if category:
            meanings.sort(key=lambda m: category not in m["categories"])
        return {
            "abbreviation": abbr,
            "ambiguous": len(meanings) > 1,
            "meanings": meanings,
            "expansion": meanings[0]["meaning"] if len(meanings) == 1 else None,
        }

    def as_dictionary(self) -> Dict[str, List[Dict[str, Any]]]:
        return copy.deepcopy(self.entries)


def _split_compound(abbr: str, meaning: str) -> List[Tuple[str, str]]:
    """'DT1 / DT2' with 'diabète de type 1 / 2' cannot be split safely, so compound keys are split only when
    both sides carry the same number of parts; otherwise the key is kept whole."""
    abbr, meaning = abbr.strip(), meaning.strip()
    if " / " not in abbr:
        return [(abbr, meaning)]
    keys = [a.strip() for a in abbr.split("/")]
    parts = [p.strip() for p in meaning.split("/")]
    if len(keys) == len(parts) and all(len(p.split()) > 1 for p in parts):
        return list(zip(keys, parts))
    return [(abbr, meaning)]


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold().strip()


# ---------------------------------------------------------------------------------------------------------
# Clinical context (config + schema + abbreviations)
# ---------------------------------------------------------------------------------------------------------

@dataclass
class ClinicalContext:
    config: Dict[str, Any]
    schema: Optional[Dict[str, Any]]
    abbreviations: AbbreviationIndex
    field_labels: Dict[str, str] = field(default_factory=lambda: dict(FIELD_LABELS_FR))
    _validator: Any = field(default=None, repr=False)

    @property
    def common_fields(self) -> List[str]:
        return list(self.config.get("x-common-fields", []))

    def category(self, key: str) -> Dict[str, Any]:
        return self.config.get("x-categories", {}).get(key, {})

    def category_label(self, key: str) -> str:
        return self.category(key).get("label") or key

    def category_fields(self, key: str) -> List[str]:
        cat = self.category(key)
        ordered = list(cat.get("priority", [])) + list(cat.get("optional", [])) + self.common_fields
        return list(dict.fromkeys(ordered))

    def label(self, field_key: str) -> str:
        return self.field_labels.get(field_key) or field_key.replace("_", " ").capitalize()

    def summary_validator(self):
        if self.schema is None:
            return None
        if self._validator is None:
            import jsonschema

            sub = dict(self.schema["properties"]["summary_fr"])
            sub["$defs"] = self.schema["$defs"]
            self._validator = jsonschema.Draft202012Validator(sub)
        return self._validator


@lru_cache(maxsize=4)
def load_context(config_path: str = DEFAULT_CONFIG_PATH, schema_path: Optional[str] = DEFAULT_SCHEMA_PATH,
                 abbreviations_path: str = DEFAULT_ABBREVIATIONS_PATH) -> ClinicalContext:
    with open(config_path, encoding="utf-8") as fh:
        config = json.load(fh)
    schema = None
    if schema_path and os.path.exists(schema_path):
        with open(schema_path, encoding="utf-8") as fh:
            schema = json.load(fh)
    return ClinicalContext(config=config, schema=schema, abbreviations=AbbreviationIndex.load(abbreviations_path))


def summary_fr_errors(summary: Any, ctx: ClinicalContext, category: Optional[str] = None) -> List[str]:
    """Structural check of a summary_fr object against the project schema, plus the checks the schema cannot
    express: fields allowed for the category and a French-only summary text."""
    if not isinstance(summary, dict):
        return ["summary_fr absent"]
    errors: List[str] = []
    validator = ctx.summary_validator()
    if validator is not None:
        for err in sorted(validator.iter_errors(summary), key=lambda e: list(e.path)):
            where = "/".join(str(p) for p in err.path) or "summary_fr"
            errors.append(f"{where}: {err.message[:160]}")
    if category:
        allowed = set(ctx.category_fields(category))
        for item in summary.get("collected_information", []):
            if isinstance(item, dict) and item.get("field") not in allowed:
                errors.append(f"collected_information: champ « {item.get('field')} » hors de la spécialité {category}")
    french_parts = [summary.get("text", "")] + [i.get("summary", "") for i in summary.get("collected_information", [])
                                                if isinstance(i, dict)]
    if any(ARABIC.search(p or "") for p in french_parts):
        errors.append("summary_fr contient de l'écriture arabe : la synthèse doit être en français")
    return errors


# ---------------------------------------------------------------------------------------------------------
# Report building
# ---------------------------------------------------------------------------------------------------------

def build_report(record: Dict[str, Any], ctx: Optional[ClinicalContext] = None,
                 headline: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Structured report for the doctor interface. `headline` is the one-line reason produced by Gemma
    ({"text", "source"}); without it, a line is composed from the French summary only."""
    ctx = ctx or load_context()
    category = record.get("category", "")
    patient = record.get("patient") or {}
    conversation = record.get("conversation") or {}
    exchanges = conversation.get("exchanges") or []
    closing = conversation.get("closing") or {}
    summary = record.get("summary_fr") if isinstance(record.get("summary_fr"), dict) else None

    summary_issues = summary_fr_errors(summary, ctx, category) if summary is not None else []
    facts = _facts_from_summary(summary, exchanges, ctx) if summary else _facts_from_exchanges(exchanges, ctx)
    by_id = {f["id"]: f for f in facts}

    header = _header(record, patient, closing, conversation, exchanges, ctx)
    attention = _attention(summary, exchanges, closing, facts, patient)
    sections = _sections(category, facts, summary, patient, exchanges, closing, ctx)

    report = {
        "record_id": (record.get("meta") or {}).get("record_id"),
        "patient_id": patient.get("patient_id"),
        "category": category,
        "category_label": ctx.category_label(category),
        "summary_status": "ready" if summary and not summary_issues else ("invalid" if summary else "pending"),
        "summary_issues": summary_issues,
        "summary_text": (summary or {}).get("text", ""),
        "header": header,
        "headline": headline or compose_headline(patient, by_id, summary),
        "attention": attention,
        "sections": sections,
        "section_order": list(DEFAULT_SECTION_ORDER),
        "transcript": _transcript(exchanges, ctx),
    }
    report["abbreviations"] = detect_report_abbreviations(report, ctx)
    return report


def compose_headline(patient: Dict[str, Any], facts_by_id: Dict[str, Dict[str, Any]],
                     summary: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Fallback one-line reason, built only from the French summary lines (no new wording about the patient)."""
    who = _age_sex_phrase(patient)
    complaint = next((f for f in facts_by_id.values() if f["field"] == "chief_complaint" and f.get("summary")), None)
    onset = next((f for f in facts_by_id.values() if f["field"] == "onset_duration" and f.get("summary")), None)
    if not summary or not complaint:
        return {"text": f"{who}, motif en attente de la synthèse française", "source": "composed"}
    parts = [_lower_first(_strip_period(complaint["summary"]))]
    if onset and onset.get("status") == "reported":
        parts.append(_lower_first(_strip_period(re.sub(r"^Début\s+", "", onset["summary"]))))
    if any(f["field"] == "red_flags" and f.get("status") == "reported" for f in facts_by_id.values()):
        parts.append("signe d'alerte rapporté")
    return {"text": f"{who}, " + ", ".join(p for p in parts if p), "source": "composed"}


def composed_headline(record: Dict[str, Any], ctx: Optional[ClinicalContext] = None) -> Dict[str, Any]:
    ctx = ctx or load_context()
    summary = record.get("summary_fr") if isinstance(record.get("summary_fr"), dict) else None
    facts = _facts_from_summary(summary, [], ctx) if summary else []
    return compose_headline(record.get("patient") or {}, {f["id"]: f for f in facts}, summary)


def detect_report_abbreviations(report: Dict[str, Any], ctx: ClinicalContext) -> List[Dict[str, Any]]:
    """Abbreviations found in the French texts of the report, with where they occur."""
    found: Dict[str, Dict[str, Any]] = {}

    def scan(text: Optional[str], where: str) -> None:
        for abbr in ctx.abbreviations.find(text or ""):
            entry = found.setdefault(abbr, {**ctx.abbreviations.describe(abbr, report["category"]), "where": []})
            if where not in entry["where"]:
                entry["where"].append(where)

    scan(report["headline"]["text"], "headline")
    for item in report["attention"]:
        scan(item.get("text"), "attention")
    for sec in report["sections"]:
        for fact in sec.get("facts", []):
            scan(fact.get("summary"), fact["id"])
        for group in sec.get("groups", []):
            for fact in group["facts"]:
                scan(fact.get("summary"), fact["id"])
        for block in sec.get("profile", []) + sec.get("folded", []):
            for item in block["items"]:
                scan(item["text"], f"record:{block['key']}")
    return sorted(found.values(), key=lambda e: (not e["ambiguous"], e["abbreviation"]))


def apply_review(report: Dict[str, Any], review: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The report as the doctor validated it: his edits replace the generated text and the original stays
    alongside (`generated`). Used to freeze a signed version."""
    out = copy.deepcopy(report)
    if not review:
        return out
    if review.get("headline"):
        out["headline"] = {"text": review["headline"], "source": "doctor", "generated": report["headline"]["text"]}
    edits = review.get("edits") or {}
    for fact in iter_facts(out):
        if fact["id"] in edits:
            fact["generated"] = fact.get("summary")
            fact["summary"] = edits[fact["id"]]
            fact["edited"] = True
    order = [s for s in review.get("section_order") or [] if s in SECTION_TITLES]
    if order:
        out["section_order"] = order + [s for s in DEFAULT_SECTION_ORDER if s not in order]
    out["exam_items"] = list(review.get("exam_items") or [])
    out["doctor_note"] = review.get("note") or ""
    out["abbreviation_choices"] = dict(review.get("abbreviation_choices") or {})
    return out


def iter_facts(report: Dict[str, Any]):
    for sec in report["sections"]:
        yield from sec.get("facts", [])
        for group in sec.get("groups", []):
            yield from group["facts"]


# --- facts ---------------------------------------------------------------------------------------------------

def _facts_from_summary(summary: Dict[str, Any], exchanges: List[Dict[str, Any]], ctx: ClinicalContext):
    facts = []
    counts: Dict[str, int] = {}
    for item in summary.get("collected_information", []):
        if not isinstance(item, dict) or not item.get("field"):
            continue
        fld = item["field"]
        counts[fld] = counts.get(fld, 0) + 1
        original = item.get("original_answer")
        label = _capitalize(item.get("label")) if fld == "other_symptom" and item.get("label") else ctx.label(fld)
        facts.append({
            "id": f"{fld}:{counts[fld]}",
            "field": fld,
            "label": label,
            "response_status": item.get("response_status"),
            "status": item.get("status"),
            "status_label": FRENCH_ENUMS.get(item.get("status") or item.get("response_status"), ""),
            "summary": _clean_summary(item.get("summary"), label),
            "summary_full": item.get("summary"),
            "original": original,
            "original_rtl": bool(original and ARABIC.search(original)),
            "normalized": _normalized_text(item.get("normalized_value")),
            "when": _timing(item.get("normalized_value")),
            "exchange": _source_exchange(fld, original, exchanges),
        })
    return facts


def _facts_from_exchanges(exchanges: List[Dict[str, Any]], ctx: ClinicalContext):
    """No summary_fr yet: show the extracted items with the patient's own words, flagged as untranslated."""
    facts = []
    counts: Dict[str, int] = {}
    for ex in exchanges:
        for item in (ex.get("answer") or {}).get("extracted", []):
            fld = item.get("field")
            if not fld:
                continue
            counts[fld] = counts.get(fld, 0) + 1
            value = item.get("value")
            label = _capitalize(item.get("label")) if fld == "other_symptom" and item.get("label") else ctx.label(fld)
            facts.append({
                "id": f"{fld}:{counts[fld]}",
                "field": fld,
                "label": label,
                "response_status": item.get("response_status"),
                "status": item.get("status"),
                "status_label": FRENCH_ENUMS.get(item.get("status") or item.get("response_status"), ""),
                "summary": None,
                "summary_full": None,
                "original": value,
                "original_rtl": bool(value and ARABIC.search(value)),
                "normalized": _normalized_text(item.get("normalized_value")),
            "when": _timing(item.get("normalized_value")),
                "exchange": ex.get("n"),
            })
    return facts


def _source_exchange(fld: str, original: Optional[str], exchanges: List[Dict[str, Any]]) -> Optional[int]:
    if original:
        for ex in exchanges:
            for item in (ex.get("answer") or {}).get("extracted", []):
                if item.get("field") == fld and item.get("value") == original:
                    return ex.get("n")
        needle = original.strip()
        for ex in exchanges:
            if needle and needle in ((ex.get("answer") or {}).get("text") or ""):
                return ex.get("n")
    for ex in exchanges:
        if (ex.get("question") or {}).get("asks") == fld:
            return ex.get("n")
    return None


def _clean_summary(text: Optional[str], label: Optional[str] = None) -> Optional[str]:
    """'Toux : toux nocturne.' is shown as 'Toux nocturne' and 'Début depuis 3 mois.' as 'Depuis 3 mois'
    next to their label. Only the leading label is removed; the rest of the sentence is kept as written."""
    if not text:
        return text
    text = text.strip()
    m = re.match(r"^([^:]{1,60}?)\s*:\s+(.+)$", text)
    if m and len(m.group(1).split()) <= 7:
        text = m.group(2)
    elif label and _fold(text).startswith(_fold(label) + " ") and len(text) > len(label) + 3:
        text = text[len(label):].strip()
    return _capitalize(_strip_period(text))


def _timing(value: Any) -> Optional[str]:
    """treatments_taken.normalized_value = {"value": what, "label": when}; other fields have no timing."""
    if isinstance(value, dict) and isinstance(value.get("label"), str) and value["label"].strip():
        return value["label"].strip()
    return None


def _normalized_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, dict):
        v, unit = value.get("value"), value.get("unit") or ""
        unit = UNIT_LABELS.get(unit, unit)
        return f"{v}{unit}" if unit.startswith("/") else f"{v} {unit}".strip()
    return str(value)


# --- header, attention, transcript -------------------------------------------------------------------------

def _header(record, patient, closing, conversation, exchanges, ctx):
    allergies = patient.get("allergies") or {}
    items = allergies.get("items") if isinstance(allergies, dict) else allergies
    ctype = closing.get("type") or (record.get("summary_fr") or {}).get("conversation_status") or ""
    return {
        "full_name": (str(patient.get("full_name") or "").strip() or None),
        "patient_id": patient.get("patient_id"),
        "date_of_birth": patient.get("date_of_birth"),
        "age": patient.get("age"),
        "sex": patient.get("sex"),
        "age_sex": " · ".join(p for p in [f"{patient['age']} ans" if patient.get("age") is not None else "",
                                          FRENCH_ENUMS.get(patient.get("sex"), "")] if p),
        "closing_type": ctype,
        "closing_label": CLOSING_LABELS.get(ctype, "Statut de l'entretien inconnu"),
        "escalation_reason": closing.get("escalation_reason"),
        "incomplete_reason": INCOMPLETE_REASONS.get(closing.get("incomplete_reason"), closing.get("incomplete_reason")),
        "language": conversation.get("language"),
        "language_label": LANGUAGE_LABELS.get(conversation.get("language"), conversation.get("language") or ""),
        "exchange_count": len(exchanges),
        "allergies_status": allergies.get("status") if isinstance(allergies, dict) else ("present" if items else "unknown"),
        "allergies": [_allergy_text(a) for a in items or [] if isinstance(a, dict)],
    }


def _allergy_text(a: Dict[str, Any]) -> Dict[str, Any]:
    return {"substance": a.get("substance"), "reaction": a.get("reaction"),
            "type": FRENCH_ENUMS.get(a.get("type"), a.get("type")), "severity": FRENCH_ENUMS.get(a.get("severity"), a.get("severity"))}


def _attention(summary, exchanges, closing, facts, patient):
    items = []
    if closing.get("type") == "escalated" or closing.get("escalation_reason"):
        n = next((ex.get("n") for ex in exchanges
                  for it in (ex.get("answer") or {}).get("extracted", [])
                  if it.get("field") == "red_flags" and it.get("status") == "reported"), None)
        items.append({"kind": "warning_sign", "title": "Signe d'alerte rapporté",
                      "text": closing.get("escalation_reason") or "Signe d'alerte rapporté par le patient.",
                      "exchange": n})
    questions = list((summary or {}).get("medical_questions_forwarded") or [])
    if not summary:
        questions = [(ex.get("answer") or {}).get("medical_question") for ex in exchanges
                     if (ex.get("answer") or {}).get("medical_question")]
    for q in questions:
        ex = next((e for e in exchanges if (e.get("answer") or {}).get("medical_question") == q), None)
        items.append({"kind": "patient_question", "title": "Question du patient", "text": q,
                      "exchange": ex.get("n") if ex else None,
                      "original": (ex.get("answer") or {}).get("text") if ex else None})
    discrepancies = list((summary or {}).get("profile_discrepancies") or [])
    if not summary:
        discrepancies = [d for ex in exchanges for d in (ex.get("answer") or {}).get("profile_discrepancies") or []]
    for d in discrepancies:
        ex = next((e for e in exchanges if d in ((e.get("answer") or {}).get("profile_discrepancies") or [])), None)
        items.append({"kind": "discrepancy", "title": "Écart avec le dossier", "text": d.get("note_fr"),
                      "profile_path": d.get("profile_path"), "profile_value": _plain(d.get("profile_value")),
                      "original": d.get("reported_value"), "exchange": ex.get("n") if ex else None})
    for f in facts:
        if f.get("status") == "unclear":
            items.append({"kind": "to_clarify", "title": "À clarifier", "text": f"{f['label']} : {f.get('summary') or 'réponse imprécise'}",
                          "fact": f["id"], "exchange": f.get("exchange"), "original": f.get("original")})
    for it in items:
        if it.get("original"):
            it["original_rtl"] = bool(ARABIC.search(it["original"]))
    return items


def _transcript(exchanges, ctx):
    rows = []
    for ex in exchanges:
        q, a = ex.get("question") or {}, ex.get("answer") or {}
        rows.append({
            "n": ex.get("n"),
            "asks": q.get("asks"),
            "asks_label": ctx.label(q.get("asks")) if q.get("asks") else None,
            "kind": q.get("kind"),
            "question": q.get("text"),
            "answer": a.get("text"),
            "question_rtl": bool(ARABIC.search(q.get("text") or "")),
            "answer_rtl": bool(ARABIC.search(a.get("text") or "")),
            "forwards_question": bool(q.get("forwards_question")),
            "medical_question": a.get("medical_question"),
        })
    return rows


# --- sections ----------------------------------------------------------------------------------------------

def _sections(category, facts, summary, patient, exchanges, closing, ctx):
    order = ctx.category_fields(category)
    rank = {f: i for i, f in enumerate(order)}
    common = set(ctx.common_fields)

    def ranked(fs):
        return sorted(fs, key=lambda f: (f["field"] != "chief_complaint", rank.get(f["field"], 999)))

    treatments = [f for f in facts if f["field"] in TREATMENT_FIELDS]
    story = ranked([f for f in facts if f["field"] in common
                    and f["field"] not in ("red_flags", "associated_symptoms", "other_symptom", *TREATMENT_FIELDS)])
    specialty = ranked([f for f in facts if f["field"] not in common or f["field"] in ("associated_symptoms", "other_symptom")])
    status_rank = {"reported": 0, "unclear": 1, "unknown": 2, "denied": 3}
    specialty.sort(key=lambda f: status_rank.get(f.get("status"), 1))  # stable: keeps the specialty's order inside each status

    sections = [
        {"id": "reported", "title": SECTION_TITLES["reported"], "kind": "facts", "facts": story + specialty + treatments,
         "empty": "Aucune information recueillie pendant l'entretien."},
        _chronology_section(facts, common),
        _record_section(category, patient, summary, exchanges),
        _coverage_section(summary, facts, exchanges, closing, ctx),
        {"id": "note", "title": SECTION_TITLES["note"], "kind": "note"},
    ]
    return sorted(sections, key=lambda s: DEFAULT_SECTION_ORDER.index(s["id"]))


CHRONO_SKIP = {"chief_complaint", "onset_duration", "red_flags", "associated_symptoms", "other_symptom", *TREATMENT_FIELDS}


def _chronology_section(facts, common):
    """The episode as a timeline, built only from what the patient reported:
    the main complaint (with its onset and its description), the other reported signs, then the treatments
    taken with their moment (treatments_taken.normalized_value.label). A moment the patient did not give stays None."""
    reported = [f for f in facts if f.get("status") == "reported" and f.get("summary")]
    events = []
    complaint = next((f for f in reported if f["field"] == "chief_complaint"), None)
    if complaint:
        onset = next((f for f in reported if f["field"] == "onset_duration"), None)
        details = [f for f in reported if f["field"] in common and f["field"] not in CHRONO_SKIP]
        events.append({
            "id": complaint["id"],
            "when": _lower_first(onset["summary"]) if onset else None,
            "title": complaint["summary"],
            "detail": _capitalize("; ".join(_lower_first(f["summary"]) for f in details)) or None,
            "sources": [f["label"] for f in [complaint, onset, *details] if f],
        })
    for f in reported:
        if f["field"] in common and f["field"] not in ("associated_symptoms", "other_symptom"):
            continue
        same = f["summary"].strip().lower() == f["label"].lower()
        if complaint and _fold(f["summary"]) == _fold(complaint["summary"]):
            continue  # already the main complaint
        events.append({"id": f["id"], "when": None, "title": f["summary"] if not same else f["label"],
                       "detail": None, "sources": [f["label"]]})
    for f in reported:
        if f["field"] not in TREATMENT_FIELDS:
            continue
        what = f.get("normalized")
        title = f"Prise de {_lower_first(what)}" if f.get("when") and what else f["summary"]
        events.append({"id": f["id"], "when": f.get("when"), "title": _capitalize(title),
                       "detail": f["summary"] if title != f["summary"] else None, "sources": [f["label"]]})
    return {"id": "chronology", "title": SECTION_TITLES["chronology"], "kind": "chronology", "events": events,
            "empty": "Aucun élément daté ou rapporté à placer dans le temps."}


def _record_section(category, patient, summary, exchanges):
    flagged = _discrepancy_paths(summary, exchanges)
    present = [k for k in ALL_PROFILE_SECTIONS if k in patient]
    preferred = SPECIALTY_PROFILE_ORDER.get(category, list(ALL_PROFILE_SECTIONS))
    open_keys = [k for k in ("allergies",) + tuple(preferred) if k in present]
    if "medications" in present and "medications" not in open_keys:
        open_keys.insert(1, "medications")
    open_keys = list(dict.fromkeys(open_keys))
    folded_keys = [k for k in present if k not in open_keys]
    return {
        "id": "record", "title": SECTION_TITLES["record"], "kind": "record",
        "note": "Dossier permanent du patient, pas l'entretien. Classé pour la spécialité ; rien n'est retiré.",
        "profile": [_profile_block(k, patient[k], flagged) for k in open_keys],
        "folded": [_profile_block(k, patient[k], flagged) for k in folded_keys],
    }


def _discrepancy_paths(summary, exchanges) -> Dict[str, str]:
    paths = {}
    items = (summary or {}).get("profile_discrepancies") or [
        d for ex in exchanges for d in (ex.get("answer") or {}).get("profile_discrepancies") or []]
    for d in items:
        if d.get("profile_path"):
            paths[d["profile_path"]] = d.get("note_fr") or "Écart signalé"
    return paths


def _profile_block(key: str, value: Any, flagged: Dict[str, str]) -> Dict[str, Any]:
    block = {"key": key, "title": PROFILE_SECTION_TITLES[key], "status": "present", "items": []}
    if key == "female_profile":
        block["items"] = [{"text": t} for t in _female_profile_lines(value or {})]
        return block
    status = value.get("status") if isinstance(value, dict) else ("present" if value else "unknown")
    items = value.get("items", []) if isinstance(value, dict) else (value or [])
    block["status"] = status
    for i, it in enumerate(items):
        text, detail = _profile_item_text(key, it)
        entry = {"text": text, "detail": detail}
        flag = flagged.get(f"patient.{key}.items[{i}]")
        if flag:
            entry["flag"] = flag
        block["items"].append(entry)
    if not block["items"]:
        block["empty"] = {"none": "Aucun", "unknown": "Non renseigné"}.get(status, "Non renseigné")
    return block


def _profile_item_text(key: str, it: Any) -> Tuple[str, Optional[str]]:
    if not isinstance(it, dict):
        return str(it), None
    if key == "medical_history":
        return it.get("condition", ""), _since(it.get("since_year"))
    if key == "previous_diagnoses":
        return it.get("diagnosis", ""), " · ".join(str(p) for p in [it.get("year"), it.get("diagnosed_by")] if p) or None
    if key == "medications":
        main = " ".join(str(p) for p in [it.get("name"), it.get("dose")] if p)
        extra = " · ".join(str(p) for p in [it.get("frequency"), it.get("indication")] if p)
        return main, extra or None
    if key == "surgical_history":
        return it.get("procedure", ""), str(it["year"]) if it.get("year") else None
    if key == "family_history":
        return f"{it.get('relative', 'Famille')} · {it.get('condition', '')}", None
    if key == "lifestyle":
        return f"{it.get('aspect', '')} : {it.get('details', '')}".strip(" :"), None
    if key == "hospitalization_history":
        return it.get("reason", ""), str(it["year"]) if it.get("year") else None
    if key == "ongoing_follow_up":
        return it.get("reason", ""), " · ".join(str(p) for p in [it.get("specialty"), it.get("frequency")] if p) or None
    if key == "vaccinations":
        return it.get("vaccine", ""), str(it["year"]) if it.get("year") else None
    if key == "allergies":
        a = _allergy_text(it)
        return a["substance"] or "", " · ".join(p for p in [a["reaction"], a["type"]] if p) or None
    return ", ".join(f"{k} : {v}" for k, v in it.items() if v not in (None, "")), None


def _female_profile_lines(fp: Dict[str, Any]) -> List[str]:
    lines = []
    if "menopause" in fp:
        lines.append("Ménopausée" if fp.get("menopause") else "Non ménopausée")
    if fp.get("cycle") and fp["cycle"] != "unknown":
        lines.append(f"Cycles {FRENCH_ENUMS.get(fp['cycle'], fp['cycle']).lower()}")
    preg = (fp.get("pregnancy") or {}).get("status")
    if preg and preg != "unknown":
        lines.append(FRENCH_ENUMS.get(preg, preg))
    gp = [f"{fp['pregnancies_count']} grossesse{'s' if fp['pregnancies_count'] > 1 else ''}" if fp.get("pregnancies_count") is not None else "",
          f"{fp['births_count']} naissance{'s' if fp['births_count'] > 1 else ''}" if fp.get("births_count") is not None else "",
          f"{fp['miscarriages_count']} fausse{'s' if fp['miscarriages_count'] > 1 else ''} couche{'s' if fp['miscarriages_count'] > 1 else ''}" if fp.get("miscarriages_count") else ""]
    if any(gp):
        lines.append(", ".join(p for p in gp if p))
    if fp.get("delivery_modes"):
        lines.append("Accouchement : " + ", ".join(FRENCH_ENUMS.get(m, m) for m in fp["delivery_modes"]))
    if fp.get("cycle_anomalies"):
        lines.append("Anomalies du cycle : " + ", ".join(FRENCH_ENUMS.get(m, m) for m in fp["cycle_anomalies"]))
    if fp.get("menarche_age"):
        lines.append(f"Ménarche à {fp['menarche_age']} ans")
    if fp.get("last_period_date"):
        lines.append(f"Dernières règles le {fp['last_period_date']}")
    if fp.get("contraception"):
        lines.append(f"Contraception : {fp['contraception']}")
    return lines


def _coverage_section(summary, facts, exchanges, closing, ctx):
    s = summary or {}
    refused = [{"field": r.get("field"), "label": ctx.label(r.get("field", "")), "note": r.get("note")}
               for r in s.get("refused_information", []) if isinstance(r, dict)]
    skipped = [{"field": r.get("field"), "label": ctx.label(r.get("field", "")), "note": r.get("note")}
               for r in s.get("skipped_information", []) if isinstance(r, dict)]
    unanswered = [{"field": f, "label": ctx.label(f)} for f in s.get("unanswered_fields", [])]
    answered = [f for f in facts if f.get("response_status") == "answered"]
    return {
        "id": "coverage", "title": SECTION_TITLES["coverage"], "kind": "coverage",
        "counts": {
            "answered": len(answered),
            "refused": len(refused),
            "skipped": len(skipped),
            "unanswered": len(unanswered),
            "unknown": sum(1 for f in answered if f.get("status") == "unknown"),
        },
        "refused": refused,
        "skipped": skipped,
        "unanswered": unanswered,
        "closing_label": CLOSING_LABELS.get(closing.get("type"), ""),
        "incomplete_reason": INCOMPLETE_REASONS.get(closing.get("incomplete_reason"), closing.get("incomplete_reason")),
        "exchange_count": len(exchanges),
    }


# --- small text helpers ------------------------------------------------------------------------------------

def _age_sex_phrase(patient: Dict[str, Any]) -> str:
    noun = {"female": "Femme", "male": "Homme"}.get(patient.get("sex"), "Patient")
    return f"{noun} de {patient['age']} ans" if patient.get("age") is not None else noun


def _since(year: Any) -> Optional[str]:
    return f"depuis {year}" if year else None


def _plain(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, dict):
        if "name" in value:
            return " ".join(str(value[k]) for k in ("name", "dose", "frequency") if value.get(k))
        return ", ".join(f"{v}" for v in value.values() if v not in (None, ""))
    if isinstance(value, list):
        return ", ".join(_plain(v) or "" for v in value)
    return str(value)


def _strip_period(text: str) -> str:
    return (text or "").strip().rstrip(".").strip()


def _capitalize(text: Optional[str]) -> Optional[str]:
    return text[:1].upper() + text[1:] if text else text


def _lower_first(text: str) -> str:
    if not text:
        return text
    if len(text) > 1 and text[:2].isupper():
        return text
    return text[:1].lower() + text[1:]


# ---------------------------------------------------------------------------------------------------------
# Markdown export (secondary to the doctor interface)
# ---------------------------------------------------------------------------------------------------------

def filter_default_val(val: Any, default: str = "Non renseigné") -> str:
    if val is None or str(val).strip() in ("", "nan"):
        return default
    return str(val)


def filter_trans_enum(val: Any) -> str:
    if val is None:
        return "Non renseigné"
    return FRENCH_ENUMS.get(str(val).strip().lower(), str(val))


def get_jinja_environment(template_dir: Optional[str] = None) -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(template_dir or HERE),
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["default_val"] = filter_default_val
    env.filters["trans_enum"] = filter_trans_enum
    return env


def adapt_record_context(record: Dict[str, Any], review: Optional[Dict[str, Any]] = None,
                         ctx: Optional[ClinicalContext] = None) -> Dict[str, Any]:
    """Template context: the structured report, plus an `alerts` block callers may extend
    (alerts['to_clarify'] is a list of plain strings)."""
    report = apply_review(build_report(record, ctx), review)
    red_flags = [a["text"] for a in report["attention"] if a["kind"] == "warning_sign"]
    to_clarify = [a["text"] for a in report["attention"] if a["kind"] == "to_clarify"]
    sections = {s["id"]: s for s in report["sections"]}
    return {
        "report": report,
        "sections": sections,
        "ordered_sections": [sections[k] for k in report["section_order"] if k in sections],
        "alerts": {"red_flags": red_flags, "to_clarify": to_clarify},
        "meta": record.get("meta") or {},
    }


def render_clinical_report(record: Dict[str, Any], template_name: str = "report_template_fr.md.j2",
                           review: Optional[Dict[str, Any]] = None) -> str:
    env = get_jinja_environment()
    return env.get_template(template_name).render(**adapt_record_context(record, review))


def generate_and_save_report(record: Dict[str, Any], output_path: str,
                             review: Optional[Dict[str, Any]] = None) -> str:
    report_md = render_clinical_report(record, review=review)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(report_md)
    return report_md
