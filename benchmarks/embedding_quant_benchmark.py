"""Benchmark embedding quality across quantization levels.

Measures:
1. Cosine similarity between FP16 (ground truth) and quantized embeddings
2. Top-K retrieval overlap: given a query, do quantized embeddings return
   the same nearest neighbors as FP16?
3. Inference speed per model

Usage:
    python embedding_quant_benchmark.py [--samples /path/to/samples.json]
                                        [--ollama-host http://localhost:11434]
                                        [--top-k 10]
"""

from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np
import requests

DEFAULT_OLLAMA = "http://localhost:11434"
DEFAULT_SAMPLES = "/tmp/embedding_benchmark_samples.json"

MODELS = [
    ("qwen3-embedding:8b-fp16", "8B FP16 (ground truth)"),
    ("qwen3-embedding:8b", "8B Q4_K_M"),
    ("qwen3-embedding:0.6b-fp16", "0.6B FP16"),
]


def embed_batch(texts: list[str], model: str, ollama_host: str) -> tuple[list[list[float]], float]:
    """Embed a batch of texts. Returns (embeddings, total_seconds)."""
    embeddings = []
    total_time = 0.0

    for i, text in enumerate(texts):
        start = time.time()
        resp = requests.post(
            f"{ollama_host}/api/embed",
            json={"model": model, "input": text},
            timeout=300,
        )
        elapsed = time.time() - start
        total_time += elapsed

        if resp.status_code != 200:
            print(f"  ERROR on text {i}: {resp.status_code} {resp.text[:200]}", file=sys.stderr)
            embeddings.append([])
            continue

        data = resp.json()
        emb = data.get("embeddings", [[]])[0]
        embeddings.append(emb)

        if (i + 1) % 50 == 0:
            print(f"  [{model}] {i+1}/{len(texts)} ({elapsed:.3f}s last)", file=sys.stderr)

    return embeddings, total_time


def cosine_sim(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two vectors."""
    a_arr = np.array(a, dtype=np.float32)
    b_arr = np.array(b, dtype=np.float32)
    dot = np.dot(a_arr, b_arr)
    norm = np.linalg.norm(a_arr) * np.linalg.norm(b_arr)
    if norm == 0:
        return 0.0
    return float(dot / norm)


def top_k_overlap(
    query_idx: int,
    ref_embeddings: list[list[float]],
    test_embeddings: list[list[float]],
    k: int = 10,
) -> float:
    """Compute overlap of top-K nearest neighbors between ref and test."""
    ref_query = ref_embeddings[query_idx]
    test_query = test_embeddings[query_idx]

    if not ref_query or not test_query:
        return 0.0

    # Compute similarities to all other embeddings
    ref_sims = []
    test_sims = []
    for i in range(len(ref_embeddings)):
        if i == query_idx:
            continue
        if not ref_embeddings[i] or not test_embeddings[i]:
            continue
        ref_sims.append((i, cosine_sim(ref_query, ref_embeddings[i])))
        test_sims.append((i, cosine_sim(test_query, test_embeddings[i])))

    ref_top_k = set(idx for idx, _ in sorted(ref_sims, key=lambda x: -x[1])[:k])
    test_top_k = set(idx for idx, _ in sorted(test_sims, key=lambda x: -x[1])[:k])

    overlap = len(ref_top_k & test_top_k)
    return overlap / k


def run_benchmark(samples_path: str, ollama_host: str, top_k: int = 10) -> None:
    """Run the full benchmark."""
    with open(samples_path) as f:
        samples = json.load(f)

    texts = [s["content"] for s in samples]
    n = len(texts)
    print(f"\nBenchmark: {n} texts, top-{top_k} retrieval overlap")
    print(f"Ollama: {ollama_host}")
    print("=" * 70)

    # Embed with each model
    all_embeddings: dict[str, list[list[float]]] = {}
    timing: dict[str, float] = {}

    for model_id, model_name in MODELS:
        print(f"\n--- {model_name} ({model_id}) ---")

        # Check if model is available
        try:
            resp = requests.post(
                f"{ollama_host}/api/embed",
                json={"model": model_id, "input": "test"},
                timeout=120,
            )
            if resp.status_code != 200:
                print(f"  SKIP: model not available ({resp.status_code})")
                continue
        except Exception as e:
            print(f"  SKIP: {e}")
            continue

        embeddings, total_time = embed_batch(texts, model_id, ollama_host)
        valid = sum(1 for e in embeddings if e)
        dims = len(embeddings[0]) if embeddings and embeddings[0] else 0

        all_embeddings[model_id] = embeddings
        timing[model_id] = total_time

        print(f"  Valid: {valid}/{n}, Dims: {dims}")
        print(f"  Total: {total_time:.1f}s, Avg: {total_time/n*1000:.1f}ms/text")

    # Compare against ground truth
    ref_model = MODELS[0][0]
    if ref_model not in all_embeddings:
        print("\nERROR: Ground truth model not available. Cannot compare.")
        return

    ref_embs = all_embeddings[ref_model]

    print("\n" + "=" * 70)
    print("RESULTS")
    print("=" * 70)

    # Header
    print(f"\n{'Model':<25} {'Cos Sim':>8} {'Top-{} Overlap':>15} {'Avg ms':>8} {'Dims':>6}".format(top_k))
    print("-" * 70)

    for model_id, model_name in MODELS:
        if model_id not in all_embeddings:
            continue

        test_embs = all_embeddings[model_id]

        # Pairwise cosine similarity (same text, different model)
        cos_sims = []
        for i in range(n):
            if ref_embs[i] and test_embs[i]:
                # For same model comparison, truncate to min dims
                min_dims = min(len(ref_embs[i]), len(test_embs[i]))
                cos_sims.append(cosine_sim(ref_embs[i][:min_dims], test_embs[i][:min_dims]))

        # Top-K overlap (use 20 random queries)
        query_indices = list(range(0, n, n // 20))[:20]
        overlaps = []
        for qi in query_indices:
            # Need same-dimensionality for fair comparison
            # Truncate all embeddings to min dims for this comparison
            if ref_embs[qi] and test_embs[qi]:
                overlaps.append(top_k_overlap(qi, ref_embs, test_embs, k=top_k))

        avg_cos = np.mean(cos_sims) if cos_sims else 0
        avg_overlap = np.mean(overlaps) if overlaps else 0
        avg_ms = timing[model_id] / n * 1000
        dims = len(test_embs[0]) if test_embs and test_embs[0] else 0

        print(f"{model_name:<25} {avg_cos:>8.4f} {avg_overlap:>14.1%} {avg_ms:>8.1f} {dims:>6}")

    # Summary
    print("\n" + "=" * 70)
    print("Notes:")
    print("  - Cos Sim: average cosine similarity of same-text embeddings vs ground truth")
    print("  - Top-K Overlap: % of same nearest neighbors returned (20 random queries)")
    print(f"  - Ground truth: {MODELS[0][1]}")
    print(f"  - Texts: {n} conversation snippets, avg {np.mean([len(t) for t in texts]):.0f} chars")

    # Save raw results
    results = {
        "n_texts": n,
        "top_k": top_k,
        "models": {},
    }
    for model_id, model_name in MODELS:
        if model_id in all_embeddings:
            test_embs = all_embeddings[model_id]
            results["models"][model_id] = {
                "name": model_name,
                "timing_seconds": timing[model_id],
                "avg_ms_per_text": timing[model_id] / n * 1000,
                "dims": len(test_embs[0]) if test_embs and test_embs[0] else 0,
                "valid_count": sum(1 for e in test_embs if e),
            }

    out_path = "/tmp/embedding_benchmark_results.json"
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nRaw results saved to {out_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Benchmark embedding quantization quality")
    parser.add_argument("--samples", default=DEFAULT_SAMPLES)
    parser.add_argument("--ollama-host", default=DEFAULT_OLLAMA)
    parser.add_argument("--top-k", type=int, default=10)
    args = parser.parse_args()

    run_benchmark(args.samples, args.ollama_host, args.top_k)
