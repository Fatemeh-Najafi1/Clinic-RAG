"""Command line.

  python -m abpm_rag build-library [--registry configs/library.yaml]
  python -m abpm_rag prepare  configs/experiments/X.yaml     # build + retrieve + prompts, no model calls
  python -m abpm_rag run      configs/experiments/X.yaml [--models KEY ...] [--max-reports N] [--repeats N]
  python -m abpm_rag evaluate runs/<experiment>/<run_id>     # re-score stored answers
  python -m abpm_rag compare  runs/a/<id> runs/b/<id> ...
  python -m abpm_rag list-models {anthropic,google,ollama}
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="abpm_rag")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-library")
    b.add_argument("--registry", default="configs/library.yaml")
    b.add_argument("--force", action="store_true")
    p = sub.add_parser("prepare")
    p.add_argument("config")
    r = sub.add_parser("run")
    r.add_argument("config")
    r.add_argument("--models", nargs="*")
    r.add_argument("--max-reports", type=int)
    r.add_argument("--repeats", type=int)
    e = sub.add_parser("evaluate")
    e.add_argument("run_dir")
    c = sub.add_parser("compare")
    c.add_argument("run_dirs", nargs="+")
    lm = sub.add_parser("list-models")
    lm.add_argument("provider", choices=["anthropic", "google", "ollama"])
    a = ap.parse_args(argv)

    if a.cmd == "build-library":
        from . import provenance as pv
        from .library import build_library
        out = build_library(pv.REPO_ROOT / a.registry, pv.REPO_ROOT / "artifacts" / "library", force=a.force)
        m = pv.read_json(out / "manifest.json")
        print(f"{m['build_id']}: {m['total_chunks']} chunks")
        for g in m["guidelines"]:
            print(f"  priority {g['priority']}  {g['id']:<18} {g['chunks']:>4} chunks  pages {g['compiled_pages']}")
        for s in m["not_ingested"]:
            print(f"  NOT INGESTED  {s['id']} ({s['status']})")
    elif a.cmd == "prepare":
        from .runner import prepare
        P = prepare(a.config)
        ret = P["retrieval"]
        print(f"library {P['lib_manifest']['build_id']} · retrieval {ret['retrieval_id']} · "
              f"{len(ret['passages'])} passages · {len(P['reports'])} reports")
        for q in ret["per_query"]:
            print(f"  {q['query_id']}: {q['selected']}")
        print(f"system prompt sha256 {P['protocol'].fingerprint()['system_prompt_sha256'][:16]}")
    elif a.cmd == "run":
        from .runner import run
        print(run(a.config, a.models, a.max_reports, a.repeats))
    elif a.cmd == "evaluate":
        from .runner import reevaluate
        print(reevaluate(a.run_dir))
    elif a.cmd == "compare":
        from .report import compare
        print(compare(a.run_dirs))
    elif a.cmd == "list-models":
        if a.provider == "anthropic":
            import anthropic
            for m in anthropic.Anthropic().models.list():
                print(m.id, getattr(m, "display_name", ""))
        elif a.provider == "google":
            from google import genai
            for m in genai.Client().models.list():
                if "generateContent" in (m.supported_actions or []):
                    print(m.name, "|", m.display_name)
        else:
            import ollama
            for m in ollama.Client().list().models:
                print(m.model, m.digest[:12], m.size)


if __name__ == "__main__":
    main()
