"""The profile wizard's newer questions: past diagnoses, vaccines, alcohol and women's health."""
import json

import jsonschema
import pytest

from sanox_patient import paths
from sanox_patient.profile_form import apply, schema_profile, steps_for

SCHEMA = json.loads((paths.SANOX_ROOT / "schemas" / "patient_record_schema.json").read_text(encoding="utf-8"))
PATIENT = jsonschema.Draft202012Validator({**SCHEMA["properties"]["patient"], "$defs": SCHEMA["$defs"]})
BLOCKS = ("medical_history", "medications", "allergies", "surgical_history", "family_history", "lifestyle",
          "previous_diagnoses", "hospitalization_history", "ongoing_follow_up")


def blank(sex):
    return {"patient_id": "P-800001", "full_name": "Test", "age": 34, "sex": sex,
            **{k: {"status": "unknown", "items": []} for k in BLOCKS}}


def test_women_answers_become_a_valid_female_profile():
    p = blank("female")
    for key, choices, other in [("pregnancies", [], "7"), ("births", ["2"], None),
                                ("delivery", ["vaginal", "caesarean"], None), ("miscarriages", ["0"], None),
                                ("cycle", ["regular"], None)]:
        p = apply(p, key, choices, other, False)
    out = schema_profile(p)
    assert not list(PATIENT.iter_errors(out))
    fp = out["female_profile"]
    assert (fp["pregnancies_count"], fp["births_count"], fp["miscarriages_count"]) == (7, 2, 0)
    assert fp["delivery_modes"] == ["vaginal", "caesarean"]
    assert "births_count" not in apply(p, "births", [], None, True)["female_profile"]  # skipped: not known


def test_diagnoses_vaccines_and_alcohol_reach_the_schema_blocks():
    p = blank("male")
    p = apply(p, "diagnoses", ["tuberculose"], "kyste au foie", False)
    p = apply(p, "vaccines", ["none"], None, False)
    p = apply(p, "alcohol", ["parfois"], None, False)
    out = schema_profile(p)
    assert not list(PATIENT.iter_errors(out))
    assert [i["diagnosis"] for i in out["previous_diagnoses"]["items"]] == ["Tuberculose", "kyste au foie"]
    assert out["vaccinations"] == {"status": "none", "items": []}
    assert {"aspect": "Alcool", "details": "Consommation occasionnelle"} in out["lifestyle"]["items"]


@pytest.mark.parametrize("key,choices,other", [("births", [], "deux"), ("births", ["2"], "3"), ("births", [], "99")])
def test_counts_take_one_plain_number(key, choices, other):
    with pytest.raises(ValueError):
        apply(blank("female"), key, choices, other, False)


def test_men_never_see_the_womens_questions():
    keys = {s["key"] for s in steps_for(blank("male"))}
    assert not keys & {"cycle", "pregnancy", "pregnancies", "births", "delivery", "miscarriages"}
    assert {"diagnoses", "vaccines", "alcohol"} <= keys
    with pytest.raises(ValueError):
        apply(blank("male"), "births", ["1"], None, False)
