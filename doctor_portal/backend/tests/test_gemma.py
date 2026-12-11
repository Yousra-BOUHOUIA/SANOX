"""summary_fr and headline generation with a stand-in for Gemma (no model runs in these tests)."""

import json

import httpx

from sanox_doctor import gemma as gm
from sanox_doctor.gemma import GemmaService, OllamaChat, check_headline

from conftest import record


class FakeGemma:
    """Answers Task 3 with a fixed summary and the headline prompt with a fixed line, and records the calls."""

    def __init__(self, summary=None, headline="Femme de 76 ans, essoufflement à l'effort depuis 3 mois"):
        self.summary = summary
        self.headline = headline
        self.calls = []

    def __call__(self, messages, max_tokens, fmt=None):
        self.calls.append(messages)
        if "première ligne" in messages[0]["content"]:
            return json.dumps({"headline": self.headline}, ensure_ascii=False)
        return "```json\n" + json.dumps(self.summary, ensure_ascii=False) + "\n```"


def test_without_gemma_nothing_is_generated(ctx):
    rec = record("REC-000395")
    rec.pop("summary_fr")
    service = GemmaService(None, ctx)
    result = service.summarize(rec)
    assert result.summary is None and "pas connecté" in result.issues[0]
    assert service.headline(rec, None)["source"] == "composed"


def test_valid_summary_is_kept_and_uses_the_project_prompt(ctx):
    rec = record("REC-000395")
    expected = rec.pop("summary_fr")
    fake = FakeGemma(expected)
    result = GemmaService(fake, ctx).summarize(rec)
    assert result.issues == [] and result.summary == expected
    system = fake.calls[0][0]["content"]
    assert "summary_fr" in system or "Task 3" in system or "TASK" in system.upper()
    assert any("REC" not in m["content"] for m in fake.calls[0])


def test_invented_quote_is_rejected(ctx):
    rec = record("REC-000395")
    summary = rec.pop("summary_fr")
    summary["collected_information"][0]["original_answer"] = "عندي وجع في الصدر من عام"
    result = GemmaService(FakeGemma(summary), ctx).summarize(rec)
    assert result.summary is None
    assert any("introuvable" in i for i in result.issues)


def test_arabic_in_french_summary_is_rejected(ctx):
    rec = record("REC-000395")
    summary = rec.pop("summary_fr")
    summary["text"] = summary["text"] + " ينقص عليا النفس"
    result = GemmaService(FakeGemma(summary), ctx).summarize(rec)
    assert result.summary is None and result.issues


def test_field_outside_specialty_is_rejected(ctx):
    rec = record("REC-000395")
    summary = rec.pop("summary_fr")
    item = dict(summary["collected_information"][1])
    item["field"] = "visual_acuity_change"
    summary["collected_information"].append(item)
    result = GemmaService(FakeGemma(summary), ctx).summarize(rec)
    assert result.summary is None


def test_unreadable_output(ctx):
    rec = record("REC-000395")
    rec.pop("summary_fr")
    result = GemmaService(lambda m, n, f=None: "désolé", ctx).summarize(rec)
    assert result.summary is None and "illisible" in result.issues[0]


def test_gemma_headline_is_used_when_it_checks_out(ctx):
    rec = record("REC-000395")
    out = GemmaService(FakeGemma(), ctx).headline(rec, rec["summary_fr"])
    assert out == {"text": "Femme de 76 ans, essoufflement à l'effort depuis 3 mois", "source": "gemma"}


def test_headline_with_an_invented_number_falls_back(ctx):
    rec = record("REC-000395")
    out = GemmaService(FakeGemma(headline="Femme de 76 ans, essoufflement depuis 8 mois"), ctx).headline(rec, rec["summary_fr"])
    assert out["source"] == "composed" and "8" in out["rejected"]


def test_check_headline_rules():
    payload = {"age": 42, "synthese": "Mal de gorge depuis 3 jours"}
    assert check_headline('{"headline": "Femme de 42 ans, mal de gorge depuis 3 jours."}', payload)[0].endswith("3 jours")
    assert check_headline('{"headline": "ألم"}', payload)[1] == "pas en français"
    assert check_headline("", payload)[1] == "vide"


def test_ollama_request_shape(monkeypatch):
    seen = {}

    def fake_post(url, json=None, timeout=None):
        seen.update(url=url, payload=json)
        return httpx.Response(200, json={"message": {"content": " ok "}}, request=httpx.Request("POST", url))

    monkeypatch.setattr(gm.httpx, "post", fake_post)
    out = OllamaChat("http://127.0.0.1:11434/", "gemma4:31b")([{"role": "user", "content": "x"}], 64)
    assert out == "ok"
    assert seen["url"] == "http://127.0.0.1:11434/api/chat"
    opts = seen["payload"]["options"]
    assert seen["payload"]["think"] is False and opts["temperature"] == 0.0 and opts["top_k"] == 1 and opts["seed"] == 0
