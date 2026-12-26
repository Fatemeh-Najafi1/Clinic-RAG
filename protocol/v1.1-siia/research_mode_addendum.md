## 10. Research mode — reasoning and evidence for every item

This run is in research mode. In addition to Items 1–17, fill the `item_rationales` object. It is used only to audit how each answer was reached. It does not change Items 1–17, which must follow Sections 4–7 exactly as before.

For every item key from `item01_adequacy` to `item17_summary_fa`, give:

- `reasoning`: one to three sentences in English. State the input values you used, the rule or threshold you applied, and the result. Example: "Awake mean SBP 141.5 ≥ 135 → awake hypertension = yes."
- `evidence`: a list of one or more objects `{"chunk_id": ..., "quote": ...}` supporting the rule you applied.
  - `quote` must be copied **verbatim** from the passage with that `chunk_id`: an exact, contiguous substring of at most 300 characters. Do not paraphrase, shorten with "...", or fix typos inside a quote.
  - If the rule comes from this protocol and no retrieved passage supports it, use `"chunk_id": "PROTOCOL"` and quote the exact protocol sentence or table row you applied.
  - Never invent a `chunk_id`. Cite only ids present in `retrieved_passages`, or `"PROTOCOL"`.

The worked examples in Section 9 show Items 1–17 only. In research mode you must still add `item_rationales`.
