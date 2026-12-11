"""
EL HAL - QLoRA supervised fine-tuning of Gemma on data/train.json (Notebook 2).

* SFT examples are built from the SAME GemmaPromptKit used at inference (format spec + few-shot + SIAZ directive),
  so the fine-tuned model sees exactly the prompts it will be evaluated with.
* Task 1 examples exist only for CONTINUE positions (Gemma never decides to stop in the new architecture):
  target = the gold next question; the directive (kind + legal pool) comes from the rule state, never from gold.
* Task 2 targets = gold extraction of each answer; Task 3 targets = gold summary_fr.
* Optional filter: drop targets that do not validate against patient_record_schema.json parts (counted, reported).
* Loss only on the assistant answer (prompt tokens are masked with -100).
* data/validation.json is used for eval loss / early stopping only; data/test.json is never touched here.
"""
import hashlib
import json
import math
import os
import random
from typing import Any, Dict, List, Optional

from src.contracts import build_task1_question_target, build_task2_target, compact_json

from .evaluation import SchemaParts
from .gemma_prompts import T1, T2, T3
from .pipeline import continue_directive, language_style_of


def build_sft_examples(records: List[Dict[str, Any]], kit, router, parts: SchemaParts,
                       caps: Dict[str, Optional[int]], seed: int = 42, require_valid_targets: bool = True):
    """Returns (examples, report). caps = {T1: n|None, T2: n|None, T3: n|None} (None = all)."""
    ex = {T1: [], T2: [], T3: []}
    dropped = {T1: 0, T2: 0, T3: 0}
    for rec in records:
        cat, prof, lang = rec["category"], rec.get("patient") or {}, language_style_of(rec)
        exs = rec["conversation"]["exchanges"]
        rid = rec["meta"]["record_id"]
        for t, e in enumerate(exs):
            # Task 1 (continue position t: history exs[:t] -> gold question t)
            d_state = router.compute_dialogue_state(cat, exs[:t], patient_profile=prof)
            directive = continue_directive(router, cat, d_state)
            tgt1 = build_task1_question_target(e["question"])
            if require_valid_targets and not parts.question_ok(tgt1["question"], cat):
                dropped[T1] += 1
            else:
                ex[T1].append({"task": T1, "record_id": rid, "messages": kit.task1_messages(cat, lang, prof, d_state, exs[:t], directive=directive),
                               "target": compact_json(tgt1)})
            # Task 2
            tgt2 = build_task2_target(e["answer"])
            if require_valid_targets and not parts.task2_ok(tgt2, cat):
                dropped[T2] += 1
            else:
                ex[T2].append({"task": T2, "record_id": rid, "messages": kit.task2_messages(cat, e["question"], e["answer"]["text"], prof),
                               "target": compact_json(tgt2)})
        # Task 3
        summ = rec.get("summary_fr")
        if require_valid_targets and not parts.summary_ok(summ):
            dropped[T3] += 1
        else:
            ex[T3].append({"task": T3, "record_id": rid,
                           "messages": kit.task3_messages(cat, prof, rec["conversation"]["closing"], exs), "target": compact_json(summ)})
    rng = random.Random(seed)
    out, report = [], {}
    for task in (T1, T2, T3):
        lst = ex[task][:]
        rng.shuffle(lst)
        cap = caps.get(task)
        kept = lst if cap is None else lst[:cap]
        out.extend(kept)
        report[task] = {"available": len(lst), "kept": len(kept), "dropped_invalid_target": dropped[task]}
    rng.shuffle(out)
    return out, report


def render_pair(tok, prompt_msgs: List[Dict[str, str]], target: str):
    """Returns (prompt_text, full_text) rendered with the model's own chat template (thinking disabled)."""
    def _apply(msgs, gen):
        try:
            return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=gen, enable_thinking=False)
        except TypeError:
            return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=gen)
    prompt = _apply(prompt_msgs, True)
    full = _apply(prompt_msgs + [{"role": "assistant", "content": target}], False)
    if not full.startswith(prompt):
        # Some templates render the last assistant turn differently than the generation prompt:
        # fall back to prompt + target + EOS so masking stays exact.
        full = prompt + target + (tok.eos_token or "")
    return prompt, full


def tokenize_examples(examples, kit, tok, max_len: int):
    feats, too_long = [], 0
    for e in examples:
        msgs, _fmt = kit.prepare(e["messages"])
        prompt, full = render_pair(tok, msgs, e["target"])
        p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
        f_ids = tok(full, add_special_tokens=False)["input_ids"]
        if len(f_ids) > max_len:
            too_long += 1
            continue
        labels = [-100] * len(p_ids) + f_ids[len(p_ids):]
        feats.append({"input_ids": f_ids, "attention_mask": [1] * len(f_ids), "labels": labels, "task": e["task"]})
    return feats, too_long


class PadCollator:
    def __init__(self, pad_id: int):
        self.pad_id = pad_id

    def __call__(self, batch):
        import torch
        L = max(len(b["input_ids"]) for b in batch)
        ids = [b["input_ids"] + [self.pad_id] * (L - len(b["input_ids"])) for b in batch]
        att = [b["attention_mask"] + [0] * (L - len(b["attention_mask"])) for b in batch]
        lab = [b["labels"] + [-100] * (L - len(b["labels"])) for b in batch]
        return {"input_ids": torch.tensor(ids), "attention_mask": torch.tensor(att), "labels": torch.tensor(lab)}


def load_gemma_4bit(model_id: str, compute_dtype, hf_token: Optional[str] = None, max_memory: Optional[Dict] = None):
    """Loads Gemma in 4-bit NF4 (bitsandbytes). Tries the text CausalLM class first, then multimodal classes
    (Gemma 4 checkpoints are multimodal; text-only use is supported by all of them)."""
    import transformers
    from transformers import AutoTokenizer, BitsAndBytesConfig
    bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                             bnb_4bit_compute_dtype=compute_dtype)
    kw = dict(quantization_config=bnb, device_map="auto", token=hf_token, torch_dtype=compute_dtype)
    if max_memory:
        kw["max_memory"] = max_memory
    errors = []
    model = None
    for cls_name in ("AutoModelForCausalLM", "AutoModelForImageTextToText", "AutoModelForMultimodalLM"):
        cls = getattr(transformers, cls_name, None)
        if cls is None:
            continue
        try:
            model = cls.from_pretrained(model_id, **kw)
            print(f"[Gemma] loaded {model_id} with {cls_name}")
            break
        except Exception as e:  # noqa: BLE001 - every failure is kept and shown if all classes fail
            errors.append(f"{cls_name}: {type(e).__name__}: {str(e)[:300]}")
    if model is None:
        raise RuntimeError("Could not load the model:\n" + "\n".join(errors))
    try:
        tok = AutoTokenizer.from_pretrained(model_id, token=hf_token)
    except Exception:
        from transformers import AutoProcessor
        tok = AutoProcessor.from_pretrained(model_id, token=hf_token).tokenizer
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    return model, tok


LORA_TARGET_REGEX = (r"^(?!.*(?:vision_tower|audio_tower|vision_model|multi_modal_projector|embed_vision|embed_audio))"
                     r".*\.(?:q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)$")


def attach_lora(model, r: int = 16, alpha: int = 32, dropout: float = 0.05):
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    # Regex target (full-match, supported by every peft version): all attention + MLP projections of the
    # language model, never the vision / audio towers of the multimodal Gemma 4 checkpoint.
    cfg = LoraConfig(r=r, lora_alpha=alpha, lora_dropout=dropout, bias="none", task_type="CAUSAL_LM",
                     target_modules=LORA_TARGET_REGEX)
    model = get_peft_model(model, cfg)
    model.print_trainable_parameters()
    return model


def adapter_fingerprint(adapter_dir: str) -> str:
    h = hashlib.sha256()
    for fn in sorted(os.listdir(adapter_dir)):
        if fn.endswith((".safetensors", ".json")):
            with open(os.path.join(adapter_dir, fn), "rb") as f:
                h.update(f.read())
    return h.hexdigest()[:16]


def steps_estimate(n_train: int, batch: int, grad_accum: int, epochs: float) -> int:
    return math.ceil(n_train / (batch * grad_accum) * epochs)
