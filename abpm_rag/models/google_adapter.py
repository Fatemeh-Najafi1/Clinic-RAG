"""Gemini via the google-genai SDK (reads GEMINI_API_KEY or GOOGLE_API_KEY).

Structured output is enforced with response_mime_type=application/json plus
response_json_schema. Thought summaries (include_thoughts) are stored as provider_reasoning.
"""

from __future__ import annotations

import time

from .base import Adapter, CallResult


class GoogleAdapter(Adapter):
    provider = "google"

    def _generate(self, system, user, schema, portable_schema, context, start) -> CallResult:
        from google import genai
        from google.genai import types

        p = self.spec.params
        client = genai.Client()
        thinking = types.ThinkingConfig(include_thoughts=True,
                                        **({"thinking_budget": p["thinking_budget"]} if "thinking_budget" in p else {}))
        cfg = types.GenerateContentConfig(
            system_instruction=system,
            temperature=p.get("temperature", 0),
            top_p=p.get("top_p", 1),
            seed=p.get("seed"),
            max_output_tokens=p.get("max_output_tokens", 32000),
            response_mime_type="application/json",
            response_json_schema=portable_schema,
            thinking_config=thinking,
        )
        resp = client.models.generate_content(model=self.spec.model, contents=user, config=cfg)

        cand = resp.candidates[0] if resp.candidates else None
        parts = (cand.content.parts if cand and cand.content and cand.content.parts else [])
        text = "".join(pt.text for pt in parts if pt.text and not pt.thought) or None
        thoughts = "\n\n".join(pt.text for pt in parts if pt.text and pt.thought) or None
        finish = str(cand.finish_reason) if cand else None
        um = resp.usage_metadata
        err = None
        if cand is None:
            err = f"no candidate returned: {resp.prompt_feedback}"
        elif finish and "MAX_TOKENS" in finish:
            err = "max_output_tokens reached: output truncated"
        return CallResult(
            text=text, served_model=resp.model_version, stop_reason=finish,
            latency_s=round(time.perf_counter() - start, 3), structured_output="enforced",
            settings_applied={"temperature": cfg.temperature, "top_p": cfg.top_p, "seed": cfg.seed,
                              "max_output_tokens": cfg.max_output_tokens,
                              "thinking_budget": p.get("thinking_budget", "provider default"),
                              "include_thoughts": True},
            usage={"input_tokens": getattr(um, "prompt_token_count", None),
                   "output_tokens": getattr(um, "candidates_token_count", None),
                   "reasoning_tokens": getattr(um, "thoughts_token_count", None)},
            provider_reasoning=thoughts, error=err, raw_meta={"response_id": getattr(resp, "response_id", None)},
        )
