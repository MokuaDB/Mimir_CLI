"""
Semantic memory — local vector retrieval via Qdrant on-disk + fastembed.
Replaces the subprocess call to engram in context.py with identical output format.
"""
from __future__ import annotations

import uuid
import threading
from dataclasses import dataclass
from pathlib import Path

from .config import cfg

# ──────────────────────────────────────────────────────────
# NAMESPACE UUID5 determinista
# ──────────────────────────────────────────────────────────

_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "mimir://chunks")

# ──────────────────────────────────────────────────────────
# DEPENDENCIAS OPCIONALES
# ──────────────────────────────────────────────────────────

import warnings

try:
    from qdrant_client import QdrantClient as _QdrantClient
    from qdrant_client import models as _qm
    _QDRANT_OK = True
except ImportError:
    _QDRANT_OK = False
    _QdrantClient = None  # type: ignore
    _qm = None            # type: ignore
    warnings.warn(
        "qdrant-client no instalado — memoria semántica deshabilitada. "
        "pip install qdrant-client",
        UserWarning,
        stacklevel=1,
    )

try:
    from fastembed import TextEmbedding as _TextEmbedding
    _FASTEMBED_OK = True
except ImportError:
    _FASTEMBED_OK = False
    _TextEmbedding = None  # type: ignore
    warnings.warn(
        "fastembed no instalado — memoria semántica deshabilitada. "
        "pip install fastembed",
        UserWarning,
        stacklevel=1,
    )


# ──────────────────────────────────────────────────────────
# DATACLASS
# ──────────────────────────────────────────────────────────

@dataclass
class Chunk:
    text: str
    section: str
    chunk_idx: int
    source: str


# ──────────────────────────────────────────────────────────
# PUBLIC API
# ──────────────────────────────────────────────────────────

def resolve_project_name() -> str:
    """cfg.project_id si existe; basename de cfg.state_dir como fallback."""
    return cfg.project_id or cfg.state_dir.name


def get_qdrant_client() -> _QdrantClient | None:
    """
    Cliente on-disk en cfg.state_dir / "qdrant".
    Retorna None silenciosamente si qdrant_client no está instalado.
    """
    if not _QDRANT_OK:
        return None
    path = cfg.state_dir / "qdrant"
    path.mkdir(parents=True, exist_ok=True)
    return _QdrantClient(path=str(path))


def chunk_state_note(path: Path) -> list[Chunk]:
    """
    Divide Estado_Actual.md en chunks por sección H2.
    Salta secciones vacías. No requiere Qdrant ni fastembed.
    """
    if not path.exists():
        return []

    lines = path.read_text().splitlines()
    chunks: list[Chunk] = []
    current_header: str = ""
    current_body: list[str] = []
    idx = 0

    for line in lines:
        if line.startswith("## "):
            if current_header and current_body:
                body_text = "\n".join(current_body).strip()
                if body_text:
                    chunks.append(Chunk(
                        text=f"{current_header}\n{body_text}",
                        section=current_header,
                        chunk_idx=idx,
                        source=str(path),
                    ))
                    idx += 1
            current_header = line.strip()
            current_body = []
        elif current_header:
            current_body.append(line)

    if current_header and current_body:
        body_text = "\n".join(current_body).strip()
        if body_text:
            chunks.append(Chunk(
                text=f"{current_header}\n{body_text}",
                section=current_header,
                chunk_idx=idx,
                source=str(path),
            ))

    return chunks


def index_state_note(path: Path) -> None:
    """
    Upsert idempotente de todos los chunks en Qdrant.
    IDs deterministas (uuid5) → re-indexar es seguro.
    Comprueba mtime antes de actuar: si el archivo no cambió desde
    el último índice, retorna sin tocar Qdrant (~0 ms overhead).
    No-op silencioso si deps no disponibles.
    """
    if not (_QDRANT_OK and _FASTEMBED_OK):
        return
    if not path.exists():
        return

    sidecar = cfg.state_dir / "qdrant" / ".state_mtime"
    if not _mtime_changed(path, sidecar):
        return

    chunks = chunk_state_note(path)
    if not chunks:
        return

    client = get_qdrant_client()
    if client is None:
        return

    collection = _collection_name()
    _ensure_collection(client, collection)

    embedding = _get_embedder()
    texts = [c.text for c in chunks]
    vectors = list(embedding.embed(texts))

    points = [
        _qm.PointStruct(
            id=str(uuid.uuid5(_NAMESPACE, c.text)),
            vector=vec.tolist(),
            payload={
                "text": c.text,
                "section": c.section,
                "chunk_idx": c.chunk_idx,
                "source": c.source,
            },
        )
        for c, vec in zip(chunks, vectors)
    ]

    client.upsert(collection_name=collection, points=points)
    _record_mtime(path, sidecar)


def semantic_search(query: str, limit: int = 5) -> str:
    """
    Busca chunks relevantes. Retorna "" si deps no disponibles o colección vacía.
    """
    if not (_QDRANT_OK and _FASTEMBED_OK):
        return ""
    if not query.strip():
        return ""

    client = get_qdrant_client()
    if client is None:
        return ""

    collection = _collection_name()
    if not client.collection_exists(collection):
        return ""

    embedding = _get_embedder()
    query_vec = list(embedding.embed([query]))[0].tolist()

    response = client.query_points(
        collection_name=collection,
        query=query_vec,
        limit=limit,
    )
    results = response.points

    if not results:
        return ""

    parts: list[str] = []
    for r in results:
        payload = r.payload or {}
        section = payload.get("section", "(sin sección)")
        text = payload.get("text", "")
        parts.append(f"{section}\n{text}")

    return "\n\n---\n\n".join(parts)


# ──────────────────────────────────────────────────────────
# INTERNALS
# ──────────────────────────────────────────────────────────

def _collection_name() -> str:
    return f"mimir_{resolve_project_name()}"


_embedder: _TextEmbedding | None = None
_embedder_lock = threading.Lock()


def _get_embedder() -> _TextEmbedding:
    global _embedder
    if _embedder is None:
        with _embedder_lock:
            # Double-checked locking: re-test inside the lock in case another
            # thread initialized it while we were waiting.
            if _embedder is None:
                _embedder = _TextEmbedding(model_name=cfg.embedding_model)
    return _embedder


def _ensure_collection(client: _QdrantClient, collection: str) -> None:
    if client.collection_exists(collection):
        return
    vec = list(_get_embedder().embed(["_"]))[0]
    client.create_collection(
        collection_name=collection,
        vectors_config=_qm.VectorParams(
            size=len(vec),
            distance=_qm.Distance.COSINE,
        ),
    )


def _mtime_changed(path: Path, sidecar: Path) -> bool:
    current = path.stat().st_mtime_ns
    if not sidecar.exists():
        return True
    return int(sidecar.read_text()) != current


def _record_mtime(path: Path, sidecar: Path) -> None:
    sidecar.write_text(str(path.stat().st_mtime_ns))
