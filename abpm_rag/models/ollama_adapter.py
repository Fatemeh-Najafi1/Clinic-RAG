"""Local models via Ollama.

Two things matter for validity and are checked on every call:
- num_ctx: Ollama's default context is small and it silently drops the start of a prompt that
  does not fit. num_ctx is set explicitly, and a call whose prompt may not have fitted is flagged.
- the exact local weights: the model digest is recorded, since a tag like "qwen3:8b" can be
  re-pulled to different weights.
"""

from __future__ import annotations

import time

from .base import Adapter, CallResult


class OllamaAdapter(Adapter):
    provider = "ollama"

    def _client(self):
        import ollama
        return ollama.Client(host=self.spec.params.get("host"), timeout=self.spec.params.get("timeout_s"))

    def describe(self) -> dict:
        try:
            client = self._client()
            info = client.show(self.spec.model)
            digest = next((m.digest for m in client.list().models if m.model == self.spec.model), None)
            details = info.details.model_dump() if getattr(info, "details", None) else {}
            return {"digest": digest, "details": details, "ollama_server_version": _server_version()}
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}

    def _generate(self, system, user, schema, portable_schema, context, start) -> CallResult:
        p = self.spec.params
        options = {"temperature": p.get("temperature", 0), "top_p": p.get("top_p", 1),
                   "seed": p.get("seed", 42), "num_ctx": p.get("num_ctx", 32768),
                   "num_predict": p.get("num_predict", 16384)}
        resp = self._client().chat(
            model=self.spec.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            format=portable_schema,
            think=p.get("think", True),
            options=options,
            keep_alive=p.get("keep_alive", "10m"),
        )
        msg = resp.message
        prompt_tokens, out_tokens = resp.prompt_eval_count, resp.eval_count
        warnings, err = [], None
        est = context.get("prompt_tokens_estimate")
        if prompt_tokens is not None and est and prompt_tokens < 0.85 * est:
            warnings.append(f"prompt may have been truncated: model saw {prompt_tokens} tokens, "
                            f"estimated {est} (num_ctx={options['num_ctx']})")
        if resp.done_reason == "length":
            err = "num_predict reached: output truncated"
        return CallResult(
            text=msg.content or None, served_model=f"{resp.model}", stop_reason=resp.done_reason,
            latency_s=round(time.perf_counter() - start, 3), structured_output="enforced",
            settings_applied={**options, "think": p.get("think", True)},
            usage={"input_tokens": prompt_tokens, "output_tokens": out_tokens},
            provider_reasoning=getattr(msg, "thinking", None) or None, warnings=warnings, error=err,
            raw_meta={"total_duration_s": (resp.total_duration or 0) / 1e9,
                      "prompt_eval_duration_s": (resp.prompt_eval_duration or 0) / 1e9,
                      "eval_duration_s": (resp.eval_duration or 0) / 1e9},
        )


def _server_version():
    try:
        import requests
        return requests.get("http://127.0.0.1:11434/api/version", timeout=5).json().get("version")
    except Exception:
        return None
