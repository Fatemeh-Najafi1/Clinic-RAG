"""Fast tests: no network, no models. Run with `python -m pytest -q`."""

import json
import re
from pathlib import Path

import pytest

from abpm_rag import evaluate as ev
from abpm_rag import provenance as pv
from abpm_rag.library import chunk_text
from abpm_rag.models import ModelSpec, make_adapter
from abpm_rag.protocol import PLACEHOLDER_RE, Protocol, portable_schema

ROOT = pv.REPO_ROOT
CUTOFFS = {"bpv": 15, "surge": 55}


@pytest.fixture(scope="module")
def proto():
    return Protocol("protocol/v1.1-siia", research_mode=True, cutoffs=CUTOFFS, few_shot="synthetic_template")


@pytest.fixture(scope="module")
def example_report():
    return pv.read_json(ROOT / "protocol/v1.0/input_example_SYNTHETIC.json")


# ── protocol ────────────────────────────────────────────────────────────────

def test_v10_files_are_verbatim_zip_copies():
    expected = {  # sha256 of the files inside ABPM_RAG_prompt_package_v1.zip
        "system_prompt_EN.md": "2f1cc62b4a4b064fcb3968b5a51b9ae85d3a7d10ce745c6d2a3922c995d959ee",
        "output_schema.json": "6209539e26b175e9d69adc5354c085f9bf450f6d8e5d24e1594737b586d86c56",
        "reference_calculator.py": "4ab84db2c8352b15dd65d11219520448d71005f19e267c9d4bfe30ec82d7e431",
    }
    for name, sha in expected.items():
        assert pv.sha256_file(ROOT / "protocol/v1.0" / name) == sha, name
    assert pv.sha256_file(ROOT / "protocol/v1.1-siia/reference_calculator.py") == expected["reference_calculator.py"]


def test_system_prompt_fully_filled(proto):
    assert not PLACEHOLDER_RE.findall(proto.system_prompt)
    assert "SIIA 2024 standards" in proto.system_prompt
    assert "## 10. Research mode" in proto.system_prompt
    assert "<!--" not in proto.system_prompt
    assert proto.few_shot_report_codes == ["FS-EXAMPLE (SYNTHETIC – format only, not a real patient)"]


def test_research_mode_off_gives_exact_protocol_schema():
    p = Protocol("protocol/v1.1-siia", research_mode=False, cutoffs=CUTOFFS, few_shot="none")
    assert p.output_schema == p.protocol_schema
    assert "Research mode" not in p.system_prompt


def test_portable_schema_has_no_unsupported_keywords(proto):
    text = json.dumps(portable_schema(proto.output_schema))
    for kw in ('"$ref"', '"minLength"', '"minItems"', '"maxItems"', '"pattern"', '"uniqueItems"', '"$defs"'):
        assert kw not in text, kw
    assert '"item_rationales"' in text and '"other_description"' in text


def test_user_message_contains_report_and_passages(proto, example_report):
    msg = proto.user_message(example_report, [{"chunk_id": "X-c0001", "source": "X", "text": "t"}])
    assert json.dumps(example_report, ensure_ascii=False) in msg
    assert '"chunk_id": "X-c0001"' in msg and "{{" not in msg


def test_reference_calculator_reproduces_protocol_example(proto, example_report):
    ref = proto.reference_output(example_report)
    assert ref["item03_mean_24h"] == {"sbp": 137.3, "dbp": 84.0}
    assert ref["item06_dip_percent_sbp"] == 9.7
    assert ref["item12_masked"]["result"] == "yes"
    assert ref["item16_certainty"]["level"] == "probable"


# ── chunking ────────────────────────────────────────────────────────────────

def test_chunk_text_respects_size_and_overlap():
    import tiktoken
    enc = tiktoken.get_encoding("cl100k_base")
    text = " ".join(f"word{i} blood pressure monitoring." for i in range(2000))
    spans = chunk_text(text, enc, 512, 64)
    assert len(spans) > 5
    for (s, e) in spans:
        assert len(enc.encode(text[s:e].strip())) <= 512
    for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
        assert s2 < e1, "consecutive chunks must overlap"
    assert spans[-1][1] == len(text)


# ── evaluator ───────────────────────────────────────────────────────────────

def _eval(proto, report, model):
    ref = proto.reference_output(report)
    passages = [{"chunk_id": "SIIA2024-c0001", "source": "SIIA2024", "text": "Average 24-hour, day-time (awake), and night-time (asleep) values for systolic and diastolic BP."}]
    lib = {"SIIA2024-c0001": {**passages[0], "guideline_id": "SIIA2024", "priority": 1}}
    ctx = {"reference": ref, "passages": passages, "research_mode": True, "protocol_version": "1.1-siia",
           "item_keys": pv.read_json(proto.dir / "research_mode_schema_extension.json")["item_keys"]}
    res = make_adapter(ModelSpec(key=model, provider="mock", model=model)).generate(
        proto.system_prompt, "", proto.output_schema, {}, ctx)
    return ev.evaluate_answer(res.text, reference=ref, protocol_schema=proto.protocol_schema,
                              output_schema=proto.output_schema, research_mode=True,
                              retrieved=lib, library=lib, system_prompt=proto.system_prompt)


def test_reference_mock_scores_perfectly(proto, example_report):
    e = _eval(proto, example_report, "reference")
    assert e["parse_ok"] and e["protocol_schema_valid"] and e["research_schema_valid"], e.get("research_schema_errors")
    assert e["field_accuracy"] == 1.0 and e["all_decisions_correct"]
    assert e["citations"]["all_valid"]
    assert e["evidence"]["quote_verified_rate"] == 1.0
    assert e["summary_checks"]["certainty_word_matches_item16"]


def test_faulty_mock_errors_are_all_caught(proto, example_report):
    e = _eval(proto, example_report, "faulty")
    wrong = {f["field"] for f in e["fields"] if not f["match"]}
    assert "item03_mean_24h.sbp" in wrong
    assert "item10_dipping.result" in wrong
    assert any(p["chunk_id"] == "ESH2023-c9999" and p["problem"] == "does not exist" for p in e["citations"]["problems"])
    assert any(c["item"] == "item08_htn_awake" and c["status"] == "quote_not_in_chunk" for c in e["evidence"]["checks"])


def test_broken_json_is_not_repaired(proto, example_report):
    e = _eval(proto, example_report, "broken_json")
    assert e["parse_ok"] is False


def test_dataset_files_match_manifest():
    man = pv.read_json(ROOT / "datasets/synthetic_v1/dataset.json")
    for case in man["cases"]:
        assert pv.sha256_file(ROOT / "datasets/synthetic_v1" / case["file"]) == case["sha256"]
