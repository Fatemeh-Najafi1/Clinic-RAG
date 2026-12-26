"""Build the guideline library: PDF pages -> cleaned text -> traceable chunks.

Every chunk carries the guideline it came from, its priority, the compiled-PDF pages, the
original publication pages, the nearest section heading, and character offsets into the
cleaned document text (saved alongside), so any citation can be traced back to the source.

A build is identified by a hash of everything that determines its output (registry entry,
source file hash, chunking settings, this file's code). Re-running with the same inputs
gives the same build id and the same chunk ids.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import provenance as pv

DEFAULT_CHUNKING = {"tokenizer": "tiktoken:cl100k_base", "chunk_tokens": 512, "overlap_tokens": 64,
                    "boundary": "word"}

# A short line that looks like a numbered section heading ("7.2  Recording ...") or a
# capitalised heading ("SECTION 5: HOME BP MONITORING").
_HEADING_RE = re.compile(r"^(\d+(\.\d+){0,3}\.?\s{1,3}[A-Z][^\n]{2,100}|SECTION \d+[^\n]{0,100}|[A-Z][A-Z \-:,()/&]{6,90})$")


def load_registry(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ── PDF extraction ────────────────────────────────────────────────────────────

def _ordered_blocks(page) -> list[str]:
    """Text blocks in reading order, handling two-column layouts.

    Blocks are classified as left column, right column, or full width. The page is cut into
    vertical bands at each full-width block; inside a band the left column is read before
    the right column.
    """
    mid = page.rect.width / 2
    tol = 12
    blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
    left, right, full = [], [], []
    for b in blocks:
        x0, y0, x1, y1 = b[:4]
        if x1 <= mid + tol:
            left.append(b)
        elif x0 >= mid - tol:
            right.append(b)
        else:
            full.append(b)
    if not left or not right:  # single-column page
        return [b[4] for b in sorted(blocks, key=lambda b: (b[1], b[0]))]
    out = []
    cuts = sorted(full, key=lambda b: b[1])
    edges = [float("-inf")] + [b[1] for b in cuts] + [float("inf")]
    for i in range(len(edges) - 1):
        lo, hi = edges[i], edges[i + 1]
        if i > 0:
            out.append(cuts[i - 1][4])
        band = lambda col: sorted((b for b in col if lo <= b[1] < hi), key=lambda b: b[1])
        out += [b[4] for b in band(left)] + [b[4] for b in band(right)]
    return out


def _clean_block(text: str, drop: list[re.Pattern]) -> str:
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not any(p.match(ln) for p in drop)]
    joined = ""
    for ln in lines:
        if not joined:
            joined = ln
        elif joined.endswith("-") and ln[:1].islower():
            joined = joined[:-1] + ln          # de-hyphenate a word broken across lines
        else:
            joined += " " + ln
    return re.sub(r"[ \t   ]+", " ", joined).strip()


def extract_guideline(doc, entry: dict, common_drop: list[str]) -> tuple[str, list[dict], list[tuple[int, str]]]:
    """Return (document text, page spans, headings) for one guideline."""
    drop = [re.compile(p) for p in common_drop + entry.get("drop_line_patterns", [])]
    end_marker = re.compile(entry["end_marker"]) if entry.get("end_marker") else None
    first, last = entry["compiled_pages"]
    text, pages, headings = "", [], []
    for pno in range(first, last + 1):
        blocks = _ordered_blocks(doc[pno - 1])
        start = len(text)
        stop = False
        for raw in blocks:
            if end_marker and pno == last and any(end_marker.match(l.strip()) for l in raw.splitlines()):
                kept = []
                for l in raw.splitlines():
                    if end_marker.match(l.strip()):
                        break
                    kept.append(l)
                raw, stop = "\n".join(kept), True
            block = _clean_block(raw, drop)
            if block:
                if len(block) <= 110 and _HEADING_RE.match(block):
                    headings.append((len(text), block))
                text += block + "\n\n"
            if stop:
                break
        pages.append({"compiled_page": pno, "char_start": start, "char_end": len(text)})
    return text, pages, headings


# ── page mapping ──────────────────────────────────────────────────────────────

def original_page(entry: dict, compiled: int) -> dict:
    pm = entry.get("page_map") or {}
    if pm.get("type") == "offset":
        return {"journal_page": pm["original_start"] + (compiled - pm["compiled_start"])}
    if pm.get("type") == "explicit":
        pdf_page = pm["original_pdf_page"].get(compiled)
        jp = pdf_page + pm["journal_page_offset"] if pdf_page is not None else None
        return {"original_pdf_page": pdf_page, "journal_page": jp}
    return {}


# ── chunking ──────────────────────────────────────────────────────────────────

def _tokenizer(name: str):
    kind, _, model = name.partition(":")
    if kind != "tiktoken":
        raise ValueError(f"unsupported tokenizer {name!r}")
    import tiktoken
    return tiktoken.get_encoding(model)


def chunk_text(text: str, enc, chunk_tokens: int, overlap_tokens: int) -> list[tuple[int, int]]:
    """Greedy token windows on word boundaries. Returns (char_start, char_end) spans.

    Words are never split. Each window holds at most `chunk_tokens` tokens (counted per word),
    and the next window starts so that roughly `overlap_tokens` tokens are shared.
    """
    words = [(m.start(), m.end()) for m in re.finditer(r"\S+\s*", text)]
    # In running text most words are tokenised together with their leading space.
    counts = [len(enc.encode(" " + text[s:e].strip())) for s, e in words]
    spans, i = [], 0
    while i < len(words):
        total, j = 0, i
        while j < len(words) and (total + counts[j] <= chunk_tokens or j == i):
            total += counts[j]
            j += 1
        # The per-word count is an estimate: shrink until the real token count fits.
        while j > i + 1 and len(enc.encode(text[words[i][0]:words[j - 1][1]].strip())) > chunk_tokens:
            j -= 1
        spans.append((words[i][0], words[j - 1][1]))
        if j >= len(words):
            break
        back, k = 0, j
        while k > i + 1 and back + counts[k - 1] <= overlap_tokens:
            back += counts[k - 1]
            k -= 1
        i = k
    return spans


# ── build ─────────────────────────────────────────────────────────────────────

def build_id_for(registry: dict, chunking: dict) -> str:
    library_code = pv.sha256_file(Path(__file__))
    active = [g for g in registry["guidelines"] if g["status"] == "active"]
    key = {"registry": {"common": registry.get("common_drop_line_patterns", []), "guidelines": active,
                        "sources": {k: v["sha256"] for k, v in registry["sources"].items()}},
           "chunking": chunking, "library_code": library_code}
    return "lib-" + pv.sha256_json(key)[:12]


def build_library(registry_path: str | Path, out_root: str | Path, chunking: dict | None = None,
                  force: bool = False) -> Path:
    try:
        import pymupdf as fitz  # PyMuPDF >= 1.24 name
    except ImportError:  # older installs only expose the deprecated alias
        import fitz

    chunking = {**DEFAULT_CHUNKING, **(chunking or {})}
    registry = load_registry(registry_path)
    build_id = build_id_for(registry, chunking)
    out = Path(out_root) / build_id
    if (out / "manifest.json").exists() and not force:
        return out

    for key, src in registry["sources"].items():
        actual = pv.sha256_file(pv.REPO_ROOT / src["path"])
        if actual != src["sha256"]:
            raise RuntimeError(f"source {key!r} sha256 mismatch: registry {src['sha256']}, file {actual}")

    enc = _tokenizer(chunking["tokenizer"])
    docs = {k: fitz.open(pv.REPO_ROOT / v["path"]) for k, v in registry["sources"].items()}
    (out / "doc_texts").mkdir(parents=True, exist_ok=True)

    chunks, per_doc, skipped = [], [], []
    for entry in registry["guidelines"]:
        if entry["status"] != "active":
            skipped.append({"id": entry["id"], "status": entry["status"], "note": entry.get("status_note")})
            continue
        text, pages, headings = extract_guideline(docs[entry["source"]], entry,
                                                  registry.get("common_drop_line_patterns", []))
        (out / "doc_texts" / f"{entry['id']}.txt").write_text(text, encoding="utf-8")
        spans = chunk_text(text, enc, chunking["chunk_tokens"], chunking["overlap_tokens"])
        for n, (s, e) in enumerate(spans, start=1):
            body = text[s:e].strip()
            pg = [p["compiled_page"] for p in pages if p["char_start"] < e and p["char_end"] > s]
            heading = next((h for pos, h in reversed(headings) if pos <= s), None)
            c_first, c_last = (pg[0], pg[-1]) if pg else (None, None)
            chunks.append({
                "chunk_id": f"{entry['id']}-c{n:04d}",
                "guideline_id": entry["id"],
                "source": entry["id"],
                "priority": entry["priority"],
                "citation": entry["citation"],
                "doi": entry.get("doi"),
                "compiled_page_start": c_first, "compiled_page_end": c_last,
                "original_page_start": original_page(entry, c_first) if c_first else None,
                "original_page_end": original_page(entry, c_last) if c_last else None,
                "section_hint": heading,
                "char_start": s, "char_end": e,
                "n_tokens": len(enc.encode(body)),
                "text_sha256": pv.sha256_text(body),
                "text": body,
            })
        per_doc.append({"id": entry["id"], "priority": entry["priority"], "chunks": len(spans),
                        "characters": len(text), "compiled_pages": entry["compiled_pages"],
                        "doc_text_sha256": pv.sha256_text(text)})

    with open(out / "chunks.jsonl", "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(pv.canonical_json(c) + "\n")

    pv.write_json(out / "manifest.json", {
        "build_id": build_id,
        "library_version": registry.get("library_version"),
        "created_at": pv.utc_now(),
        "registry": pv.file_record(registry_path),
        "sources": {k: pv.file_record(pv.REPO_ROOT / v["path"]) for k, v in registry["sources"].items()},
        "chunking": chunking,
        "extraction": {"engine": "pymupdf", "method": "text blocks, two-column aware reading order"},
        "guidelines": per_doc,
        "not_ingested": skipped,
        "total_chunks": len(chunks),
        "chunks_file_sha256": pv.sha256_file(out / "chunks.jsonl"),
        "code": {"library_py_sha256": pv.sha256_file(Path(__file__))},
        "git": pv.git_state(),
    })
    return out


def load_chunks(build_dir: str | Path) -> list[dict]:
    return pv.read_jsonl(Path(build_dir) / "chunks.jsonl")
