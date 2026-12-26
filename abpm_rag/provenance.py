"""Hashing, git state and environment capture: everything a run needs to be reproducible."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Packages whose versions can change results; recorded in every manifest.
TRACKED_PACKAGES = [
    "anthropic", "google-genai", "ollama", "sentence-transformers", "transformers", "torch",
    "faiss-cpu", "rank-bm25", "pymupdf", "tiktoken", "jsonschema", "pyyaml", "numpy",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def canonical_json(obj) -> str:
    """Stable serialisation, so equal content always hashes equally."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_json(obj) -> str:
    return sha256_text(canonical_json(obj))


def git_state() -> dict:
    def run(*args):
        try:
            return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True,
                                  text=True, timeout=10).stdout.strip()
        except Exception:
            return ""
    commit = run("rev-parse", "HEAD")
    dirty = bool(run("status", "--porcelain", "--untracked-files=no"))
    return {"commit": commit or None, "dirty": dirty if commit else None,
            "branch": run("rev-parse", "--abbrev-ref", "HEAD") or None}


def code_fingerprint() -> dict:
    """Hash of every source file in the package: identifies the exact code even with no commit."""
    files = sorted((REPO_ROOT / "abpm_rag").rglob("*.py"))
    per_file = {str(p.relative_to(REPO_ROOT)).replace("\\", "/"): sha256_file(p) for p in files}
    return {"package_sha256": sha256_json(per_file), "files": per_file}


def environment() -> dict:
    versions = {}
    for name in TRACKED_PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return {"python": sys.version.split()[0], "platform": platform.platform(),
            "executable": sys.executable, "packages": versions}


def file_record(path: str | Path, **extra) -> dict:
    p = Path(path)
    rel = p.resolve()
    try:
        rel = rel.relative_to(REPO_ROOT)
    except ValueError:
        pass
    return {"path": str(rel).replace("\\", "/"), "sha256": sha256_file(p),
            "bytes": p.stat().st_size, **extra}


def write_json(path: str | Path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def read_json(path: str | Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def append_jsonl(path: str | Path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def read_jsonl(path: str | Path) -> list:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
