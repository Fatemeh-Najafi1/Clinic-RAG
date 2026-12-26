# Protocol v1.1-siia — changes from v1.0

v1.0 is the unmodified prompt package (`ABPM_RAG_prompt_package_v1.zip`,
sha256 `14b200dc821afd9fc34b160a9bf8835b94ffff08da7f83ae4a2af49964ac9be0`), kept in `protocol/v1.0/`.

| # | Change | Files | Decided by | Date |
|---|---|---|---|---|
| 1 | Source hierarchy (Section 3): SIIA 2024 is the highest-priority guideline, then ESH sources, then ESC 2024 (background only). AHA/ACC removed from the hierarchy. Added an explicit rule: if any passage (including SIIA) differs from Sections 4–5, Sections 4–5 win. | `system_prompt_EN.md`, `system_prompt_FA.md` | Supervisor (verbal, relayed by the investigator) | 2026-12-26 |
| 2 | Version strings: `protocol_version` const is `"1.1-siia"`. | `output_schema.json`, `few_shot_template.md`, `system_prompt_*.md` | Implementation consequence of #1 | 2026-12-26 |
| 3 | Research mode added: `research_mode_addendum.md` (appended to the system prompt as Section 10) and `research_mode_schema_extension.json` (adds `item_rationales`). Items 1–17 are unchanged and still validated against `output_schema.json`. Research mode is ON by default in experiment configs; turning it off gives the exact protocol output. | new files | Investigator | 2026-12-26 |

Unchanged: Sections 1–2 and 4–9, thresholds, the algorithm, the summary style, `reference_calculator.py`
(byte-identical to v1.0), and `input_example_SYNTHETIC.json`.

## Open: SIIA 2024 differs from Sections 4–5 in these places (for the supervisor)

Sections 4–5 stay binding, so these differences do not change any answer. They are listed so the
supervisor can decide whether the protocol itself should follow SIIA.

| Topic | Protocol v1.0 / v1.1-siia | SIIA 2024 (Omboni et al., p. 430–431) |
|---|---|---|
| Automatic validity range when the device has no flag | SBP 70–250, DBP 40–150, SBP > DBP | SBP 50–300, DBP 40–150, pulse pressure 10–150, HR 40–150 (Table 2); SIIA also recommends manual artifact review rather than automatic thresholds |
| Dipping | Systolic only | Systolic **and** diastolic, evaluated independently; dipper if both fall ≥ 10%, non-dipper if either falls < 10% (Table 5) |
| Extreme dipper | dip ≥ 20% | dip > 20% |
| Study adequacy | ≥ 70% valid **and** ≥ 20 awake **and** ≥ 7 asleep valid readings | Research: ≥ 24 h recording and ≥ 70% of expected readings (with ≥ 1 reading / 20 min). Clinical: ≥ 20 day and ≥ 7 night valid readings |
| BP variability | Weighted SD with a pilot-derived cut-off | No accepted reference values; day SBP SD 15 / night SBP SD 12 mmHg "might be a reasonable reference" |
| Hypertension thresholds | 130/80, 135/85, 120/70 | Same (Table 3) |
