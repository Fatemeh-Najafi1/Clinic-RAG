"""Deterministic fake models for testing the pipeline and the evaluator, never for results.

- model "reference": answers with the reference calculator's output and quotes real passages.
  Every check should pass; if one fails, the pipeline or evaluator is wrong.
- model "faulty": the same answer with known, planted errors (wrong number, wrong class,
  invented chunk id, fabricated quote). Every planted error must be caught by the evaluator.
- model "broken_json": returns text that is not JSON.
"""

from __future__ import annotations

import copy
import json
import time

from .base import Adapter, CallResult

PLANTED_ERRORS = ["item03_mean_24h.sbp +3.0", "item10_dipping.result flipped",
                  "invented chunk id in item07 citations", "fabricated quote in item08 rationale"]


class MockAdapter(Adapter):
    provider = "mock"

    def _generate(self, system, user, schema, portable_schema, context, start) -> CallResult:
        mode = self.spec.model
        if mode == "broken_json":
            text = "Here is the interpretation: {not valid json"
        else:
            out = copy.deepcopy(context["reference"])
            out["protocol_version"] = context["protocol_version"]
            out["item17_summary_fa"] = [
                "بر اساس آستانه‌های ESH 2023، این جمله‌ی آزمایشی وضعیت پرفشاری را خلاصه می‌کند.",
                "این جمله‌ی آزمایشی الگوی افت شبانه و وضعیت روپوش‌سفید یا نهفته را بیان می‌کند.",
                f"این جمله‌ی آزمایشی سطح قطعیت را بیان می‌کند: {_fa_certainty(out['item16_certainty']['level'])}.",
            ]
            if context.get("research_mode"):
                passages = context["passages"]
                quote_src = passages[0] if passages else None
                ev = ([{"chunk_id": quote_src["chunk_id"], "quote": quote_src["text"][:120]}]
                      if quote_src else [{"chunk_id": "PROTOCOL", "quote": "This prompt (Sections 4–7) is binding."}])
                out["item_rationales"] = {k: {"reasoning": f"Mock rationale for {k}.", "evidence": ev}
                                          for k in context["item_keys"]}
            if mode == "faulty":
                if out["item03_mean_24h"]["sbp"] is not None:
                    out["item03_mean_24h"]["sbp"] = round(out["item03_mean_24h"]["sbp"] + 3.0, 1)
                flip = {"dipper": "non_dipper", "non_dipper": "dipper", "reverse_dipper": "dipper",
                        "extreme_dipper": "dipper", "not_determinable": "dipper"}
                out["item10_dipping"]["result"] = flip[out["item10_dipping"]["result"]]
                out["item07_htn_24h"]["citations"] = ["ESH2023-c9999"]
                if "item_rationales" in out:
                    out["item_rationales"]["item08_htn_awake"]["evidence"] = [
                        {"chunk_id": out["item_rationales"]["item08_htn_awake"]["evidence"][0]["chunk_id"],
                         "quote": "This sentence does not appear in any guideline."}]
            text = json.dumps(out, ensure_ascii=False)
        return CallResult(text=text, served_model=f"mock-{mode}", stop_reason="end_turn",
                          latency_s=round(time.perf_counter() - start, 3), structured_output="none (mock)",
                          settings_applied={"mode": mode},
                          raw_meta={"planted_errors": PLANTED_ERRORS if mode == "faulty" else []})


def _fa_certainty(level: str) -> str:
    return {"definite": "قطعی", "probable": "محتمل", "needs_further_review": "نیازمند بررسی بیشتر"}[level]
