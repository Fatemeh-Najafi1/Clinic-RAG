"""Claude via the Anthropic Messages API.

Notes recorded in settings_applied so they are visible in every result:
- Current Claude models reject `temperature`/`top_p`; sampling is the provider default.
- Structured output is enforced with output_config.format (json_schema).
- Thinking is adaptive; display="summarized" returns a readable summary of the reasoning,
  stored as provider_reasoning. The raw chain of thought is never returned by the API.
- No server-side model fallback: a refusal is recorded as an error rather than silently
  answered by a different model, which would contaminate the comparison.
"""

from __future__ import annotations

import time

from .base import Adapter, CallResult


class AnthropicAdapter(Adapter):
    provider = "anthropic"

    def _generate(self, system, user, schema, portable_schema, context, start) -> CallResult:
        import anthropic

        p = self.spec.params
        client = anthropic.Anthropic(max_retries=p.get("max_retries", 2))
        output_config = {"format": {"type": "json_schema", "schema": portable_schema}}
        if p.get("effort"):
            output_config["effort"] = p["effort"]
        kwargs = dict(
            model=self.spec.model,
            max_tokens=p.get("max_tokens", 32000),
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config=output_config,
            thinking={"type": "adaptive", "display": p.get("thinking_display", "summarized")},
        )
        with client.messages.stream(**kwargs) as stream:
            msg = stream.get_final_message()

        text = "".join(b.text for b in msg.content if b.type == "text") or None
        thinking = "\n\n".join(b.thinking for b in msg.content if b.type == "thinking" and b.thinking) or None
        err = None
        if msg.stop_reason == "refusal":
            err = f"refusal: {getattr(msg, 'stop_details', None)}"
        elif msg.stop_reason == "max_tokens":
            err = "max_tokens reached: output truncated"
        u = msg.usage
        return CallResult(
            text=text, served_model=msg.model, stop_reason=msg.stop_reason,
            latency_s=round(time.perf_counter() - start, 3), structured_output="enforced",
            settings_applied={"max_tokens": kwargs["max_tokens"], "effort": p.get("effort", "provider default"),
                              "thinking": kwargs["thinking"], "temperature": "not supported by model (provider default)",
                              "fallbacks": "disabled"},
            usage={"input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
                   "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", None)},
            provider_reasoning=thinking, error=err, raw_meta={"id": msg.id},
        )
