"""
Prompt for the one-line reason at the top of the doctor's brief. Kept apart from the Task 1-3 prompts
(src/contracts.py, SANOX_notebooks/elhal_shared/gemma_prompts.py), which are reused unchanged.
"""

from typing import Any, Dict

HEADLINE_SYSTEM_PROMPT = """Tu prépares la première ligne d'un brief de pré-consultation lu par un médecin.

Écris UNE seule phrase en français qui dit pourquoi le patient consulte.
- Commence par « Femme de N ans, » ou « Homme de N ans, » (N = âge fourni).
- Utilise uniquement les informations de la synthèse fournie : motif, durée, éléments marquants.
- Si un signe d'alerte a été rapporté, il apparaît dans la phrase.
- Aucun diagnostic, aucune hypothèse, aucun conseil, aucun mot rassurant ou alarmant ajouté.
- N'invente ni chiffre, ni durée, ni antécédent. N'écris pas ce qui est inconnu.
- Pas d'abréviation qui ne figure pas déjà dans la synthèse.
- 160 caractères au maximum.

Réponds uniquement avec un objet JSON : {"headline": "..."}"""


def headline_user_payload(record: Dict[str, Any], summary: Dict[str, Any], category_label: str) -> Dict[str, Any]:
    patient = record.get("patient") or {}
    closing = (record.get("conversation") or {}).get("closing") or {}
    return {
        "age": patient.get("age"),
        "sexe": {"female": "femme", "male": "homme"}.get(patient.get("sex"), "non précisé"),
        "orientation": category_label,
        "statut_entretien": closing.get("type"),
        "signe_d_alerte": closing.get("escalation_reason"),
        "synthese": summary.get("text", ""),
        "informations": [
            {"champ": i.get("field"), "statut": i.get("status") or i.get("response_status"), "resume": i.get("summary")}
            for i in summary.get("collected_information", []) if isinstance(i, dict)
        ],
    }
