"""Hybrid retrieval: BM25 + dense embeddings, fused with RRF, re-ranked, priority-aware.

Retrieval depends only on (library build, query set, retrieval config), never on the report,
so it is computed once and cached under a content hash. Every candidate's scores at every
stage are kept, so the selection of each passage can be explained afterwards.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import yaml

from . import provenance as pv

DEFAULT_RETRIEVAL = {
    "bm25": {"k1": 1.5, "b": 0.75},
    "dense": {"backend": "sentence-transformers", "model": "BAAI/bge-large-en-v1.5",
              "query_prefix": "Represent this sentence for searching relevant passages: "},
    "fusion": {"method": "rrf", "k": 60, "pool": 30},
    # MVP default is the small MS MARCO cross-encoder (already cached, 90 MB). The planned
    # comparison candidate is BAAI/bge-reranker-v2-m3 (2.3 GB), set per experiment via overrides.
    "rerank": {"model": "cross-encoder/ms-marco-MiniLM-L-6-v2", "top_n": 10, "max_length": 512},
    "selection": {"per_query": 3, "priority_policy": "priority_first"},
    "passage_fields": ["chunk_id", "source", "text"],
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def load_query_set(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _merge(base: dict, override: dict | None) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def _hf_revision(model_name: str) -> str | None:
    try:
        from huggingface_hub import snapshot_download
        return Path(snapshot_download(model_name, local_files_only=True)).name
    except Exception:
        return None


# ── dense embeddings (cached per library build + model) ──────────────────────

class DenseEncoder:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.backend = cfg["backend"]
        if self.backend == "sentence-transformers":
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(cfg["model"], device="cpu")
            self.revision = _hf_revision(cfg["model"])
        elif self.backend == "ollama":
            import ollama
            self.client = ollama.Client()
            self.revision = next((m.digest for m in self.client.list().models
                                  if m.model.split(":")[0] == cfg["model"].split(":")[0]), None)
        else:
            raise ValueError(f"unknown dense backend {self.backend!r}")

    def encode(self, texts: list[str], is_query: bool) -> np.ndarray:
        prefix = self.cfg.get("query_prefix") if is_query else self.cfg.get("document_prefix")
        if prefix:
            texts = [prefix + t for t in texts]
        if self.backend == "sentence-transformers":
            v = self.model.encode(texts, batch_size=16, normalize_embeddings=True, show_progress_bar=False)
        else:
            v = np.array(self.client.embed(model=self.cfg["model"], input=texts).embeddings, dtype="float32")
            v /= np.linalg.norm(v, axis=1, keepdims=True)
        return np.asarray(v, dtype="float32")


def _chunk_embeddings(encoder: DenseEncoder, chunks: list[dict], build_id: str, cache_root: Path) -> np.ndarray:
    """Embeddings keyed by the SHA-256 of each chunk's text: unchanged text is never re-embedded,
    whatever build it belongs to; changed text is always re-embedded."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{encoder.backend}_{encoder.cfg['model']}")
    path = cache_root / safe / "by_text_sha256.npz"
    cache: dict[str, np.ndarray] = {}
    if path.exists():
        data = np.load(path, allow_pickle=False)
        cache = dict(zip(data["shas"].tolist(), data["vectors"]))
    shas = [c["text_sha256"] for c in chunks]
    missing = [i for i, s in enumerate(shas) if s not in cache]
    if missing:
        new = encoder.encode([chunks[i]["text"] for i in missing], is_query=False)
        for i, v in zip(missing, new):
            cache[shas[i]] = v
        path.parent.mkdir(parents=True, exist_ok=True)
        keys = sorted(cache)
        np.savez(path, shas=np.array(keys), vectors=np.stack([cache[k] for k in keys]))
    return np.stack([cache[s] for s in shas]).astype("float32")


# ── retrieval run ─────────────────────────────────────────────────────────────

def retrieval_id_for(build_id: str, query_set: dict, cfg: dict) -> str:
    code = pv.sha256_file(Path(__file__))
    return "ret-" + pv.sha256_json({"build": build_id, "queries": query_set, "cfg": cfg, "code": code})[:12]


def run_retrieval(chunks: list[dict], build_id: str, query_set: dict, cfg_override: dict | None,
                  cache_root: str | Path, force: bool = False) -> dict:
    cfg = _merge(DEFAULT_RETRIEVAL, cfg_override)
    rid = retrieval_id_for(build_id, query_set, cfg)
    cache_root = Path(cache_root)
    out_path = cache_root / "retrieval" / f"{rid}.json"
    if out_path.exists() and not force:
        return pv.read_json(out_path)

    from rank_bm25 import BM25Okapi

    by_id = {c["chunk_id"]: c for c in chunks}
    ids = [c["chunk_id"] for c in chunks]
    bm25 = BM25Okapi([tokenize(c["text"]) for c in chunks], k1=cfg["bm25"]["k1"], b=cfg["bm25"]["b"])

    encoder = DenseEncoder(cfg["dense"]) if cfg.get("dense") else None
    doc_vecs = _chunk_embeddings(encoder, chunks, build_id, cache_root / "embeddings") if encoder else None

    reranker, rerank_rev = None, None
    if cfg.get("rerank"):
        from sentence_transformers import CrossEncoder
        reranker = CrossEncoder(cfg["rerank"]["model"], device="cpu", max_length=cfg["rerank"]["max_length"])
        rerank_rev = _hf_revision(cfg["rerank"]["model"])

    pool, k_rrf = cfg["fusion"]["pool"], cfg["fusion"]["k"]
    per_query, passages_order = [], []
    for q in query_set["queries"]:
        bm = bm25.get_scores(tokenize(q["text"]))
        bm_rank = [ids[i] for i in np.argsort(-bm, kind="stable")[:pool]]
        lists = [bm_rank]
        dn_scores = {}
        if encoder is not None:
            qv = encoder.encode([q["text"]], is_query=True)[0]
            sims = doc_vecs @ qv
            dn_rank = [ids[i] for i in np.argsort(-sims, kind="stable")[:pool]]
            dn_scores = {ids[i]: float(sims[i]) for i in range(len(ids))}
            lists.append(dn_rank)
        fused = {}
        for lst in lists:
            for r, cid in enumerate(lst, start=1):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (k_rrf + r)
        fused_order = sorted(fused, key=lambda c: (-fused[c], c))

        cands = []
        for cid in fused_order:
            i = ids.index(cid)
            cands.append({
                "chunk_id": cid, "priority": by_id[cid]["priority"], "rrf_score": round(fused[cid], 6),
                "bm25_rank": bm_rank.index(cid) + 1 if cid in bm_rank else None, "bm25_score": round(float(bm[i]), 4),
                "dense_rank": lists[1].index(cid) + 1 if encoder is not None and cid in lists[1] else None,
                "dense_score": round(dn_scores[cid], 4) if cid in dn_scores else None,
            })
        if reranker is not None:
            scores = reranker.predict([(q["text"], by_id[c["chunk_id"]]["text"]) for c in cands],
                                      show_progress_bar=False)
            for c, s in zip(cands, scores):
                c["rerank_score"] = round(float(s), 5)
            cands.sort(key=lambda c: (-c["rerank_score"], c["chunk_id"]))
        for r, c in enumerate(cands, start=1):
            c["final_rank"] = r

        sel = cfg["selection"]
        policy = sel["priority_policy"]
        if policy == "priority_first":
            # Among the top_n most relevant candidates, higher-priority sources go first.
            top_n = (cfg.get("rerank") or {}).get("top_n", sel["per_query"])
            shortlist = sorted(cands[:top_n], key=lambda c: (c["priority"], c["final_rank"]))
        elif policy == "none":
            shortlist = list(cands)
        else:
            raise ValueError(f"unknown priority_policy {policy!r}")
        chosen = [c["chunk_id"] for c in shortlist[:sel["per_query"]]]
        per_query.append({"query_id": q["id"], "text": q["text"], "selected": chosen, "candidates": cands})
        for cid in chosen:
            if cid not in passages_order:
                passages_order.append(cid)

    fields = cfg["passage_fields"]
    passages = [{f: by_id[cid][f] for f in fields} for cid in passages_order]
    result = {
        "retrieval_id": rid,
        "created_at": pv.utc_now(),
        "library_build_id": build_id,
        "query_set_id": query_set.get("query_set_id"),
        "query_set_sha256": pv.sha256_json(query_set),
        "config": cfg,
        "model_revisions": {"dense": getattr(encoder, "revision", None), "rerank": rerank_rev},
        "per_query": per_query,
        "passages": passages,
        "passages_sha256": pv.sha256_json(passages),
        "passage_provenance": [{k: by_id[cid][k] for k in (
            "chunk_id", "guideline_id", "priority", "citation", "doi", "compiled_page_start",
            "compiled_page_end", "original_page_start", "original_page_end", "section_hint",
            "text_sha256")} for cid in passages_order],
        "code": {"retrieval_py_sha256": pv.sha256_file(Path(__file__))},
    }
    pv.write_json(out_path, result)
    return result
