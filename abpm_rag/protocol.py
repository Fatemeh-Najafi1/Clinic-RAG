"""Assemble the exact prompt and schemas for a run from a versioned protocol directory.

Nothing here is written by hand at run time: the system prompt, few-shot block, user message
template, schemas and calculator all come from files under protocol/<version>/, and their
hashes go into the run manifest.
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import provenance as pv

PLACEHOLDER_RE = re.compile(r"\{\{[A-Z0-9_\- ]+\}\}")


class ProtocolError(RuntimeError):
    pass


class Protocol:
    def __init__(self, version_dir: str | Path, *, research_mode: bool, cutoffs: dict, few_shot: str):
        self.dir = pv.REPO_ROOT / version_dir if not Path(version_dir).is_absolute() else Path(version_dir)
        if not self.dir.is_dir():
            raise ProtocolError(f"protocol directory not found: {self.dir}")
        self.version = self.dir.name
        self.research_mode = research_mode
        self.cutoffs = cutoffs
        self.few_shot_mode = few_shot

        self.protocol_schema = pv.read_json(self.dir / "output_schema.json")
        self.few_shot_block, self.few_shot_report_codes = self._few_shot()
        self.system_prompt = self._system_prompt()
        self.output_schema = self._output_schema()
        self.user_template = self._user_template()

    # ── files ────────────────────────────────────────────────────────────────
    def file(self, name: str) -> Path:
        p = self.dir / name
        if not p.exists():
            raise ProtocolError(f"{self.version}: missing {name}")
        return p

    def files_used(self) -> list[dict]:
        names = ["system_prompt_EN.md", "output_schema.json", "reference_calculator.py"]
        if self.few_shot_mode == "synthetic_template":
            names.append("few_shot_template.md")
        if self.research_mode:
            names += ["research_mode_addendum.md", "research_mode_schema_extension.json"]
        names.append(self._user_message_source().name)
        return [pv.file_record(self.dir / n) for n in names]

    # ── prompt parts ─────────────────────────────────────────────────────────
    def _few_shot(self) -> tuple[str, list[str]]:
        if self.few_shot_mode == "none":
            return "", []
        if self.few_shot_mode == "synthetic_template":
            text = self.file("few_shot_template.md").read_text(encoding="utf-8")
            text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
            start = text.index("## 9. Worked examples")
            end = text.index("### Example FS-01")       # unfilled real-example placeholders
            block = text[start:end].strip()
        elif self.few_shot_mode.startswith("file:"):
            block = (pv.REPO_ROOT / self.few_shot_mode[5:]).read_text(encoding="utf-8").strip()
        else:
            raise ProtocolError(f"unknown few_shot mode {self.few_shot_mode!r}")
        codes = re.findall(r'"report_code"\s*:\s*"([^"]+)"', block)
        return block, sorted(set(codes))

    def _system_prompt(self) -> str:
        text = self.file("system_prompt_EN.md").read_text(encoding="utf-8")
        text = re.sub(r"<!--.*?-->\n?", "", text, flags=re.S)  # notes for humans, not the model
        for key in ("BPV_CUTOFF", "SURGE_CUTOFF"):
            if self.cutoffs.get(key.lower().replace("_cutoff", "")) is None:
                raise ProtocolError(f"cutoff {key} not set in experiment config")
        text = (text.replace("{{BPV_CUTOFF}}", str(self.cutoffs["bpv"]))
                    .replace("{{SURGE_CUTOFF}}", str(self.cutoffs["surge"]))
                    .replace("{{FEW_SHOT_EXAMPLES}}", self.few_shot_block))
        if self.research_mode:
            text = text.rstrip() + "\n\n" + self.file("research_mode_addendum.md").read_text(encoding="utf-8")
        left = PLACEHOLDER_RE.findall(text)
        if left:
            raise ProtocolError(f"unfilled placeholders in system prompt: {sorted(set(left))}")
        return text.rstrip() + "\n"

    def _output_schema(self) -> dict:
        schema = copy.deepcopy(self.protocol_schema)
        if not self.research_mode:
            return schema
        ext = pv.read_json(self.file("research_mode_schema_extension.json"))
        schema["properties"]["item_rationales"] = {
            "type": "object", "additionalProperties": False, "required": ext["item_keys"],
            "properties": {k: copy.deepcopy(ext["rationale"]) for k in ext["item_keys"]},
        }
        schema["required"] = schema["required"] + ["item_rationales"]
        schema["$id"] = schema.get("$id", "") + "+research"
        return schema

    def _user_message_source(self) -> Path:
        for name in ("user_message_and_retrieval.md",):
            p = self.dir / name
            if p.exists():
                return p
        return pv.REPO_ROOT / "protocol" / "v1.0" / "user_message_and_retrieval.md"

    def _user_template(self) -> str:
        text = self._user_message_source().read_text(encoding="utf-8")
        sec = text[text.index("## B."):]
        block = re.search(r"```\n(.*?)```", sec, flags=re.S).group(1)
        block = re.sub(r"\{\{INPUT JSON[^}]*\}\}", "{{REPORT_JSON}}", block)
        block = re.sub(r"<retrieved_passages>\n.*?\n</retrieved_passages>",
                       "<retrieved_passages>\n{{PASSAGES_JSON}}\n</retrieved_passages>", block, flags=re.S)
        return block

    def user_message(self, report: dict, passages: list[dict]) -> str:
        return (self.user_template
                .replace("{{REPORT_JSON}}", json.dumps(report, ensure_ascii=False))
                .replace("{{PASSAGES_JSON}}", json.dumps(passages, ensure_ascii=False, indent=1)))

    # ── reference answers ────────────────────────────────────────────────────
    def reference_output(self, report: dict) -> dict:
        """Run the protocol's own reference calculator (unmodified) on one report."""
        calc = self.file("reference_calculator.py")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(calc), str(path), "--bpv-cutoff", str(self.cutoffs["bpv"]),
                 "--surge-cutoff", str(self.cutoffs["surge"])],
                capture_output=True, text=True, encoding="utf-8", env={**_env(), "PYTHONIOENCODING": "utf-8"})
        if proc.returncode != 0:
            raise ProtocolError(f"reference calculator failed: {proc.stderr[-2000:]}")
        return json.loads(proc.stdout)

    def fingerprint(self) -> dict:
        return {
            "version": self.version,
            "research_mode": self.research_mode,
            "few_shot": self.few_shot_mode,
            "few_shot_report_codes": self.few_shot_report_codes,
            "cutoffs": self.cutoffs,
            "system_prompt_sha256": pv.sha256_text(self.system_prompt),
            "output_schema_sha256": pv.sha256_json(self.output_schema),
            "protocol_schema_sha256": pv.sha256_json(self.protocol_schema),
            "user_template_sha256": pv.sha256_text(self.user_template),
            "files": self.files_used(),
        }


def _env() -> dict:
    import os
    return dict(os.environ)


# ── provider schema ───────────────────────────────────────────────────────────

_UNSUPPORTED = {"$schema", "$id", "title", "minLength", "maxLength", "minItems", "maxItems",
                "uniqueItems", "pattern", "minimum", "maximum", "exclusiveMinimum",
                "exclusiveMaximum", "multipleOf", "description"}


def portable_schema(schema: dict) -> dict:
    """A schema every structured-output backend accepts.

    $refs are inlined, ["x","null"] type lists become anyOf, and constraints that providers
    reject (lengths, patterns, array sizes) are dropped. The dropped constraints are still
    enforced, because every answer is validated afterwards against the full original schema.
    """
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, list):
            return [walk(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            name = node["$ref"].split("/")[-1]
            return walk(copy.deepcopy(defs[name]))
        out = {}
        for k, v in node.items():
            if k == "properties":  # keys here are field names, not schema keywords
                out[k] = {name: walk(sub) for name, sub in v.items()}
            elif k in _UNSUPPORTED or k == "$defs":
                continue
            else:
                out[k] = walk(v)
        if isinstance(out.get("type"), list):
            types = out.pop("type")
            rest = {k: out.pop(k) for k in list(out) if k in ("enum",)}
            variants = []
            for t in types:
                variants.append({"type": t, **({} if t == "null" else rest)})
            out["anyOf"] = variants
        return out

    return walk(schema)
