"""
EL HAL - Gemma inference backends with one interface:  backend.generate(messages_list, max_new_tokens, desc)
returns (list_of_raw_texts, list_of_latencies_ms). Prompts are prepared by GemmaPromptKit.prepare().

* OllamaGemmaBackend : the original setup of gemma4_31b_eval_kaggle_v2_fixed.ipynb (Notebook 1).
* HFGemmaBackend     : transformers + bitsandbytes 4-bit + optional PEFT LoRA adapter (Notebook 2).

Both keep a crash-safe JSONL cache of raw generations so interrupted Kaggle runs can resume.
"""
import hashlib
import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

try:
    from tqdm.auto import tqdm
except Exception:  # pragma: no cover
    def tqdm(x, **_k):
        return x


def vram_used_gb() -> float:
    """Sum of memory.used over all visible GPUs (nvidia-smi); 0.0 when no GPU is visible."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return sum(float(x) for x in out.split()) / 1024.0
    except Exception:
        return 0.0


class VramMonitor:
    """Samples total GPU memory every 2 s; .peak = max seen (all GPUs)."""

    def __enter__(self):
        self.peak, self._stop = vram_used_gb(), False
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()
        return self

    def _run(self):
        while not self._stop:
            self.peak = max(self.peak, vram_used_gb())
            time.sleep(2)

    def __exit__(self, *a):
        self._stop = True
        self._t.join()
        self.peak = max(self.peak, vram_used_gb())


class _JsonlCache:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.data: Dict[str, Dict[str, Any]] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    o = json.loads(line)
                    self.data[o["k"]] = o
                except Exception:
                    pass

    def get(self, k):
        return self.data.get(k)

    def put(self, rec):
        with self.lock:
            self.data[rec["k"]] = rec
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class OllamaGemmaBackend:
    """Same request protocol as the original notebook: greedy, think=False, seed 0, top_k 1, temperature 0."""

    def __init__(self, kit, model_tag: str, url: str, num_ctx: int, num_parallel: int, cache_path: Path, label: str):
        self.kit = kit
        self.model_tag = model_tag
        self.url = url
        self.num_ctx = num_ctx
        self.num_parallel = num_parallel
        self.label = label
        self.cache = _JsonlCache(cache_path)
        self.stats = {"calls": 0, "errors": 0, "truncated": 0, "empty": 0, "near_ctx": 0, "format_fallback": 0, "cache_hits": 0}
        self.format_disabled = False
        print(f"[Cache] {len(self.cache.data)} cached generations loaded from {cache_path}")

    def _key(self, messages, max_new_tokens, fmt=None):
        blob = json.dumps([self.model_tag, self.num_ctx, max_new_tokens, fmt, messages], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def chat(self, messages, max_new_tokens, fmt=None) -> Tuple[str, float, Dict[str, Any]]:
        payload = {
            "model": self.model_tag, "messages": messages, "stream": False,
            "think": False, "keep_alive": -1,
            "options": {"temperature": 0.0, "top_k": 1, "seed": 0, "num_predict": max_new_tokens, "num_ctx": self.num_ctx},
        }
        if fmt and not self.format_disabled:
            payload["format"] = fmt
        last_err = None
        for attempt in range(3):
            t0 = time.perf_counter()
            try:
                r = requests.post(f"{self.url}/api/chat", json=payload, timeout=1800)
                if r.status_code >= 400 and "format" in payload:
                    last_err = f"HTTP {r.status_code} with format: {r.text[:200]}"
                    payload.pop("format")
                    if not self.format_disabled:
                        self.format_disabled = True
                        print("[WARN] Ollama rejected the `format` schema -> constrained decoding DISABLED for the rest of the run:", last_err)
                    self.stats["format_fallback"] += 1
                    continue
                r.raise_for_status()
                d = r.json()
                wall_ms = (time.perf_counter() - t0) * 1000.0
                ms = (d.get("total_duration") or 0) / 1e6 or wall_ms
                text = ((d.get("message") or {}).get("content") or "").strip()
                return text, ms, {"error": None, "eval_count": d.get("eval_count"), "prompt_eval_count": d.get("prompt_eval_count"),
                                  "eval_duration": d.get("eval_duration"), "done_reason": d.get("done_reason")}
            except Exception as e:  # noqa: BLE001 - retried, then reported in stats
                last_err = str(e)
                time.sleep(3 * (attempt + 1))
        return "", 0.0, {"error": last_err}

    def generate(self, messages_list: List[List[Dict[str, str]]], max_new_tokens: int = 256, desc: str = "generate"):
        n = len(messages_list)
        texts, lats = [""] * n, [0.0] * n
        todo = []
        for i, m0 in enumerate(messages_list):
            m, fmt = self.kit.prepare(m0)
            k = self._key(m, max_new_tokens, fmt)
            hit = self.cache.get(k)
            if hit is not None:
                texts[i], lats[i] = hit["text"], hit["ms"]
                self.stats["cache_hits"] += 1
            else:
                todo.append((i, k, m, fmt))

        def work(args):
            i, k, m, fmt = args
            text, ms, meta = self.chat(m, max_new_tokens, fmt)
            self.stats["calls"] += 1
            if meta.get("error"):
                self.stats["errors"] += 1
            else:
                if meta.get("done_reason") == "length":
                    self.stats["truncated"] += 1
                if not text:
                    self.stats["empty"] += 1
                if (meta.get("prompt_eval_count") or 0) + (meta.get("eval_count") or 0) >= self.num_ctx - 16:
                    self.stats["near_ctx"] += 1
                self.cache.put({"k": k, "text": text, "ms": ms, "eval_count": meta.get("eval_count"), "done_reason": meta.get("done_reason")})
            return i, text, ms

        if todo:
            with ThreadPoolExecutor(max_workers=self.num_parallel) as ex:
                for i, text, ms in tqdm(ex.map(work, todo), total=len(todo), desc=desc, leave=False):
                    texts[i], lats[i] = text, ms
        return texts, lats


class HFGemmaBackend:
    """transformers backend (4-bit base + optional LoRA adapter). Greedy decoding, thinking disabled in the chat template."""

    def __init__(self, kit, model, tokenizer, cache_path: Path, label: str, model_key: str,
                 batch_size: int = 4, use_adapter: bool = True):
        self.kit = kit
        self.model = model
        self.tok = tokenizer
        self.label = label
        self.model_key = model_key           # e.g. "google/gemma-4-31B-it|adapter=<sha>" -> part of the cache key
        self.batch_size = batch_size
        self.use_adapter = use_adapter
        self.cache = _JsonlCache(cache_path)
        self.stats = {"calls": 0, "errors": 0, "truncated": 0, "empty": 0, "cache_hits": 0, "oom_retries": 0}
        if getattr(self.tok, "pad_token", None) is None:
            self.tok.pad_token = self.tok.eos_token
        self.tok.padding_side = "left"
        print(f"[Cache] {len(self.cache.data)} cached generations loaded from {cache_path}")

    def _key(self, messages, max_new_tokens):
        blob = json.dumps([self.model_key, self.use_adapter, max_new_tokens, messages], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def render(self, messages) -> str:
        try:
            return self.tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except TypeError:
            return self.tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)

    def _gen_batch(self, prompts: List[str], max_new_tokens: int) -> Tuple[List[str], List[float], List[bool]]:
        import contextlib

        import torch
        enc = self.tok(prompts, return_tensors="pt", padding=True, add_special_tokens=False)
        dev = next(self.model.parameters()).device
        enc = {k: v.to(dev) for k, v in enc.items() if k in ("input_ids", "attention_mask")}
        ctx = contextlib.nullcontext()
        if not self.use_adapter and hasattr(self.model, "disable_adapter"):
            ctx = self.model.disable_adapter()
        t0 = time.perf_counter()
        with ctx, torch.inference_mode():
            out = self.model.generate(**enc, max_new_tokens=max_new_tokens, do_sample=False,
                                      pad_token_id=self.tok.pad_token_id)
        ms = (time.perf_counter() - t0) * 1000.0
        gen = out[:, enc["input_ids"].shape[1]:]
        texts, trunc = [], []
        e = getattr(getattr(self.model, "generation_config", None), "eos_token_id", None)
        eos_ids = set(e if isinstance(e, (list, tuple)) else ([e] if e is not None else []))
        if self.tok.eos_token_id is not None:
            eos_ids.add(self.tok.eos_token_id)
        for row in gen:
            ids = row.tolist()
            trunc.append(not any(t in eos_ids or t == self.tok.pad_token_id for t in ids))
            texts.append(self.tok.decode(row, skip_special_tokens=True).strip())
        # per-request latency = batch wall time / batch size (documented approximation)
        return texts, [ms / max(len(prompts), 1)] * len(prompts), trunc

    def generate(self, messages_list: List[List[Dict[str, str]]], max_new_tokens: int = 256, desc: str = "generate"):
        import torch
        n = len(messages_list)
        texts, lats = [""] * n, [0.0] * n
        todo = []
        for i, m0 in enumerate(messages_list):
            m, _fmt = self.kit.prepare(m0)        # constrained decoding is an Ollama feature -> not used here
            k = self._key(m, max_new_tokens)
            hit = self.cache.get(k)
            if hit is not None:
                texts[i], lats[i] = hit["text"], hit["ms"]
                self.stats["cache_hits"] += 1
            else:
                todo.append((i, k, self.render(m)))
        todo.sort(key=lambda x: len(x[2]))      # length bucketing -> less padding
        bs = self.batch_size
        pos = 0
        pbar = tqdm(total=len(todo), desc=desc, leave=False)
        while pos < len(todo):
            chunk = todo[pos:pos + bs]
            try:
                outs, ms, trunc = self._gen_batch([c[2] for c in chunk], max_new_tokens)
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                if bs > 1:
                    bs = max(1, bs // 2)
                    self.stats["oom_retries"] += 1
                    print(f"[HF] CUDA OOM -> generation batch size reduced to {bs}")
                    continue
                outs, ms, trunc = [""] * len(chunk), [0.0] * len(chunk), [False] * len(chunk)
                self.stats["errors"] += len(chunk)
            for (i, k, _p), t, l, tr in zip(chunk, outs, ms, trunc):
                texts[i], lats[i] = t, l
                self.stats["calls"] += 1
                self.stats["truncated"] += int(tr)
                self.stats["empty"] += int(not t)
                self.cache.put({"k": k, "text": t, "ms": l})
            pos += len(chunk)
            pbar.update(len(chunk))
        pbar.close()
        return texts, lats
