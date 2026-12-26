"""Run an experiment config end to end and write a self-describing run record.

runs/<experiment>/<run_id>/
  manifest.json      everything needed to reproduce the run (config, hashes, versions, git)
  inputs/            exact system prompt, schemas, retrieved passages, user message per report
  references.json    reference-calculator answer per report (the scoring key for this run)
  calls.jsonl        one line per model call: raw answer (never repaired), provider reasoning,
                     settings applied, usage, latency, and its evaluation
  evaluation.json    aggregate scores per model
  report.md          human-readable summary table
  review.md          per-answer audit sheet: each item's answer vs expected, reasoning, evidence
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import yaml

from . import evaluate as ev
from . import provenance as pv
from .library import build_library, load_chunks
from .models import ModelSpec, make_adapter
from .protocol import Protocol, portable_schema
from .retrieval import load_query_set, run_retrieval
from .report import write_report, write_review

ARTIFACTS = pv.REPO_ROOT / "artifacts"
RUNS = pv.REPO_ROOT / "runs"


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_dataset(cfg: dict) -> tuple[dict, list[dict]]:
    ddir = pv.REPO_ROOT / cfg["path"]
    manifest = pv.read_json(ddir / "dataset.json")
    wanted = cfg.get("reports", "all")
    reports = []
    for case in manifest["cases"]:
        if wanted != "all" and case["report_code"] not in wanted:
            continue
        path = ddir / case["file"]
        actual = pv.sha256_file(path)
        if actual != case["sha256"]:
            raise RuntimeError(f"dataset file changed since manifest: {path} ({actual} != {case['sha256']})")
        reports.append(pv.read_json(path))
    if not reports:
        raise RuntimeError("no reports selected")
    return manifest, reports


def prepare(config_path: str | Path) -> dict:
    """Everything a run needs except the model calls. Also used by `prepare` CLI for dry runs."""
    cfg = load_config(config_path)
    lib_cfg = cfg["library"]
    build_dir = build_library(pv.REPO_ROOT / lib_cfg["registry"], ARTIFACTS / "library", lib_cfg.get("chunking"))
    chunks = load_chunks(build_dir)
    lib_manifest = pv.read_json(build_dir / "manifest.json")

    qset = load_query_set(pv.REPO_ROOT / cfg["retrieval"]["query_set"])
    retrieval = run_retrieval(chunks, lib_manifest["build_id"], qset, cfg["retrieval"].get("overrides"), ARTIFACTS)

    pcfg = cfg["protocol"]
    protocol = Protocol(pcfg["version"], research_mode=pcfg.get("research_mode", True),
                        cutoffs=cfg["cutoffs"], few_shot=pcfg.get("few_shot", "synthetic_template"))
    ds_manifest, reports = load_dataset(cfg["dataset"])
    leak = set(protocol.few_shot_report_codes) & {r["report_code"] for r in reports}
    if leak:
        raise RuntimeError(f"few-shot examples overlap with the test reports: {sorted(leak)}")

    references = {r["report_code"]: protocol.reference_output(r) for r in reports}
    return dict(cfg=cfg, config_path=Path(config_path), build_dir=build_dir, chunks=chunks,
                lib_manifest=lib_manifest, query_set=qset, retrieval=retrieval, protocol=protocol,
                ds_manifest=ds_manifest, reports=reports, references=references)


def run(config_path: str | Path, only_models: list[str] | None = None, max_reports: int | None = None,
        repeats: int | None = None) -> Path:
    P = prepare(config_path)
    cfg, protocol, retrieval = P["cfg"], P["protocol"], P["retrieval"]
    reports = P["reports"][:max_reports] if max_reports else P["reports"]
    n_rep = repeats or cfg.get("repeats", 1)
    specs = [ModelSpec.from_config(m) for m in cfg["models"]]
    if only_models:
        specs = [s for s in specs if s.key in only_models]
        if not specs:
            raise RuntimeError(f"no models match {only_models}")

    config_hash = pv.sha256_json(cfg)
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "_" + config_hash[:8]
    rdir = RUNS / cfg["experiment"] / run_id
    (rdir / "inputs" / "user_messages").mkdir(parents=True, exist_ok=True)

    passages = retrieval["passages"]
    port = portable_schema(protocol.output_schema)
    (rdir / "inputs" / "system_prompt.txt").write_text(protocol.system_prompt, encoding="utf-8")
    pv.write_json(rdir / "inputs" / "output_schema.json", protocol.output_schema)
    pv.write_json(rdir / "inputs" / "provider_schema.json", port)
    pv.write_json(rdir / "inputs" / "retrieval.json", retrieval)
    user_msgs = {}
    for r in reports:
        msg = protocol.user_message(r, passages)
        user_msgs[r["report_code"]] = msg
        (rdir / "inputs" / "user_messages" / f"{r['report_code']}.txt").write_text(msg, encoding="utf-8")
    pv.write_json(rdir / "references.json", {k: P["references"][k] for k in user_msgs})

    import tiktoken
    enc = tiktoken.get_encoding("cl100k_base")
    sys_tokens = len(enc.encode(protocol.system_prompt))

    adapters = {s.key: make_adapter(s) for s in specs}
    manifest = {
        "run_id": run_id,
        "experiment": cfg["experiment"],
        "description": cfg.get("description"),
        "status": "running",
        "started_at": pv.utc_now(),
        "config": {"file": pv.file_record(P["config_path"]), "content": cfg, "sha256": config_hash},
        "cli_overrides": {"only_models": only_models, "max_reports": max_reports, "repeats": repeats},
        "protocol": protocol.fingerprint(),
        "library": {"build_id": P["lib_manifest"]["build_id"], "manifest": P["lib_manifest"]},
        "retrieval": {"retrieval_id": retrieval["retrieval_id"], "passages_sha256": retrieval["passages_sha256"],
                      "n_passages": len(passages), "config": retrieval["config"],
                      "model_revisions": retrieval["model_revisions"], "query_set_id": retrieval["query_set_id"]},
        "dataset": {"dataset_id": P["ds_manifest"]["dataset_id"], "kind": P["ds_manifest"].get("kind"),
                    "reports": list(user_msgs), "manifest_sha256": pv.sha256_json(P["ds_manifest"])},
        "references_sha256": pv.sha256_json({k: P["references"][k] for k in user_msgs}),
        "provider_schema_sha256": pv.sha256_json(port),
        "repeats": n_rep,
        "models": [{**s.__dict__, "describe": adapters[s.key].describe()} for s in specs],
        "evaluator": {"evaluate_py_sha256": pv.sha256_file(Path(ev.__file__))},
        "code": pv.code_fingerprint(),
        "git": pv.git_state(),
        "environment": pv.environment(),
    }
    pv.write_json(rdir / "manifest.json", manifest)

    lib = {c["chunk_id"]: c for c in P["chunks"]}
    retrieved = {p["chunk_id"]: lib[p["chunk_id"]] for p in passages}
    item_keys = pv.read_json(protocol.dir / "research_mode_schema_extension.json")["item_keys"] \
        if protocol.research_mode else []
    records = []
    total = len(specs) * len(reports) * n_rep
    n = 0
    for spec in specs:
        adapter = adapters[spec.key]
        for r in reports:
            code = r["report_code"]
            for rep in range(1, n_rep + 1):
                n += 1
                print(f"[{n}/{total}] {spec.key} | {code} | repeat {rep}", flush=True)
                context = {"reference": P["references"][code], "passages": passages, "item_keys": item_keys,
                           "research_mode": protocol.research_mode, "protocol_version": protocol.protocol_schema["properties"]["protocol_version"]["const"],
                           "prompt_tokens_estimate": sys_tokens + len(enc.encode(user_msgs[code]))}
                started = pv.utc_now()
                result = adapter.generate(protocol.system_prompt, user_msgs[code], protocol.output_schema, port, context)
                evaluation = ev.evaluate_answer(
                    result.text, reference=P["references"][code], protocol_schema=protocol.protocol_schema,
                    output_schema=protocol.output_schema, research_mode=protocol.research_mode,
                    retrieved=retrieved, library=lib, system_prompt=protocol.system_prompt)
                rec = {"run_id": run_id, "call_id": f"{spec.key}|{code}|{rep}", "model_key": spec.key,
                       "provider": spec.provider, "requested_model": spec.model, "report_code": code,
                       "repeat": rep, "started_at": started,
                       "user_message_sha256": pv.sha256_text(user_msgs[code]),
                       "price_per_mtok": spec.price_per_mtok, "call": result.to_dict(), "evaluation": evaluation}
                pv.append_jsonl(rdir / "calls.jsonl", rec)
                records.append(rec)
                status = "ERROR " + result.error if result.error else (
                    f"parse={evaluation['parse_ok']} decisions={evaluation.get('decision_accuracy')}")
                print(f"    -> {result.latency_s}s {status}", flush=True)

    summary = ev.aggregate(records)
    pv.write_json(rdir / "evaluation.json", {"run_id": run_id, "evaluated_at": pv.utc_now(),
                                             "evaluator_sha256": manifest["evaluator"]["evaluate_py_sha256"],
                                             "per_model": summary})
    manifest.update(status="completed", finished_at=pv.utc_now(), n_calls=len(records))
    pv.write_json(rdir / "manifest.json", manifest)
    write_report(rdir)
    write_review(rdir)
    return rdir


def reevaluate(run_dir: str | Path) -> Path:
    """Re-score a stored run with the current evaluator, without calling any model."""
    rdir = Path(run_dir)
    manifest = pv.read_json(rdir / "manifest.json")
    records = pv.read_jsonl(rdir / "calls.jsonl")
    references = pv.read_json(rdir / "references.json")
    retrieval = pv.read_json(rdir / "inputs" / "retrieval.json")
    schema = pv.read_json(rdir / "inputs" / "output_schema.json")
    system_prompt = (rdir / "inputs" / "system_prompt.txt").read_text(encoding="utf-8")
    research = manifest["protocol"]["research_mode"]
    proto_dir = pv.REPO_ROOT / "protocol" / manifest["protocol"]["version"]
    protocol_schema = pv.read_json(proto_dir / "output_schema.json")
    if pv.sha256_json(protocol_schema) != manifest["protocol"]["protocol_schema_sha256"]:
        raise RuntimeError("protocol schema on disk differs from the one used in this run")
    build_dir = ARTIFACTS / "library" / manifest["library"]["build_id"]
    lib = {c["chunk_id"]: c for c in load_chunks(build_dir)}
    retrieved = {p["chunk_id"]: lib[p["chunk_id"]] for p in retrieval["passages"]}
    for rec in records:
        rec["evaluation"] = ev.evaluate_answer(
            rec["call"]["text"], reference=references[rec["report_code"]], protocol_schema=protocol_schema,
            output_schema=schema, research_mode=research, retrieved=retrieved, library=lib,
            system_prompt=system_prompt)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = rdir / f"evaluation_{stamp}.json"
    pv.write_json(out, {"run_id": manifest["run_id"], "evaluated_at": pv.utc_now(),
                        "evaluator_sha256": pv.sha256_file(Path(ev.__file__)),
                        "per_model": ev.aggregate(records)})
    return out
