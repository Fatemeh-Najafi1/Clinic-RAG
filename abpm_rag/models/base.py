"""Common interface every model adapter implements.

An adapter's only job is to send the identical system prompt + user message to one model and
record exactly what came back: the raw text (never repaired), the provider's own reasoning
trace if it exposes one, the model identifier the provider actually served, the settings that
were really applied, token usage and latency.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class ModelSpec:
    key: str                      # label used in results, e.g. "claude-opus-5-5@effort-high"
    provider: str                 # anthropic | google | ollama | mock
    model: str                    # provider model id
    params: dict = field(default_factory=dict)
    price_per_mtok: Optional[dict] = None   # {"input": .., "output": .., "as_of": "YYYY-MM-DD", "source": ..}
    rationale: Optional[str] = None         # why this model is in the panel

    @classmethod
    def from_config(cls, d: dict) -> "ModelSpec":
        return cls(key=d.get("key") or d["model"], provider=d["provider"], model=d["model"],
                   params=d.get("params", {}), price_per_mtok=d.get("price_per_mtok"),
                   rationale=d.get("rationale"))


@dataclass
class CallResult:
    text: Optional[str]
    served_model: Optional[str]
    stop_reason: Optional[str]
    latency_s: float
    structured_output: str                  # "enforced" (provider-constrained) | "prompt_only"
    settings_applied: dict
    usage: dict = field(default_factory=dict)  # input_tokens, output_tokens, reasoning_tokens
    provider_reasoning: Optional[str] = None   # thinking summary / thoughts, if exposed
    warnings: list = field(default_factory=list)
    error: Optional[str] = None
    raw_meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class Adapter:
    provider = "abstract"

    def __init__(self, spec: ModelSpec):
        self.spec = spec

    def generate(self, system: str, user: str, schema: dict, portable_schema: dict,
                 context: dict) -> CallResult:
        start = time.perf_counter()
        try:
            return self._generate(system, user, schema, portable_schema, context, start)
        except Exception as exc:  # recorded, never raised: a failed call is a result too
            return CallResult(text=None, served_model=None, stop_reason=None,
                              latency_s=round(time.perf_counter() - start, 3),
                              structured_output="unknown", settings_applied=dict(self.spec.params),
                              error=f"{type(exc).__name__}: {exc}")

    def _generate(self, system, user, schema, portable_schema, context, start) -> CallResult:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        """Static facts about the model, recorded once per run (e.g. local weights digest)."""
        return {}
