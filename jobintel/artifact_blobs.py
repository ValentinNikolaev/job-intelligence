"""Retain the exact bytes referenced by MongoDB application and submission records."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping

COLLECTION = "operational_logs"
PREFIX = "artifact-blob:"
CHUNK_SIZE = 1024 * 1024


def _key(digest: str, index: int) -> str:
    return f"{PREFIX}{digest}:{index}"


def save_artifact(store, raw: bytes) -> dict:
    digest = hashlib.sha256(raw).hexdigest()
    for index, offset in enumerate(range(0, max(1, len(raw)), CHUNK_SIZE)):
        key = _key(digest, index)
        chunk = raw[offset:offset + CHUNK_SIZE]
        existing = store.get(COLLECTION, key)
        if existing is None:
            store.put(COLLECTION, key, {"payload": {"bytes": chunk}}, expected_revision=0)
        elif existing["payload"].get("bytes") != chunk:
            raise ValueError(f"stored artifact chunk differs from its content address: {key}")
    return {"size": len(raw), "sha256": digest}


def load_artifact(documents: Mapping, digest: str, size: int) -> bytes | None:
    if type(size) is not int or size < 0 or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("invalid application artifact size or digest")
    if _key(digest, 0) not in documents:
        return None
    chunks = []
    for index, offset in enumerate(range(0, max(1, size), CHUNK_SIZE)):
        key = _key(digest, index)
        chunk = documents.get(key, {}).get("payload", {}).get("bytes")
        if not isinstance(chunk, bytes) or len(chunk) != min(size - offset, CHUNK_SIZE):
            raise ValueError(f"missing or invalid stored artifact chunk: {key}")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"stored application artifact checksum mismatch: {digest}")
    return raw
