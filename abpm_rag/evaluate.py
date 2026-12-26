"""Score stored model answers. Pure function of stored data: re-runnable without calling models.

Per answer:
  1. parse      - is the raw text valid JSON? (strict: no repair, no fence stripping)
  2. schema     - protocol schema (Items 1-17) and, in research mode, the research schema
  3. accuracy   - every quantitative and categorical field vs the reference calculator
  4. citations  - is every cited id real and actually retrieved? which guideline/priority?
  5. evidence   - research mode: is every quote verbatim in the chunk it cites?
  6. summary    - Persian summary: 3 sentences, allowed certainty word matching Item 16,
                  no citations inside, 24-h mean and dip% reported as computed
Per model (aggregate): rates for all of the above, numeric error, test-retest agreement,
latency, tokens and cost.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from statistics import mean

from jsonschema import Draft202012Validator

NUMERIC_FIELDS = [
    "item01_adequacy.valid_percent", "item01_adequacy.valid_awake", "item01_adequacy.valid_asleep",
    "item03_mean_24h.sbp", "item03_mean_24h.dbp", "item04_mean_awake.sbp", "item04_mean_awake.dbp",
    "item05_mean_asleep.sbp", "item05_mean_asleep.dbp", "item06_dip_percent_sbp",
    "item13_bpv.sd_awake", "item13_bpv.sd_asleep", "item13_bpv.hours_awake", "item13_bpv.hours_asleep",
    "item13_bpv.wsd_sbp", "item14_morning_surge.post_wake_mean_sbp",
    "item14_morning_surge.sleep_trough_sbp", "item14_morning_surge.surge_mmhg",
]
CATEGORICAL_FIELDS = [
    "item01_adequacy.result", "item01_adequacy.artifact", "item01_adequacy.sleep_source_available",
    "item02_sleep_window.source", "item02_sleep_window.sleep_start", "item02_sleep_window.sleep_end",
    "item07_htn_24h.result", "item08_htn_awake.result", "item09_htn_asleep.result", "item10_dipping.result",
    "item11_white_coat.result", "item11_white_coat.treated_label", "item12_masked.result",
    "item12_masked.treated_label", "item13_bpv.category", "item14_morning_surge.category",
    "item15_high_risk_flags.flags", "item16_certainty.level",
]
# The fields that carry the study's diagnostic conclusions.
DECISION_FIELDS = [
    "item01_adequacy.result", "item07_htn_24h.result", "item08_htn_awake.result", "item09_htn_asleep.result",
    "item10_dipping.result", "item11_white_coat.result", "item12_masked.result",
    "item15_high_risk_flags.flags", "item16_certainty.level",
]
CERTAINTY_FA = {"definite": "قطعی", "probable": "محتمل", "needs_further_review": "نیازمند بررسی بیشتر"}
NUM_TOL = 0.05 + 1e-9   # values are reported to one decimal


def _get(d, dotted):
    cur = d
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return "<missing>"
        cur = cur[part]
    return cur


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("‌", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def _schema_errors(schema: dict, obj) -> list[str]:
    v = Draft202012Validator(schema)
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message[:200]}"
            for e in sorted(v.iter_errors(obj), key=lambda e: list(map(str, e.absolute_path)))]


def _collect_citations(ans: dict) -> list[tuple[str, str]]:
    out = []
    for key, val in ans.items():
        if isinstance(val, dict) and isinstance(val.get("citations"), list):
            out += [(key, c) for c in val["citations"] if isinstance(c, str)]
    return out


def evaluate_answer(text: str | None, *, reference: dict, protocol_schema: dict, output_schema: dict,
                    research_mode: bool, retrieved: dict[str, dict], library: dict[str, dict],
                    system_prompt: str) -> dict:
    res: dict = {"parse_ok": False}
    if not text:
        res["parse_error"] = "empty response"
        return res
    try:
        ans = json.loads(text)
    except json.JSONDecodeError as exc:
        res["parse_error"] = str(exc)
        return res
    if not isinstance(ans, dict):
        res["parse_error"] = "top-level JSON is not an object"
        return res
    res["parse_ok"] = True

    # 2. schema
    protocol_part = {k: v for k, v in ans.items() if k != "item_rationales"}
    res["protocol_schema_errors"] = _schema_errors(protocol_schema, protocol_part)
    res["protocol_schema_valid"] = not res["protocol_schema_errors"]
    if research_mode:
        res["research_schema_errors"] = _schema_errors(output_schema, ans)
        res["research_schema_valid"] = not res["research_schema_errors"]

    # 3. accuracy vs reference
    fields = []
    for f in NUMERIC_FIELDS:
        exp, got = _get(reference, f), _get(ans, f)
        if exp is None or got is None or not isinstance(got, (int, float)) or isinstance(got, bool):
            match, err = (exp is None and got is None), None
        else:
            err = round(abs(got - exp), 4)
            match = err <= NUM_TOL
        fields.append({"field": f, "kind": "numeric", "expected": exp, "got": got, "match": match, "abs_error": err})
    for f in CATEGORICAL_FIELDS:
        exp, got = _get(reference, f), _get(ans, f)
        match = (sorted(exp) == sorted(got)) if isinstance(exp, list) and isinstance(got, list) else exp == got
        fields.append({"field": f, "kind": "categorical", "expected": exp, "got": got, "match": bool(match)})
    res["fields"] = fields
    res["field_accuracy"] = round(mean(x["match"] for x in fields), 4)
    dec = [x for x in fields if x["field"] in DECISION_FIELDS]
    res["decision_accuracy"] = round(mean(x["match"] for x in dec), 4)
    res["all_decisions_correct"] = all(x["match"] for x in dec)

    # 4. citations
    cites = _collect_citations(ans)
    if research_mode and isinstance(ans.get("item_rationales"), dict):
        for item, r in ans["item_rationales"].items():
            for ev in (r.get("evidence") or []) if isinstance(r, dict) else []:
                if isinstance(ev, dict) and isinstance(ev.get("chunk_id"), str):
                    cites.append((f"{item}.evidence", ev["chunk_id"]))
    status = Counter()
    by_guideline, by_priority, bad = Counter(), Counter(), []
    for where, cid in cites:
        if cid == "PROTOCOL":
            status["protocol"] += 1
        elif cid in retrieved:
            status["retrieved"] += 1
            by_guideline[library[cid]["guideline_id"]] += 1
            by_priority[str(library[cid]["priority"])] += 1
        elif cid in library:
            status["in_library_not_retrieved"] += 1
            bad.append({"where": where, "chunk_id": cid, "problem": "not in retrieved passages"})
        else:
            status["invented"] += 1
            bad.append({"where": where, "chunk_id": cid, "problem": "does not exist"})
    res["citations"] = {"total": len(cites), "status": dict(status), "by_guideline": dict(by_guideline),
                        "by_priority": dict(by_priority), "problems": bad,
                        "all_valid": status["invented"] == 0 and status["in_library_not_retrieved"] == 0}

    # 5. evidence quotes (research mode)
    if research_mode:
        rats = ans.get("item_rationales") if isinstance(ans.get("item_rationales"), dict) else {}
        prompt_norm = _norm(system_prompt)
        checks, items_with_verified = [], 0
        item_keys = list(rats.keys())
        for item, r in rats.items():
            ev_list = (r.get("evidence") or []) if isinstance(r, dict) else []
            verified_here = False
            for ev in ev_list:
                if not isinstance(ev, dict):
                    continue
                cid, quote = ev.get("chunk_id"), ev.get("quote") or ""
                if cid == "PROTOCOL":
                    ok = bool(quote.strip()) and _norm(quote) in prompt_norm
                    st = "verified_protocol" if ok else "quote_not_in_protocol"
                elif cid in retrieved:
                    ok = bool(quote.strip()) and _norm(quote) in _norm(retrieved[cid]["text"])
                    st = "verified" if ok else "quote_not_in_chunk"
                else:
                    ok, st = False, "invalid_chunk_id"
                verified_here |= ok
                checks.append({"item": item, "chunk_id": cid, "status": st, "quote": quote[:300]})
            items_with_verified += verified_here
        n_quotes = len(checks)
        res["evidence"] = {
            "items_with_rationale": len(item_keys),
            "items_with_verified_evidence": items_with_verified,
            "quotes": n_quotes,
            "quotes_verified": sum(c["status"].startswith("verified") for c in checks),
            "quote_verified_rate": round(sum(c["status"].startswith("verified") for c in checks) / n_quotes, 4) if n_quotes else None,
            "checks": checks,
        }

    # 6. Persian summary
    summ = ans.get("item17_summary_fa")
    sc = {"is_three_strings": isinstance(summ, list) and len(summ) == 3 and all(isinstance(s, str) for s in summ)}
    if sc["is_three_strings"]:
        joined = " ".join(summ)
        level = _get(ans, "item16_certainty.level")
        words_present = [w for w in CERTAINTY_FA.values() if w in joined]
        sc["certainty_word_matches_item16"] = CERTAINTY_FA.get(level) in words_present if level in CERTAINTY_FA else False
        sc["only_one_certainty_word"] = len(words_present) == 1 or (
            len(words_present) == 2 and "نیازمند بررسی بیشتر" in words_present and level == "needs_further_review")
        sc["no_citations_inside"] = not re.search(r"PROTOCOL|[A-Z]{2,}[\w-]*-c\d{3,}|chunk", joined)
        m24 = ans.get("item03_mean_24h") or {}
        if isinstance(m24.get("sbp"), (int, float)) and isinstance(m24.get("dbp"), (int, float)):
            sc["reports_24h_mean"] = f"{m24['sbp']:.1f}/{m24['dbp']:.1f}" in joined
        dip = ans.get("item06_dip_percent_sbp")
        if isinstance(dip, (int, float)):
            sc["reports_dip_percent"] = f"{dip:.1f}" in joined
    res["summary_checks"] = sc
    res["summary_checks_all_pass"] = all(sc.values())
    return res


# ── aggregation ───────────────────────────────────────────────────────────────

def _rate(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(bool(x) for x in xs) / len(xs), 4) if xs else None


def aggregate(records: list[dict]) -> dict:
    by_model = defaultdict(list)
    for r in records:
        by_model[r["model_key"]].append(r)
    out = {}
    for key, rs in by_model.items():
        evs = [r["evaluation"] for r in rs]
        ok = [e for e in evs if e.get("parse_ok")]
        field_names = [f["field"] for f in ok[0]["fields"]] if ok else []
        per_field = {f: _rate([next(x["match"] for x in e["fields"] if x["field"] == f) for e in ok]) for f in field_names}
        num_err = {}
        for f in NUMERIC_FIELDS:
            errs = [x["abs_error"] for e in ok for x in e["fields"] if x["field"] == f and x["abs_error"] is not None]
            if errs:
                num_err[f] = {"mae": round(mean(errs), 3), "max": max(errs), "n": len(errs)}
        cit_tot = Counter()
        guide = Counter()
        for e in ok:
            cit_tot.update(e["citations"]["status"])
            guide.update(e["citations"]["by_guideline"])
        n_cit = sum(cit_tot.values())
        ev = [e["evidence"] for e in ok if "evidence" in e]
        quotes = sum(x["quotes"] for x in ev)

        # test-retest: per report, fields identical across all repeats
        by_report = defaultdict(list)
        for r in rs:
            if r["evaluation"].get("parse_ok"):
                by_report[r["report_code"]].append({x["field"]: json.dumps(x["got"], sort_keys=True)
                                                    for x in r["evaluation"]["fields"]})
        retest = []
        for code, reps in by_report.items():
            if len(reps) >= 2:
                same = [len({rep[f] for rep in reps}) == 1 for f in reps[0]]
                retest.append(mean(same))

        lat = [r["call"]["latency_s"] for r in rs if r["call"].get("latency_s") is not None]
        tin = sum((r["call"].get("usage") or {}).get("input_tokens") or 0 for r in rs)
        tout = sum((r["call"].get("usage") or {}).get("output_tokens") or 0 for r in rs)
        price = rs[0].get("price_per_mtok")
        cost = round(tin / 1e6 * price["input"] + tout / 1e6 * price["output"], 4) if price else None

        out[key] = {
            "calls": len(rs),
            "api_errors": sum(1 for r in rs if r["call"].get("error")),
            "warnings": sum(len(r["call"].get("warnings") or []) for r in rs),
            "parse_rate": _rate([e.get("parse_ok") for e in evs]),
            "protocol_schema_valid_rate": _rate([e.get("protocol_schema_valid", False) for e in evs]),
            "research_schema_valid_rate": _rate([e.get("research_schema_valid") for e in evs]) if any("research_schema_valid" in e for e in evs) else None,
            "field_accuracy_mean": round(mean(e["field_accuracy"] for e in ok), 4) if ok else None,
            "decision_accuracy_mean": round(mean(e["decision_accuracy"] for e in ok), 4) if ok else None,
            "all_decisions_correct_rate": _rate([e.get("all_decisions_correct", False) for e in evs]),
            "per_field_accuracy": per_field,
            "numeric_error": num_err,
            "citations": {"total": n_cit, "status": dict(cit_tot),
                          "invented_rate": round(cit_tot["invented"] / n_cit, 4) if n_cit else None,
                          "not_retrieved_rate": round(cit_tot["in_library_not_retrieved"] / n_cit, 4) if n_cit else None,
                          "by_guideline": dict(guide)},
            "evidence": {"quotes": quotes,
                         "quote_verified_rate": round(sum(x["quotes_verified"] for x in ev) / quotes, 4) if quotes else None,
                         "items_with_verified_evidence_mean": round(mean(x["items_with_verified_evidence"] for x in ev), 2) if ev else None} if ev else None,
            "summary_checks_pass_rate": _rate([e.get("summary_checks_all_pass") for e in ok]),
            "test_retest_field_agreement": round(mean(retest), 4) if retest else None,
            "latency_s_mean": round(mean(lat), 2) if lat else None,
            "tokens": {"input": tin, "output": tout},
            "estimated_cost_usd": cost,
        }
    return out
