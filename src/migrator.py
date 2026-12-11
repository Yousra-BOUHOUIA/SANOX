"""
EL HAL - Record Migrator & Auto-Repair
Upgrades legacy pre-v4.4 records (e.g. patient_dermatology.json) to strict v1.0.0 schema compliance.
Ensures pure French synthesis (zero Arabic characters inside summary_fr.text/summary).
"""
import re
import copy
from typing import Dict, Any, List

FIELD_REMAP = {
    "itching": "pruritus"
}

ARABIC_RE = re.compile(r"[\u0600-\u06FF]")

CATEGORY_FR = {
    "general_medicine": "médecine générale",
    "cardiology": "cardiologie",
    "neurology": "neurologie",
    "gastroenterology": "gastro-entérologie",
    "pulmonology": "pneumologie",
    "gynecology": "gynécologie",
    "urology": "urologie",
    "dermatology": "dermatologie",
    "ent": "ORL",
    "ophthalmology": "ophtalmologie",
    "orthopedics_rheumatology": "rhumatologie / orthopédie",
    "endocrinology": "endocrinologie",
}

FIELD_FR = {
    "chief_complaint": "Motif principal",
    "onset_duration": "Durée d'évolution",
    "onset_mode": "Mode d'apparition",
    "location": "Localisation",
    "severity": "Intensité",
    "character": "Caractéristiques",
    "pruritus": "Prurit (démangeaisons)",
    "skin_rash": "Éruption cutanée",
    "triggers": "Facteurs déclenchants",
    "relieving_factors": "Facteurs calmants",
    "progression": "Évolution",
    "treatments_taken": "Traitements déjà pris",
    "associated_symptoms": "Symptômes associés",
    "impact_daily_life": "Retentissement quotidien",
    "red_flags": "Signes d'alerte",
    "previous_episodes": "Épisodes antérieurs",
    "frequency": "Fréquence",
    "fever": "Fièvre",
    "palpitations": "Palpitations",
    "shortness_of_breath": "Essoufflement / dyspnée",
    "fainting": "Malaise / perte de connaissance",
    "dizziness": "Vertiges / étourdissements",
    "weakness_or_numbness": "Faiblesse ou engourdissement",
    "vision_changes": "Troubles visuels",
    "relation_to_meals": "Lien avec les repas",
    "nausea_vomiting": "Nausées / vomissements",
    "stool_changes": "Troubles du transit",
    "cough": "Toux",
    "menstrual_changes": "Troubles du cycle menstruel",
    "abnormal_bleeding": "Saignements anormaux",
    "pregnancy_possibility": "Possibilité de grossesse",
    "dysuria_burning": "Brûlures mictionnelles",
    "urinary_frequency": "Fréquence urinaire",
    "hematuria": "Sang dans les urines (hématurie)",
    "ear_pain": "Douleur auriculaire (otalgie)",
    "hearing_loss": "Baisse de l'audition",
    "eye_pain": "Douleur oculaire",
    "joint_pain": "Douleur articulaire",
    "mobility_function_limit": "Limitation de la mobilité",
    "appetite_weight_change": "Variation d'appétit ou de poids",
    "fatigue": "Fatigue / asthénie",
    "patient_expectations": "Attentes du patient",
}


def migrate_record_to_v1(rec: Dict[str, Any], idx: int = 1) -> Dict[str, Any]:
    """
    Idempotently upgrades legacy team records to v1.0.0 compliance:
    1. Sets schema_version to '1.0.0'
    2. Ensures meta.record_id exists (e.g., REC-2000 series)
    3. Renames legacy fields ('itching' -> 'pruritus')
    4. Guarantees response_status, status, and value in extracted items (respecting R7 on refused/skipped)
    5. Converts legacy flat array 'summary' into consolidated pure-French 'summary_fr' object
    6. Syncs conversation_status with closing.type
    """
    r = copy.deepcopy(rec)
    r["schema_version"] = "1.0.0"

    if "meta" not in r:
        r["meta"] = {}
    if "record_id" not in r["meta"]:
        r["meta"]["record_id"] = f"REC-{2000 + idx:04d}"
    if "source" not in r["meta"]:
        r["meta"]["source"] = "synthetic"
    if "split" not in r["meta"]:
        r["meta"]["split"] = "train"
    if "author" not in r["meta"]:
        r["meta"]["author"] = "Team Data Collection"

    forwarded_questions: List[str] = []
    refused_info: List[Dict[str, Any]] = []
    skipped_info: List[Dict[str, Any]] = []

    # Process exchanges
    for ex in r.get("conversation", {}).get("exchanges", []):
        q = ex.get("question", {})
        if q.get("asks") in FIELD_REMAP:
            q["asks"] = FIELD_REMAP[q["asks"]]
        if "profile_fields_used" not in q:
            q["profile_fields_used"] = []

        ans = ex.get("answer", {})
        if ans.get("medical_question"):
            forwarded_questions.append(ans["medical_question"])

        for ext in ans.get("extracted", []):
            if ext.get("field") in FIELD_REMAP:
                ext["field"] = FIELD_REMAP[ext["field"]]
            ext.setdefault("response_status", "answered")
            if ext["response_status"] == "answered":
                ext.setdefault("status", "reported")
                if not ext.get("value"):
                    ext["value"] = ans.get("text", "")
            else:
                fld = ext.get("field")
                for k in ("status", "value", "normalized_value", "details"):
                    ext.pop(k, None)
                if ext["response_status"] == "refused" and fld:
                    refused_info.append({"field": fld, "note": "Information refusée par le patient."})
                elif ext["response_status"] == "skipped" and fld:
                    skipped_info.append({"field": fld, "note": "Information non abordée."})

    closing_type = r.get("conversation", {}).get("closing", {}).get("type", "completed")

    # Migrate legacy array summary -> structured pure-French summary_fr object
    if "summary" in r and "summary_fr" not in r:
        old_summary = r.pop("summary")
        ex_map = {ex.get("n"): ex.get("answer", {}) for ex in r.get("conversation", {}).get("exchanges", [])}
        consolidated: Dict[str, Dict[str, Any]] = {}
        for item in old_summary:
            fld = FIELD_REMAP.get(item.get("field"), item.get("field"))
            st = item.get("status", "reported")
            if st == "uncertain":
                st = "unclear"
            ans_obj = ex_map.get(item.get("exchange"), {})
            orig_val = ans_obj.get("text", "")
            for ext in ans_obj.get("extracted", []):
                if ext.get("field") == fld and ext.get("value"):
                    orig_val = ext["value"]
                    break

            raw_fr_val = item.get("value")
            if isinstance(raw_fr_val, str) and raw_fr_val.strip() and not ARABIC_RE.search(raw_fr_val):
                fr_val = raw_fr_val.strip()
            else:
                lbl = FIELD_FR.get(fld, fld.replace("_", " "))
                if st == "denied":
                    fr_val = f"Absence de {lbl.lower()} déclarée."
                elif st == "unclear":
                    fr_val = f"Information imprécise concernant {lbl.lower()}."
                else:
                    fr_val = f"{lbl} rapporté(e)."

            consolidated[fld] = {
                "field": fld,
                "response_status": "answered",
                "status": st,
                "original_answer": orig_val,
                "summary": fr_val,
            }

        collected_info = list(consolidated.values())
        p_name = r.get("patient", {}).get("full_name", "Patient")
        p_age = r.get("patient", {}).get("age", "")
        cat_fr = CATEGORY_FR.get(r.get("category", ""), "médecine générale")
        summary_sentences = [f"{p_name}, {p_age} ans, consulte en {cat_fr}."]
        for ci in collected_info:
            fld_lbl = FIELD_FR.get(ci["field"], ci["field"].replace("_", " ").capitalize())
            if ci["status"] in ("reported", "denied", "unclear"):
                summary_sentences.append(f"{fld_lbl} : {ci['summary'].rstrip('.')}.")
        if forwarded_questions:
            summary_sentences.append("Questions médicales transmises au médecin.")

        r["summary_fr"] = {
            "conversation_status": closing_type,
            "text": " ".join(summary_sentences),
            "collected_information": collected_info,
            "unanswered_fields": [],
            "refused_information": refused_info,
            "skipped_information": skipped_info,
            "medical_questions_forwarded": forwarded_questions,
            "profile_discrepancies": [],
        }
    elif "summary_fr" in r:
        r["summary_fr"]["conversation_status"] = closing_type

    return r
