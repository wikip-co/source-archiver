#!/usr/bin/env python3
"""Offline micro-benchmarks for source-archiver core primitives."""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from source_archiver.capture import capture_source
from source_archiver.challenge import match_challenge_marker
from source_archiver.pdf_discovery import discover_candidate_pdf_urls

SAMPLE_URLS = [
    ("https://pmc.ncbi.nlm.nih.gov/articles/PMC9876543/", "10.1371/journal.pone.0015737"),
    ("https://arxiv.org/abs/1706.03762", "10.48550/arXiv.1706.03762"),
    ("https://www.mdpi.com/2072-6643/15/1/100", "10.3390/nu15010100"),
    ("https://www.frontiersin.org/articles/10.3389/fnut.2024.12345/full", "10.3389/fnut.2024.12345"),
    ("https://www.nature.com/articles/s41598-024-00001-1", "10.1038/s41598-024-00001-1"),
    ("https://nutritionj.biomedcentral.com/articles/10.1186/s12937-024-00001-1", "10.1186/s12937-024-00001-1"),
]

SAMPLE_HTML_DOCS = [
    ("<html><head><title>Randomized Controlled Trial</title></head><body>" + ("<p>Clinical outcomes and biomarker data. </p>" * 200) + "</body></html>", "Randomized Controlled Trial"),
    ("<html><head><title>Just a moment...</title></head><body><div id='cf-challenge'>Enable JavaScript and cookies to continue</div></body></html>", "Just a moment..."),
    ("<html><head><title>Nature Medicine</title></head><body>" + ("<section>Detailed methodology and discussion. </section>" * 300) + "</body></html>", "Nature Medicine"),
]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def bench_challenge_detection(iterations: int) -> dict[str, Any]:
    latencies_us: list[float] = []
    t0 = time.perf_counter()
    for i in range(iterations):
        html, title = SAMPLE_HTML_DOCS[i % len(SAMPLE_HTML_DOCS)]
        start = time.perf_counter()
        match_challenge_marker(html, title=title)
        latencies_us.append((time.perf_counter() - start) * 1_000_000.0)
    total_s = time.perf_counter() - t0
    return {
        "benchmark": "challenge_detection",
        "iterations": iterations,
        "total_seconds": round(total_s, 4),
        "ops_per_sec": round(iterations / total_s, 1) if total_s > 0 else 0.0,
        "p50_us": round(statistics.median(latencies_us), 2),
        "p95_us": round(_percentile(latencies_us, 95), 2),
    }


def bench_pdf_discovery(iterations: int) -> dict[str, Any]:
    latencies_us: list[float] = []
    t0 = time.perf_counter()
    for i in range(iterations):
        url, doi = SAMPLE_URLS[i % len(SAMPLE_URLS)]
        start = time.perf_counter()
        discover_candidate_pdf_urls(url, doi=doi)
        latencies_us.append((time.perf_counter() - start) * 1_000_000.0)
    total_s = time.perf_counter() - t0
    return {
        "benchmark": "pdf_discovery",
        "iterations": iterations,
        "total_seconds": round(total_s, 4),
        "ops_per_sec": round(iterations / total_s, 1) if total_s > 0 else 0.0,
        "p50_us": round(statistics.median(latencies_us), 2),
        "p95_us": round(_percentile(latencies_us, 95), 2),
    }


def bench_local_archive_copy(sizes_kb: list[int], repeats: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="source-archiver-bench-") as tmp:
        tmp_path = Path(tmp)
        for size_kb in sizes_kb:
            src = tmp_path / f"sample-{size_kb}kb.pdf"
            payload = b"%PDF-1.7\n" + (b"X" * (size_kb * 1024 - 9))
            src.write_bytes(payload)
            out_dir = tmp_path / f"out-{size_kb}"
            latencies_ms: list[float] = []
            for _ in range(repeats):
                start = time.perf_counter()
                capture_source(str(src), output_dir=out_dir, title=f"bench-{size_kb}kb")
                latencies_ms.append((time.perf_counter() - start) * 1000.0)
            median_ms = statistics.median(latencies_ms)
            throughput_mb_s = (len(payload) / (1024 * 1024)) / (median_ms / 1000.0) if median_ms > 0 else 0.0
            rows.append(
                {
                    "benchmark": f"local_archive_{size_kb}kb",
                    "payload_bytes": len(payload),
                    "repeats": repeats,
                    "p50_ms": round(median_ms, 3),
                    "p95_ms": round(_percentile(latencies_ms, 95), 3),
                    "throughput_mb_s": round(throughput_mb_s, 1),
                }
            )
    return rows


def render_markdown(results: dict[str, Any]) -> str:
    lines = [
        "# source-archiver Offline Benchmark Report",
        "",
        "## Micro-benchmarks",
        "",
        "| Benchmark | Iterations | Ops/sec | p50 (us) | p95 (us) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in results["micro"]:
        lines.append(
            f"| {row['benchmark']} | {row['iterations']} | {row['ops_per_sec']} | {row['p50_us']} | {row['p95_us']} |"
        )
    lines.extend(
        [
            "",
            "## Local Archive + SHA-256 Throughput",
            "",
            "| Benchmark | Payload (bytes) | p50 (ms) | p95 (ms) | Throughput (MB/s) |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in results["local_archive"]:
        lines.append(
            f"| {row['benchmark']} | {row['payload_bytes']} | {row['p50_ms']} | {row['p95_ms']} | {row['throughput_mb_s']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run offline benchmarks for source-archiver.")
    parser.add_argument("--iterations", type=int, default=2000, help="Iterations for micro-benchmarks.")
    parser.add_argument("--repeats", type=int, default=10, help="Repeats per local archive payload size.")
    parser.add_argument("--output-json", help="Optional path to write JSON results.")
    parser.add_argument("--output-md", help="Optional path to write Markdown table.")
    args = parser.parse_args()

    results = {
        "micro": [
            bench_challenge_detection(args.iterations),
            bench_pdf_discovery(args.iterations),
        ],
        "local_archive": bench_local_archive_copy([100, 1024, 10240], repeats=args.repeats),
    }

    if args.output_json:
        out_json = Path(args.output_json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    md = render_markdown(results)
    if args.output_md:
        out_md = Path(args.output_md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md, encoding="utf-8")

    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
