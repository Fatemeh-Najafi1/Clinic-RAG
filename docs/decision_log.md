# Decision log

Every design choice that can affect results, why it was made, and its status.
**Decided** = fixed by the protocol or the supervisor. **Provisional** = a working default that
must be justified by a measured comparison (an experiment) before the main study.
Append new entries; do not rewrite old ones — supersede them.

| # | Date | Choice | Reason | Status |
|---|---|---|---|---|
| D1 | 2026-12-26 | Guideline priority: SIIA 2024 → ESH sources → ESC 2024 | Supervisor's instruction (verbal, relayed by investigator) | Decided |
| D2 | 2026-12-26 | ACC/AHA 2025, ISH 2026, JSH 2025, KSH 2026, single studies and book chapters excluded from the library | Investigator's instruction: Italian and European sources only for now | Decided |
| D3 | 2026-12-26 | ESH 2023 not ingested | Only a pre-publication draft is in the compilation; the published version is subscription-only. Citing a draft as the guideline would be invalid | Decided, until the official PDF is supplied |
| D4 | 2026-12-26 | Protocol Sections 4–5 stay binding over SIIA where they differ | The protocol says so (Section 3); changing the algorithm also requires changing the nephrologists' instructions. Differences are listed in `protocol/v1.1-siia/CHANGES.md` | Decided; open question to supervisor |
| D5 | 2026-12-26 | Chunks of 512 tokens, 64 overlap, on word boundaries, tokenizer cl100k_base | 512/64 from the proposal (protocol README). The proposal names no tokenizer; cl100k_base is fixed and recorded so sizes are reproducible | Decided (size); tokenizer provisional |
| D6 | 2026-12-26 | Reference lists, acknowledgements and conflict-of-interest sections excluded from chunks | They contain no rules, and their many author names and journal titles add retrieval noise | Provisional |
| D7 | 2026-12-26 | Hybrid retrieval: BM25 + dense, RRF k = 60, re-rank, 7 fixed queries, top 3 per query | Hybrid + re-rank + fixed queries + top 3: protocol file 05. RRF with k = 60 is the standard parameter-free fusion, so nothing is tuned on the evaluation reports | Decided (structure) |
| D8 | 2026-12-26 | Priority applied as: among the 10 most relevant re-ranked candidates, sort by priority, keep 3 | Protocol says "put priority-1 chunks first" when re-ranking. Applying priority to all candidates would let an irrelevant SIIA chunk displace a relevant ESH one; limiting to the top 10 keeps relevance first. `priority_policy: none` is available for comparison | Provisional |
| D9 | 2026-12-26 | Dense model BAAI/bge-large-en-v1.5 | Guidelines are in English; strong English retrieval model; already cached locally; used in the team's previous hypertension RAG project | Provisional — compare with alternatives |
| D10 | 2026-12-26 | Reranker cross-encoder/ms-marco-MiniLM-L-6-v2 | Disk nearly full (3 GB free); this model is cached (90 MB). bge-reranker-v2-m3 (2.3 GB) is the stronger candidate | Provisional — compare once space allows |
| D11 | 2026-12-26 | Research mode on by default (per-item reasoning + verbatim evidence) | Investigator's requirement: answers must be auditable for valid reasoning. Kept separate from Items 1–17 so the protocol answer is unchanged and validated on its own | Decided |
| D12 | 2026-12-26 | Evidence quotes verified by exact substring match (after whitespace/Unicode normalisation) | A quote the model cannot reproduce verbatim is not evidence it read the passage; exact match is objective and needs no judge model | Decided |
| D13 | 2026-12-26 | Answers never repaired; invalid output counts as a model error | Protocol file 05 section C | Decided |
| D14 | 2026-12-26 | No server-side model fallback for Claude on refusal | A fallback would answer with a different model than the one being evaluated | Decided |
| D15 | 2026-12-26 | Claude runs without a temperature setting | Current Claude models reject temperature/top_p. Conflicts with the protocol's "temperature 0": supervisor must accept "fixed model version, provider-default sampling", with test-retest over 3 repeats measuring consistency | Open — supervisor |
| D16 | 2026-12-26 | Ollama: num_ctx 32768, temperature 0, seed 42, local weights digest recorded | Prompt is ~15–20k tokens; Ollama's default context would silently drop the start of the prompt | Decided |
| D17 | 2026-12-26 | Provider schema = protocol schema with $refs inlined and length/pattern/array-size constraints removed | Providers reject those keywords. The removed constraints are still enforced by validating every answer against the full schema | Decided |
| D18 | 2026-12-26 | BPV cut-off 15, surge cut-off 55 | Placeholders: the protocol fixes them after the pilot. 15 = example in the reference calculator; 55 = Kario 2003 (protocol README) | Provisional |
| D19 | 2026-12-26 | MVP model panel: Claude Opus/Sonnet/Haiku 5.5 (one family, three capability levels), a Gemini model (second provider, id chosen from the live model list), Qwen3 1.7B and 8B via Ollama (local, open weights) | Panel is designed to answer questions, not to pick a winner in advance: effect of capability within a family, generalisation across providers, and whether a local model (data stay in the hospital) is viable. Final panel to be chosen from measured results | Provisional |
| D20 | 2026-12-26 | Synthetic dataset of 7 cases, each asserted by the reference calculator to exercise its intended path | No real reports yet. Cases cover each branch: white-coat, reverse dipper + nocturnal, masked treated, borderline, inadequate, missing flags + sleep-source priority + no office BP, arrhythmia | Provisional (MVP only) |
