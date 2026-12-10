"""Past fixes: closed work orders as a vector store, plus asset history.

Each closed order becomes one Document. The text is what search compares
against (machine, symptom, cause, fix); IDs go in metadata so results can be
traced back to mill.sqlite.

Scores are cosine similarity from InMemoryVectorStore: higher is better, 1.0
is identical text.
"""

import os
from contextlib import closing

from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore

from triage import db

EMBEDDINGS_MODEL = "text-embedding-3-small"  # Anthropic has no embeddings model

_store: InMemoryVectorStore | None = None


def get_embeddings():
    from langchain_openai import OpenAIEmbeddings

    load_dotenv()
    return OpenAIEmbeddings(model=os.environ.get("EMBEDDINGS_MODEL", EMBEDDINGS_MODEL))


def closed_orders() -> list[dict]:
    with closing(db.connect()) as conn:
        rows = conn.execute(
            """SELECT w.wo_id, w.asset_id, a.name AS asset_name, a.mill, w.priority,
                      w.symptom, w.root_cause, w.fix, w.hours, w.crew_id, w.closed_at
               FROM work_orders w JOIN assets a USING (asset_id)
               WHERE w.status = 'closed' ORDER BY w.closed_at DESC"""
        ).fetchall()
        parts = conn.execute("SELECT wo_id, part_id, qty FROM work_order_parts").fetchall()
    by_wo = {}
    for p in parts:
        by_wo.setdefault(p["wo_id"], []).append({"part_id": p["part_id"], "qty": p["qty"]})
    return [dict(r) | {"parts": by_wo.get(r["wo_id"], [])} for r in rows]


def fix_document(wo: dict) -> Document:
    text = (f"{wo['asset_name']}: {wo['symptom']}. "
            f"Cause: {wo['root_cause']}. Fix: {wo['fix']}")
    return Document(id=wo["wo_id"], page_content=text, metadata=wo)


def build_store(embeddings=None) -> InMemoryVectorStore:
    """Embed every closed work order. Call again after the database changes."""
    global _store
    _store = InMemoryVectorStore(embeddings or get_embeddings())
    _store.add_documents([fix_document(wo) for wo in closed_orders()])
    return _store


def add_fix(wo_id: str) -> None:
    """Add one newly closed order to the store, so the next search can find it."""
    if _store is None:
        return  # the store is built from the database on first use, so it will be included
    wo = next(w for w in closed_orders() if w["wo_id"] == wo_id)
    _store.add_documents([fix_document(wo)])


def get_store() -> InMemoryVectorStore:
    return _store or build_store()


def search(query: str, mill: str | None = None, k: int = 3) -> list[dict]:
    """Top k past fixes, short fields only, best first."""
    flt = (lambda d: d.metadata["mill"] == mill) if mill else None
    hits = get_store().similarity_search_with_score(query, k=k, filter=flt)
    return [
        {"wo_id": d.metadata["wo_id"], "asset_id": d.metadata["asset_id"], "symptom": d.metadata["symptom"],
         "cause": d.metadata["root_cause"], "fix": d.metadata["fix"], "parts": d.metadata["parts"],
         "score": round(score, 3)}
        for d, score in hits
    ]


def score_against(query: str, wo_id: str) -> float | None:
    """Cosine similarity between a query and one past fix, or None if unknown."""
    import numpy as np

    store = get_store()
    doc = store.store.get(wo_id)
    if doc is None:
        return None
    q = np.array(store.embeddings.embed_query(query))
    v = np.array(doc["vector"])
    return round(float(q @ v / (np.linalg.norm(q) * np.linalg.norm(v))), 3)


def asset_history(asset_id: str, n: int = 10) -> list[dict]:
    """Last n closed work orders on one machine, newest first."""
    with closing(db.connect()) as conn:
        rows = conn.execute(
            """SELECT wo_id, closed_at, priority, symptom, root_cause AS cause, fix
               FROM work_orders WHERE asset_id = ? AND status = 'closed'
               ORDER BY closed_at DESC LIMIT ?""",
            (asset_id.strip().upper(), n),
        ).fetchall()
    return [dict(r) for r in rows]
