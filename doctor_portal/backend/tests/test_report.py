import report_generator as rg

from conftest import record, records


def test_every_train_and_validation_record_builds(ctx):
    seen_categories = set()
    for rec in records():
        rep = rg.build_report(rec, ctx)
        seen_categories.add(rep["category"])
        allowed = set(ctx.category_fields(rec["category"]))
        for fact in rg.iter_facts(rep):
            assert fact["field"] in allowed or rep["summary_status"] != "ready", (rec["meta"]["record_id"], fact["field"])
        assert [s["id"] for s in rep["sections"]] == list(rg.DEFAULT_SECTION_ORDER)
        assert rep["headline"]["text"]
    assert len(seen_categories) == 10  # pulmonology and orthopedics have no train/validation interviews


def test_one_reported_section_and_no_alert_section(ctx):
    rep = rg.build_report(record("REC-000395"), ctx)
    assert [s["id"] for s in rep["sections"]] == ["record", "reported", "chronology", "coverage", "note"]
    reported = next(s for s in rep["sections"] if s["id"] == "reported")
    fields = [f["field"] for f in reported["facts"]]
    assert fields[0] == "chief_complaint" and "red_flags" not in fields
    assert fields.index("cough") < fields.index("palpitations")  # reported signs before denied ones
    assert fields[-1] == "treatments_taken"


def test_chronology_timeline(ctx):
    rec = record("REC-000395")
    item = next(i for i in rec["summary_fr"]["collected_information"] if i["field"] == "treatments_taken")
    item["normalized_value"] = {"value": "paracétamol", "label": "hier soir et ce matin"}
    events = next(s for s in rg.build_report(rec, ctx)["sections"] if s["id"] == "chronology")["events"]
    first = events[0]
    assert (first["when"], first["title"]) == ("depuis 3 mois", "Essoufflement")
    assert "6/10" in first["detail"] and "Début" in first["sources"]
    assert [e["title"] for e in events].count("Essoufflement") == 1  # the main complaint is not repeated
    assert events[-1]["when"] == "hier soir et ce matin" and events[-1]["title"] == "Prise de paracétamol"
    assert all(e["when"] is None for e in events[1:-1])  # no invented dates
    assert "| hier soir et ce matin | **Prise de paracétamol**" in rg.render_clinical_report(rec)


def test_original_words_are_kept_next_to_french(ctx):
    rep = rg.build_report(record("REC-000395"), ctx)
    motif = next(f for f in rg.iter_facts(rep) if f["field"] == "chief_complaint")
    assert motif["summary"] == "Essoufflement"
    assert motif["original"] and motif["original_rtl"]
    assert motif["exchange"] == 1


def test_unknown_answers_stay_unknown(ctx):
    rep = rg.build_report(record("REC-000395"), ctx)
    fact = next(f for f in rg.iter_facts(rep) if f["field"] == "character")
    assert fact["status"] == "unknown"


def test_record_section_folds_but_keeps_everything(ctx):
    rec = record("REC-000395")
    rep = rg.build_report(rec, ctx)
    sec = next(s for s in rep["sections"] if s["id"] == "record")
    keys = [b["key"] for b in sec["profile"]] + [b["key"] for b in sec["folded"]]
    assert keys[:2] == ["allergies", "medical_history"] or "allergies" in keys[:3]
    assert "female_profile" in keys and "surgical_history" in keys
    meds = next(b for b in sec["profile"] if b["key"] == "medications")
    assert any(it.get("flag") for it in meds["items"])  # the discrepancy on the stopped treatment


def test_missing_summary_is_pending_not_invented(ctx):
    rec = record("REC-000395")
    rec.pop("summary_fr")
    rep = rg.build_report(rec, ctx)
    assert rep["summary_status"] == "pending"
    assert "en attente" in rep["headline"]["text"]
    for fact in rg.iter_facts(rep):
        assert fact["summary"] is None


def test_abbreviation_index():
    ix = rg.AbbreviationIndex.load()
    assert ix.find("Cardio: HTA, AVC en 2019, PA à 16") == ["HTA", "AVC", "PA"]
    assert ix.find("Coût 3 000 DA par mois") == []
    assert ix.find("Dr Benali, HTAP") == ["HTAP"]  # "Dr" is not "DR"
    dg = ix.describe("DG", "endocrinology")
    assert dg["ambiguous"] and dg["expansion"] is None
    assert dg["meanings"][0]["meaning"] == "diabète gestationnel"  # the specialty's meaning is listed first
    assert ix.describe("AVC")["ambiguous"] is False  # exact duplicate entries are merged


def test_apply_review_keeps_generated_text(ctx):
    rep = rg.build_report(record("REC-000395"), ctx)
    review = {"headline": "Essoufflement d'effort", "edits": {"chief_complaint:1": "Dyspnée d'effort"},
              "section_order": ["record", "reported"], "note": "À revoir", "exam_items": ["TA"]}
    out = rg.apply_review(rep, review)
    fact = next(f for f in rg.iter_facts(out) if f["id"] == "chief_complaint:1")
    assert fact["summary"] == "Dyspnée d'effort" and fact["generated"] == "Essoufflement" and fact["edited"]
    assert out["headline"]["source"] == "doctor"
    assert out["section_order"][:2] == ["record", "reported"] and len(out["section_order"]) == len(rg.DEFAULT_SECTION_ORDER)


def test_markdown_export(ctx):
    md = rg.render_clinical_report(record("REC-000395"))
    assert md.startswith("# Brief pré-consultation · Cardiologie")
    assert "| Motif | Essoufflement |" in md
    assert "Murmure" not in md and "____" not in md
    assert "Mots du patient" not in md and "ينقص" not in md  # no chat in the doctor's document
    assert "**AVC** : accident vasculaire cérébral" in md


def test_notebook_context_is_still_compatible():
    ctx = rg.adapt_record_context(record("REC-000395"))
    assert {"report", "sections", "ordered_sections", "alerts", "meta"} <= set(ctx)
    ctx["alerts"]["to_clarify"].append("x")  # SANOX_notebooks pipeline.render_report appends here
    env = rg.get_jinja_environment()
    assert env.get_template("report_template_fr.md.j2").render(**ctx)


def test_composed_headline_mentions_a_reported_warning_sign(ctx):
    rep = rg.build_report(record("REC-000774"), ctx)
    assert rep["headline"]["text"].endswith("signe d'alerte rapporté")
    assert not rg.build_report(record("REC-000395"), ctx)["headline"]["text"].endswith("rapporté")


def test_export_shows_an_abbreviation_left_unexpanded(ctx):
    rec = record("REC-000395")
    md = rg.render_clinical_report(rec, review={"note": "DG à revoir", "abbreviation_choices": {"AVC": "__keep__"}})
    assert "DG à revoir" in md
    ctx_ = rg.adapt_record_context(rec, {"abbreviation_choices": {"DG": "__keep__"}})
    ctx_["report"]["abbreviations"].append({"abbreviation": "DG", "ambiguous": True, "expansion": None,
                                            "meanings": [{"meaning": "diagnostic"}, {"meaning": "diabète gestationnel"}]})
    out = rg.get_jinja_environment().get_template("report_template_fr.md.j2").render(**ctx_)
    assert "**DG** : laissée sans développement par le médecin (diagnostic / diabète gestationnel)" in out
