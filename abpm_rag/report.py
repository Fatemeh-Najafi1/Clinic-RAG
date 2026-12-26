"""Human-readable outputs: run summary, per-answer audit sheet, cross-run comparison."""

from __future__ import annotations

import json
from pathlib import Path

from . import provenance as pv


def _pct(x):
    return "—" if x is None else f"{100 * x:.1f}%"


def _row(key, m):
    ev = m.get("evidence") or {}
    c = m["citations"]
    return (f"| {key} | {m['calls']} | {m['api_errors']} | {_pct(m['parse_rate'])} | "
            f"{_pct(m['protocol_schema_valid_rate'])} | {_pct(m['research_schema_valid_rate'])} | "
            f"{_pct(m['field_accuracy_mean'])} | {_pct(m['decision_accuracy_mean'])} | "
            f"{_pct(m['all_decisions_correct_rate'])} | {_pct(c['invented_rate'])} | "
            f"{_pct(c['not_retrieved_rate'])} | {_pct(ev.get('quote_verified_rate'))} | "
            f"{_pct(m['summary_checks_pass_rate'])} | {_pct(m['test_retest_field_agreement'])} | "
            f"{m['latency_s_mean']} | {m['estimated_cost_usd'] if m['estimated_cost_usd'] is not None else '—'} |")


HEADER = ("| model | calls | API errors | valid JSON | protocol schema | research schema | field acc. | "
          "decision acc. | all decisions right | invented cites | cites not retrieved | quotes verbatim | "
          "summary rules | test-retest | latency s | cost $ |\n" + "|---" * 16 + "|")


def write_report(rdir: Path) -> None:
    man = pv.read_json(rdir / "manifest.json")
    evl = pv.read_json(rdir / "evaluation.json")
    lines = [
        f"# Run {man['run_id']} — {man['experiment']}",
        "",
        man.get("description") or "",
        "",
        f"- Protocol: `{man['protocol']['version']}` · research mode: **{man['protocol']['research_mode']}** · "
        f"few-shot: `{man['protocol']['few_shot']}` · cutoffs: `{man['protocol']['cutoffs']}`",
        f"- Library build: `{man['library']['build_id']}` ({man['library']['manifest']['total_chunks']} chunks) · "
        f"retrieval: `{man['retrieval']['retrieval_id']}` ({man['retrieval']['n_passages']} passages)",
        f"- Dataset: `{man['dataset']['dataset_id']}` ({man['dataset']['kind']}) · reports: {', '.join(man['dataset']['reports'])} · repeats: {man['repeats']}",
        f"- Git: `{man['git']['commit']}` dirty={man['git']['dirty']} · code: `{man['code']['package_sha256'][:12]}`",
        f"- Started {man['started_at']} · finished {man.get('finished_at')}",
        "",
        "Accuracy is measured against the protocol's reference calculator (not a clinician gold standard).",
        "",
        HEADER,
    ]
    for key, m in evl["per_model"].items():
        lines.append(_row(key, m))
    lines += ["", "## Guidelines cited (retrieved chunks only)", ""]
    for key, m in evl["per_model"].items():
        lines.append(f"- **{key}**: {json.dumps(m['citations']['by_guideline'])} · status {json.dumps(m['citations']['status'])}")
    lines += ["", "## Fields most often wrong", ""]
    for key, m in evl["per_model"].items():
        worst = sorted(((v, f) for f, v in m["per_field_accuracy"].items() if v is not None and v < 1))[:8]
        lines.append(f"- **{key}**: " + (", ".join(f"`{f}` {_pct(v)}" for v, f in worst) or "none"))
    (rdir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_review(rdir: Path) -> None:
    """One section per answer, for a human to judge whether the reasoning is valid."""
    out = [f"# Audit sheet — run {rdir.name}", "",
           "For each answer: decision fields vs the reference, the model's stated reasoning per item, "
           "and whether each quoted piece of evidence was found verbatim in the cited passage.", ""]
    for rec in pv.read_jsonl(rdir / "calls.jsonl"):
        e, call = rec["evaluation"], rec["call"]
        out += [f"## {rec['call_id']}", "",
                f"served model `{call.get('served_model')}` · latency {call.get('latency_s')}s · "
                f"stop `{call.get('stop_reason')}` · structured output: {call.get('structured_output')}"]
        if call.get("error"):
            out += ["", f"**API error:** {call['error']}"]
        for w in call.get("warnings") or []:
            out += [f"**Warning:** {w}"]
        if not e.get("parse_ok"):
            out += ["", f"**Not valid JSON:** {e.get('parse_error')}", "", "```", (call.get("text") or "")[:1500], "```", ""]
            continue
        if e.get("protocol_schema_errors"):
            out += ["", "**Protocol schema errors:**"] + [f"- {x}" for x in e["protocol_schema_errors"][:15]]
        if e.get("research_schema_errors"):
            out += ["", "**Research schema errors:**"] + [f"- {x}" for x in e["research_schema_errors"][:15]]
        out += ["", "| field | expected | answer | ok |", "|---|---|---|---|"]
        for f in e["fields"]:
            out.append(f"| {f['field']} | `{json.dumps(f['expected'], ensure_ascii=False)}` | "
                       f"`{json.dumps(f['got'], ensure_ascii=False)}` | {'✓' if f['match'] else '✗'} |")
        if e["citations"]["problems"]:
            out += ["", "**Citation problems:**"] + [f"- {p['where']}: `{p['chunk_id']}` — {p['problem']}" for p in e["citations"]["problems"]]
        try:
            ans = json.loads(call["text"])
        except Exception:
            ans = {}
        summ = ans.get("item17_summary_fa")
        if isinstance(summ, list):
            out += ["", "**Persian summary:**", ""] + [f"> {s}" for s in summ]
            out += ["", f"summary checks: `{json.dumps(e['summary_checks'])}`"]
        if "evidence" in e:
            checks = {}
            for c in e["evidence"]["checks"]:
                checks.setdefault(c["item"], []).append(c)
            out += ["", "**Reasoning and evidence per item:**", ""]
            for item, r in (ans.get("item_rationales") or {}).items():
                reasoning = r.get("reasoning") if isinstance(r, dict) else None
                out.append(f"- **{item}** — {reasoning}")
                for c in checks.get(item, []):
                    mark = "✓" if c["status"].startswith("verified") else "✗"
                    out.append(f"  - {mark} `{c['chunk_id']}` ({c['status']}): “{c['quote'][:200]}”")
        if call.get("provider_reasoning"):
            out += ["", "<details><summary>Provider reasoning trace</summary>", "", "```",
                    call["provider_reasoning"][:6000], "```", "</details>"]
        out.append("")
    (rdir / "review.md").write_text("\n".join(out) + "\n", encoding="utf-8")


def compare(run_dirs: list[str]) -> str:
    lines = ["| run | experiment | protocol | research | library | retrieval |" + HEADER.split("\n")[0][1:],
             "|---" * 22 + "|"]
    for d in run_dirs:
        rdir = Path(d)
        man = pv.read_json(rdir / "manifest.json")
        evl = pv.read_json(rdir / "evaluation.json")
        for key, m in evl["per_model"].items():
            lines.append(f"| {man['run_id']} | {man['experiment']} | {man['protocol']['version']} | "
                         f"{man['protocol']['research_mode']} | {man['library']['build_id']} | "
                         f"{man['retrieval']['retrieval_id']} " + _row(key, m))
    return "\n".join(lines)
