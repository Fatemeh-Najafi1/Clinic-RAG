# Clinic-RAG — ABPM interpretation with retrieval-augmented LLMs

Research pipeline for a blinded diagnostic-accuracy study at the Hypertension Specialty Clinic of Imam
Khomeini Hospital (TUMS). A language model, given guideline passages retrieved from a library,
interprets one 24-hour ambulatory blood pressure monitoring (ABPM) report by following a fixed
protocol and returns a structured answer (Items 1–17). Answers are scored against the protocol's
reference calculator now, and against two nephrologists later.

Nothing here is used for patient care.

## What a run does

```
configs/library.yaml ──► library build ──► retrieval (7 fixed queries) ──► prompt ──► model ──► stored answer ──► evaluation
   (guideline registry)    (traceable chunks)   (hybrid + rerank + priority)  (protocol/)   (any provider)   (never repaired)   (scores + audit sheet)
```

1. **Library** (`abpm_rag/library.py`): guideline pages are extracted from the source PDF, cleaned
   and cut into 512-token chunks with a 64-token overlap (protocol). Every chunk id
   (`SIIA2024-c0007`) maps to its guideline, priority, compiled-PDF pages, original journal pages,
   nearest section heading, and character offsets into the saved document text.
2. **Retrieval** (`abpm_rag/retrieval.py`): BM25 + dense embeddings fused with reciprocal rank
   fusion (k = 60), re-ranked with a cross-encoder; among the 10 most relevant candidates per
   query, higher-priority guidelines go first; top 3 per query, de-duplicated. Identical for every
   report, so it is computed once per configuration and cached.
3. **Prompt** (`abpm_rag/protocol.py`): built only from files in `protocol/<version>/`.
4. **Model** (`abpm_rag/models/`): Anthropic, Google, Ollama, or mock. Structured output is
   enforced where the provider supports it; the raw text is stored exactly as returned.
5. **Evaluation** (`abpm_rag/evaluate.py`): see below. Re-runnable on stored answers.

## Guideline library and priority

| Priority | Id | Document | Status |
|---|---|---|---|
| 1 | `SIIA2024` | Omboni et al., SIIA standards for ABPM (2024) | active |
| 2 | `ESH2021-MEAS` | Stergiou et al., ESH practice guidelines for BP measurement (2021) | active |
| 2 | `ESH-PP-NOCT-2025` | Parati et al., ESH position paper on nocturnal BP (2025) | active |
| 2 | `ESH-PP-BPV-2023` | Parati et al., ESH position paper on BP variability (2023) | active |
| 3 | `ESC2024` | McEvoy et al., ESC 2024 guideline — ABPM excerpts (background only) | active |
| 2 | `ESH2023` | Mancia et al., ESH 2023 guideline | **pending_official**: only a draft is available; not ingested |

Priority order set by the supervisor (2026-12-26). To add the official ESH 2023: put the PDF under
`data/sources/`, register it in `configs/library.yaml` (path, sha256, pages), set `status: active`.

## Protocol versions

- `protocol/v1.0/` — the prompt package exactly as received (`ABPM_RAG_prompt_package_v1.zip`).
- `protocol/v1.1-siia/` — v1.0 with the SIIA-first source hierarchy and research mode. See
  [`protocol/v1.1-siia/CHANGES.md`](protocol/v1.1-siia/CHANGES.md), which also lists where SIIA
  2024 differs from the protocol's binding rules (for the supervisor to decide).

**Research mode** (on by default): the model also returns `item_rationales` — for every item, its
reasoning and verbatim quotes from the passages (or the protocol) it relied on. Items 1–17 are still
validated against the unmodified protocol schema. Set `research_mode: false` for the exact protocol output.

## Reproducibility: what every run records

`runs/<experiment>/<run_id>/manifest.json` holds the full experiment config and its hash; hashes of
every protocol file, the assembled system prompt and schema; the library build id with source-PDF
and chunk-file hashes; the retrieval id, configuration, embedding/reranker model revisions and the
exact passages; dataset and per-report hashes; the reference answers' hash; per model the requested
id, the **served** id, the settings actually applied and (for Ollama) the local weights digest; git
commit and dirty flag, a hash of every source file, Python and package versions.

`calls.jsonl` holds one line per call: raw answer, provider reasoning trace (when exposed), usage,
latency, warnings, errors, and its evaluation. `inputs/` holds the exact prompts sent.

## How answers are measured

| Check | Question it answers |
|---|---|
| valid JSON | Is the raw output parseable? (strict: no repair) |
| protocol / research schema | Does it match the required format exactly? Failures count as model errors. |
| field accuracy | 36 quantitative and categorical fields vs the reference calculator (numbers to ±0.05) |
| decision accuracy | The diagnostic fields: adequacy, 24 h/awake/asleep hypertension, dipping, white-coat, masked, high-risk flags, certainty |
| invented citations | Cited chunk ids that do not exist |
| citations not retrieved | Real chunk ids the model was not given |
| guideline usage | Which guideline (and priority) each valid citation points to |
| quotes verbatim | Research mode: is each evidence quote really in the cited passage? |
| summary rules | Persian summary: 3 sentences, certainty word matches Item 16, no citations, reports the computed values |
| test-retest | Agreement of every field across repeats of the same report |

`review.md` in each run is the audit sheet for a human: every field vs expected, the model's
reasoning per item, and each quote marked verified or not.

## Usage

```bash
.venv\Scripts\activate                      # Windows; dependencies pinned in requirements.lock.txt
python -m pytest -q                         # fast tests, no models
python -m abpm_rag build-library            # library summary
python -m abpm_rag prepare configs/experiments/mvp_pipeline_selftest.yaml   # retrieval + prompts, no calls
python -m abpm_rag run configs/experiments/mvp_pipeline_selftest.yaml       # mock models: proves the pipeline
python -m abpm_rag run configs/experiments/mvp_local_ollama.yaml --models qwen3-1.7b --max-reports 1 --repeats 1
python -m abpm_rag list-models google       # choose Gemini ids from what the API offers
python -m abpm_rag run configs/experiments/mvp_cloud.yaml
python -m abpm_rag evaluate runs/<experiment>/<run_id>     # re-score with the current evaluator
python -m abpm_rag compare runs/a/<id> runs/b/<id>
```

API keys: `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`).

## Extending

- **Another model**: add an entry to an experiment's `models:` list (provider, model, params, price,
  rationale). A new provider is one adapter in `abpm_rag/models/`.
- **More reports**: a new dataset folder with `dataset.json` (file hashes) and `reports/*.json` in
  the protocol input format. Real reports must be de-identified first.
- **More questions**: a new query set file in `configs/queries/`; never edit one that has been used.
- **Other retrieval settings**: `retrieval.overrides` in the experiment (embedding model, reranker,
  pool, per-query count, priority policy). Each setting produces its own cached retrieval id.

## Known limitations (MVP)

- Data are synthetic (`datasets/synthetic_v1`, 7 cases, each verified to test its stated path).
  Scores are pipeline evidence, not study results.
- Accuracy is against the reference calculator, not clinicians.
- BPV and surge cut-offs (15, 55) are provisional placeholders until the pilot.
- Few-shot examples: only the protocol's synthetic format example exists; the 5 real examples are pending.
- Section headings in chunk metadata are heuristic hints.
- Reranker: the small `ms-marco-MiniLM-L-6-v2` because the disk is nearly full; `bge-reranker-v2-m3` is the planned comparison.
- Local models run on CPU here; a single research-mode answer from an 8B model can take a long time.
