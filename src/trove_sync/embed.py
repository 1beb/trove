"""Embedding pipeline: generate and store vector embeddings via Ollama."""

from __future__ import annotations

import sqlite3
import struct
import sys
import time

import numpy as np
import requests

DEFAULT_MODEL = "qwen3-embedding:0.6b-fp16"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
BATCH_LOG_INTERVAL = 50


def embed_text(text: str, model: str, ollama_url: str) -> list[float] | None:
    """Generate an embedding for a single text via Ollama API."""
    try:
        resp = requests.post(
            f"{ollama_url}/api/embed",
            json={"model": model, "input": text},
            timeout=120,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        embeddings = data.get("embeddings", [[]])
        return embeddings[0] if embeddings else None
    except (requests.RequestException, KeyError, IndexError):
        return None


def embedding_to_blob(embedding: list[float]) -> bytes:
    """Pack a float32 embedding list into a compact binary blob."""
    return struct.pack(f"{len(embedding)}f", *embedding)


def blob_to_embedding(blob: bytes) -> list[float]:
    """Unpack a binary blob back into a float32 list."""
    n = len(blob) // 4
    return list(struct.unpack(f"{n}f", blob))


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Compute cosine similarity between two vectors."""
    dot = np.dot(a, b)
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    if norm == 0:
        return 0.0
    return float(dot / norm)


def get_unembedded_messages(conn: sqlite3.Connection, limit: int | None = None) -> list[dict]:
    """Get messages that don't yet have embeddings."""
    sql = """
        SELECT m.id, m.content, m.session_id
        FROM messages m
        LEFT JOIN message_embeddings e ON m.id = e.message_id
        WHERE e.message_id IS NULL
          AND m.content IS NOT NULL
          AND length(m.content) > 20
        ORDER BY m.timestamp DESC
    """
    if limit:
        sql += f" LIMIT {limit}"

    rows = conn.execute(sql).fetchall()
    return [{"id": r[0], "content": r[1], "session_id": r[2]} for r in rows]


def embed_messages(
    conn: sqlite3.Connection,
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    limit: int | None = None,
    batch_size: int = 100,
) -> dict:
    """Embed unembedded messages and store in message_embeddings.

    Returns stats dict.
    """
    messages = get_unembedded_messages(conn, limit=limit)
    total = len(messages)

    if total == 0:
        return {"total": 0, "embedded": 0, "failed": 0, "seconds": 0}

    # Verify model is available
    test = embed_text("test", model, ollama_url)
    if test is None:
        return {"total": total, "embedded": 0, "failed": 0, "seconds": 0,
                "error": f"Model {model} not available at {ollama_url}"}

    embedded = 0
    failed = 0
    start = time.time()

    for i, msg in enumerate(messages):
        emb = embed_text(msg["content"], model, ollama_url)
        if emb is None:
            failed += 1
            continue

        blob = embedding_to_blob(emb)
        conn.execute(
            """INSERT OR IGNORE INTO message_embeddings
               (message_id, embedding, model, created_at)
               VALUES (?, ?, ?, ?)""",
            (msg["id"], blob, model, int(time.time())),
        )
        embedded += 1

        if (i + 1) % batch_size == 0:
            conn.commit()

        if (i + 1) % BATCH_LOG_INTERVAL == 0:
            elapsed = time.time() - start
            rate = (i + 1) / elapsed
            eta = (total - i - 1) / rate if rate > 0 else 0
            print(
                f"  [{i+1}/{total}] {embedded} embedded, {failed} failed, "
                f"{rate:.1f}/s, ETA {eta:.0f}s",
                file=sys.stderr,
            )

    conn.commit()
    elapsed = time.time() - start

    return {
        "total": total,
        "embedded": embedded,
        "failed": failed,
        "seconds": round(elapsed, 1),
        "model": model,
        "dims": len(test),
    }


def semantic_search(
    conn: sqlite3.Connection,
    query: str,
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    machine: str | None = None,
    project: str | None = None,
    role: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """Search messages by semantic similarity.

    Embeds the query, then finds nearest neighbors in the DB.
    """
    query_emb = embed_text(query, model, ollama_url)
    if query_emb is None:
        return []

    query_vec = np.array(query_emb, dtype=np.float32)

    # Fetch all embeddings with metadata
    sql = """
        SELECT e.message_id, e.embedding, m.content, m.role, m.session_id,
               m.machine, m.project, m.timestamp, m.git_branch,
               s.slug, s.message_count, s.tool_call_count, s.ended_at, s.entrypoint
        FROM message_embeddings e
        JOIN messages m ON e.message_id = m.id
        LEFT JOIN sessions s ON m.session_id = s.id
        WHERE m.content IS NOT NULL
    """
    params: list = []

    if machine:
        sql += " AND m.machine = ?"
        params.append(machine)
    if project:
        sql += " AND m.project = ?"
        params.append(project)
    if role:
        sql += " AND m.role = ?"
        params.append(role)

    rows = conn.execute(sql, params).fetchall()

    if not rows:
        return []

    # Compute similarities
    scored = []
    for row in rows:
        emb = blob_to_embedding(row[1])
        emb_vec = np.array(emb, dtype=np.float32)
        sim = cosine_similarity(query_vec, emb_vec)
        scored.append((sim, row))

    scored.sort(key=lambda x: -x[0])

    # Group by session, take top results
    sessions: dict[str, dict] = {}
    for sim, row in scored:
        sid = row[4]  # session_id
        if sid not in sessions:
            sessions[sid] = {
                "session_id": sid,
                "machine": row[5],
                "project": row[6],
                "git_branch": row[8],
                "slug": row[9],
                "message_count": row[10],
                "tool_call_count": row[11],
                "ended_at": row[12],
                "entrypoint": row[13],
                "snippets": [],
            }

        if len(sessions[sid]["snippets"]) < 5:
            content = row[2] or ""
            # Truncate for display
            snippet = content[:300] + "..." if len(content) > 300 else content
            sessions[sid]["snippets"].append({
                "role": row[3],
                "timestamp": row[7],
                "snippet": snippet,
                "similarity": round(sim, 4),
            })

        if len(sessions) >= limit:
            break

    return list(sessions.values())


def cluster_messages(
    conn: sqlite3.Connection,
    n_clusters: int = 10,
    min_cluster_size: int = 3,
) -> list[dict]:
    """Cluster embedded messages by topic using K-means.

    Returns list of cluster dicts with representative messages.
    """
    try:
        from sklearn.cluster import KMeans
    except ImportError:
        return [{"error": "scikit-learn required. Install with: pip install trove-sync[embeddings]"}]

    rows = conn.execute("""
        SELECT e.message_id, e.embedding, m.content, m.role, m.session_id,
               m.machine, m.project, m.timestamp
        FROM message_embeddings e
        JOIN messages m ON e.message_id = m.id
        WHERE m.content IS NOT NULL AND length(m.content) > 50
    """).fetchall()

    if len(rows) < n_clusters:
        return [{"error": f"Only {len(rows)} embedded messages, need at least {n_clusters}"}]

    # Build embedding matrix
    ids = []
    contents = []
    metadata = []
    vectors = []

    for row in rows:
        emb = blob_to_embedding(row[1])
        vectors.append(emb)
        ids.append(row[0])
        contents.append(row[2])
        metadata.append({
            "role": row[3],
            "session_id": row[4],
            "machine": row[5],
            "project": row[6],
            "timestamp": row[7],
        })

    X = np.array(vectors, dtype=np.float32)

    # Normalize for cosine distance
    norms = np.linalg.norm(X, axis=1, keepdims=True)
    norms[norms == 0] = 1
    X_norm = X / norms

    km = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    labels = km.fit_predict(X_norm)

    # Build cluster summaries
    clusters = []
    for c in range(n_clusters):
        mask = labels == c
        cluster_indices = np.where(mask)[0]

        if len(cluster_indices) < min_cluster_size:
            continue

        # Find messages closest to centroid
        centroid = km.cluster_centers_[c]
        dists = np.dot(X_norm[cluster_indices], centroid)
        top_indices = cluster_indices[np.argsort(-dists)[:5]]

        representative = []
        for idx in top_indices:
            content = contents[idx]
            snippet = content[:200] + "..." if len(content) > 200 else content
            representative.append({
                "message_id": ids[idx],
                "snippet": snippet,
                "role": metadata[idx]["role"],
                "project": metadata[idx]["project"],
                "machine": metadata[idx]["machine"],
            })

        # Derive topic label from most common words in cluster
        cluster_text = " ".join(contents[i][:200] for i in cluster_indices)
        words = cluster_text.lower().split()
        # Filter common words
        stopwords = {"the", "a", "an", "is", "are", "was", "were", "be", "been",
                     "have", "has", "had", "do", "does", "did", "will", "would",
                     "could", "should", "may", "might", "can", "shall", "to", "of",
                     "in", "for", "on", "with", "at", "by", "from", "as", "into",
                     "through", "during", "before", "after", "above", "below",
                     "between", "out", "off", "over", "under", "again", "further",
                     "then", "once", "that", "this", "these", "those", "it", "its",
                     "i", "you", "he", "she", "we", "they", "me", "him", "her",
                     "us", "them", "my", "your", "his", "our", "their", "and",
                     "but", "or", "nor", "not", "so", "if", "when", "while",
                     "where", "how", "what", "which", "who", "whom", "why",
                     "all", "each", "every", "both", "few", "more", "most",
                     "other", "some", "such", "no", "only", "own", "same",
                     "than", "too", "very", "just", "because", "about", "up",
                     "also", "here", "there", "any", "don't", "like", "get",
                     "one", "two", "new", "use", "make", "need", "file", ""}
        word_freq: dict[str, int] = {}
        for w in words:
            w = w.strip(".,;:!?()[]{}\"'`-/\\")
            if len(w) > 2 and w not in stopwords:
                word_freq[w] = word_freq.get(w, 0) + 1

        top_words = sorted(word_freq, key=lambda w: -word_freq[w])[:5]
        label = ", ".join(top_words) if top_words else f"Cluster {c}"

        clusters.append({
            "id": c,
            "label": label,
            "size": int(len(cluster_indices)),
            "representative": representative,
            "sessions": len(set(metadata[i]["session_id"] for i in cluster_indices)),
        })

    clusters.sort(key=lambda c: -c["size"])
    return clusters
