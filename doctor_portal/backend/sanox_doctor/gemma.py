"""
Gemma calls made when an interview reaches the doctor:

* Task 3, the French summary (summary_fr), with the project's own prompts: src/contracts.py through the shared
  GemmaPromptKit (format spec + worked examples), the same requests as in the evaluation notebooks.
* The one-line reason shown at the top of the brief (prompts.HEADLINE_SYSTEM_PROMPT).

Every output is checked before it is kept. A summary_fr that fails the schema, quotes words the patient never
said or contains Arabic script is not saved; a headline that mentions a number absent from the summary is
replaced by the composed line. When Gemma is not configured, nothing is generated and the report says so.
"""

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from . import paths  # noqa: F401  (puts the SANOX root on sys.path)
from .prompts import HEADLINE_SYSTEM_PROMPT, headline_user_payload

import report_generator as rg
from src.contracts import extract_json_block, repair_task3_output, verify_verbatim_quote

ChatFn = Callable[[List[Dict[str, str]], int, Optional[Dict[str, Any]]], str]
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


class OllamaChat:
    """Same request as the notebooks' Ollama backend: greedy, seeded, thinking off."""

    def __init__(self, url: str, model: str, num_ctx: int = 8192, timeout: float = 600.0):
        self.url = url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.timeout = timeout

    def __call__(self, messages, max_tokens, fmt=None) -> str:
        payload = {
            "model": self.model, "messages": messages, "stream": False, "think": False,
            "options": {"temperature": 0.0, "top_k": 1, "seed": 0, "num_predict": max_tokens, "num_ctx": self.num_ctx},
        }
        if fmt:
            payload["format"] = fmt
        r = httpx.post(f"{self.url}/api/chat", json=payload, timeout=self.timeout)
        r.raise_for_status()
        return ((r.json().get("message") or {}).get("content") or "").strip()


def chat_from_env() -> Optional[ChatFn]:
    url = os.environ.get("SANOX_OLLAMA_URL")
    if not url:
        return None
    return OllamaChat(url, os.environ.get("SANOX_GEMMA_MODEL", "gemma4:31b"), int(os.environ.get("SANOX_GEMMA_CTX", "8192")))


@dataclass
class SummaryResult:
    summary: Optional[Dict[str, Any]]
    issues: List[str] = field(default_factory=list)
    raw: str = ""


class GemmaService:
    def __init__(self, chat: Optional[ChatFn], ctx: Optional[rg.ClinicalContext] = None, kit=None):
        self.chat = chat
        self.ctx = ctx or rg.load_context(str(paths.CONFIG_PATH), str(paths.SCHEMA_PATH))
        self._kit = kit

    @property
    def available(self) -> bool:
        return self.chat is not None

    @property
    def kit(self):
        if self._kit is None:
            from elhal_shared.gemma_prompts import GemmaPromptKit
            from src.system1_router import ClinicalSystem1Router

            router = ClinicalSystem1Router(config_obj=self.ctx.config)
            self._kit = GemmaPromptKit(router, self.ctx.schema, use_structured_output=False)
        return self._kit

    # --- summary_fr -------------------------------------------------------------------------------------
    def summarize(self, record: Dict[str, Any]) -> SummaryResult:
        if not self.available:
            return SummaryResult(None, ["Gemma n'est pas connecté : synthèse française non générée."])
        conv = record.get("conversation") or {}
        closing = conv.get("closing") or {}
        messages = self.kit.task3_messages(record["category"], record.get("patient"), closing, conv.get("exchanges") or [])
        msgs, fmt = self.kit.prepare(messages)
        try:
            raw = self.chat(msgs, 1024, fmt)
        except Exception as exc:  # network or server error: reported, never raised into the request
            return SummaryResult(None, [f"Appel à Gemma impossible : {exc}"])
        obj, _, err = extract_json_block(raw)
        if obj is None:
            return SummaryResult(None, [f"Sortie de Gemma illisible ({err})."], raw)
        summary = repair_task3_output(obj, closing.get("type") or "completed")
        issues = self.check_summary(summary, record)
        return SummaryResult(None if issues else summary, issues, raw)

    def check_summary(self, summary: Dict[str, Any], record: Dict[str, Any]) -> List[str]:
        issues = rg.summary_fr_errors(summary, self.ctx, record.get("category"))
        closing_type = ((record.get("conversation") or {}).get("closing") or {}).get("type")
        if closing_type and summary.get("conversation_status") != closing_type:
            issues.append(f"conversation_status « {summary.get('conversation_status')} » différent de la clôture « {closing_type} ».")
        answers = [((ex.get("answer") or {}).get("text") or "") for ex in (record.get("conversation") or {}).get("exchanges") or []]
        for item in summary.get("collected_information", []):
            quote = item.get("original_answer") if isinstance(item, dict) else None
            if quote and not any(verify_verbatim_quote(quote, a)[0] for a in answers):
                issues.append(f"Réponse d'origine introuvable dans l'entretien pour « {item.get('field')} ».")
        return issues

    # --- one-line reason --------------------------------------------------------------------------------
    def headline(self, record: Dict[str, Any], summary: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        composed = rg.composed_headline({**record, "summary_fr": summary}, self.ctx)
        if not self.available or not summary:
            return composed
        payload = headline_user_payload(record, summary, self.ctx.category_label(record.get("category", "")))
        messages = [{"role": "system", "content": HEADLINE_SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        try:
            raw = self.chat(messages, 96, None)
        except Exception:
            return composed
        text, problem = check_headline(raw, payload)
        if problem:
            return {**composed, "rejected": problem}
        return {"text": text, "source": "gemma"}


def check_headline(raw: str, payload: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    obj, _, _ = extract_json_block(raw)
    text = (obj or {}).get("headline") if obj else raw
    if not isinstance(text, str) or not text.strip():
        return None, "vide"
    text = " ".join(text.split()).strip().rstrip(".")
    if len(text) > 180:
        return None, "trop long"
    if rg.ARABIC.search(text):
        return None, "pas en français"
    source_numbers = set(NUMBER.findall(json.dumps(payload, ensure_ascii=False)))
    unknown = [n for n in NUMBER.findall(text) if n not in source_numbers]
    if unknown:
        return None, f"nombre absent de la synthèse : {', '.join(unknown)}"
    return text, None
