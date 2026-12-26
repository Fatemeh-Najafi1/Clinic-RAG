# Per-report user message and fixed retrieval queries — Protocol v1.0

## A. Fixed retrieval queries (run the same queries for every report)

Retrieval must be the same for every report. Otherwise differences between reports could come from retrieval rather than from interpretation. Run these 7 queries (hybrid BM25 + dense retrieval, then re-ranking), keep the top 3 passages per query, remove duplicates, and pass the result as `retrieved_passages`.

| # | Query | Supports |
|---|---|---|
| Q1 | ABPM quality criteria minimum valid readings daytime night-time percentage | Step 0 |
| Q2 | definition of sleep and awake periods ABPM diary actigraphy | Step 1 |
| Q3 | ambulatory blood pressure thresholds hypertension 24-hour daytime night-time ESH 2023 | Steps 2–3 |
| Q4 | nocturnal dipping classification dipper non-dipper extreme reverse dipper night-to-day ratio | Step 3 |
| Q5 | white-coat hypertension masked hypertension definition out-of-office ABPM treated uncontrolled | Step 4 |
| Q6 | blood pressure variability weighted standard deviation 24-hour ambulatory | Step 5 |
| Q7 | morning blood pressure surge sleep-trough definition | Step 6 |

Tag each chunk with metadata `source` (for example ESH2023, ESH2021-measurement, ESH-PP-nocturnal-2025, ESH-PP-BPV-2023, ESC2024, AHA-ACC2025) and `priority` (1 = ESH sources, 2 = ESC/AHA). When re-ranking, put priority-1 chunks first.

## B. User message (one per report; the system prompt stays the same)

```
Interpret the following ABPM report strictly according to the protocol.
Return only the JSON object defined in the output schema.

<report>
{{INPUT JSON for this report, in the format of 03_input_example_SYNTHETIC.json}}
</report>

<retrieved_passages>
[
  {"chunk_id": "ESH2023-0412", "source": "ESH2023", "text": "..."},
  ...
]
</retrieved_passages>
```

## C. Run settings (keep fixed for the whole study and report them)
- One fixed model version, written down with its exact name and date.
- temperature = 0 (at most 0.2); top_p = 1.
- If the platform supports it, turn on structured output / JSON mode with `02_output_schema.json`.
- Run every report **3 times independently** (new session each time) for test-retest reliability.
- Log for each run: report_code, run number, start and end time (interpretation time), and the raw output.
- Run each output through the schema validator. An output that fails validation counts as a model error. Do not fix it by hand; record it.
