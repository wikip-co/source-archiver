#!/usr/bin/env python3
"""Opt-in live multi-tier benchmark harness for source-archiver."""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from source_archiver.capture import capture_screenshot, capture_source
from source_archiver.config import ArchiveConfig
from source_archiver.errors import SourceArchiverError


def _inspect_pdf_text_chars(path: Path) -> int | None:
    try:
        from pypdf import PdfReader
    except Exception:
        return None
    try:
        reader = PdfReader(str(path))
        return sum(len((page.extract_text() or "").strip()) for page in reader.pages[:5])
    except Exception:
        return 0


def run_live_case(
    case: dict[str, Any],
    *,
    tier: str,
    config: ArchiveConfig,
    out_dir: Path,
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        if tier == "screenshot":
            result = capture_screenshot(
                case["url"],
                config=config,
                output_dir=out_dir,
                doi=case.get("doi", ""),
                title=case["id"],
                full_page=False,
            )
        else:
            result = capture_source(
                case["url"],
                config=config,
                output_dir=out_dir,
                doi=case.get("doi", ""),
                title=case["id"],
                tiers=(tier,),
            )
        elapsed_s = round(time.perf_counter() - started, 3)
        pdf_chars = (
            _inspect_pdf_text_chars(Path(result.archive_path))
            if result.archive_kind == "pdf"
            else None
        )
        return {
            "case_id": case["id"],
            "tier": tier,
            "ok": True,
            "kind": result.archive_kind,
            "bytes": result.bytes,
            "seconds": elapsed_s,
            "pdf_text_chars_first5": pdf_chars,
            "error_code": "",
        }
    except SourceArchiverError as exc:
        return {
            "case_id": case["id"],
            "tier": tier,
            "ok": False,
            "kind": "",
            "bytes": 0,
            "seconds": round(time.perf_counter() - started, 3),
            "pdf_text_chars_first5": None,
            "error_code": exc.code,
        }


def render_markdown(rows: list[dict[str, Any]]) -> str:
    lines = [
        "# source-archiver Live Capture Benchmark",
        "",
        "| Case | Tier | OK | Kind | Bytes | Seconds | PDF Text (5p) | Error |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        pdf_chars = "" if row["pdf_text_chars_first5"] is None else str(row["pdf_text_chars_first5"])
        lines.append(
            f"| {row['case_id']} | {row['tier']} | {row['ok']} | {row['kind']} | "
            f"{row['bytes']} | {row['seconds']} | {pdf_chars} | {row['error_code']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Opt-in live capture benchmark for source-archiver.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Required flag to confirm live network requests against manifest URLs.",
    )
    parser.add_argument(
        "--manifest",
        default=str(Path(__file__).with_name("manifest.json")),
        help="Path to JSON benchmark manifest.",
    )
    parser.add_argument(
        "--tiers",
        default="native_pdf,unpaywall_pdf,chromium_pdf,http_raw,screenshot",
        help="Comma-separated tiers to evaluate independently.",
    )
    parser.add_argument("--unpaywall-email", help="Contact email for unpaywall_pdf tier.")
    parser.add_argument("--output-json", help="Optional path to write JSON report.")
    parser.add_argument("--output-md", help="Optional path to write Markdown report.")
    args = parser.parse_args()

    if not args.live:
        parser.error("Live network benchmark requires --live")

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    cases = manifest.get("cases", [])
    tiers = [t.strip() for t in args.tiers.split(",") if t.strip()]

    base_cfg = ArchiveConfig.from_env()
    cfg = ArchiveConfig(
        output_dir=base_cfg.output_dir,
        unpaywall_email=args.unpaywall_email or base_cfg.unpaywall_email,
        timeout_seconds=45,
    )

    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="source-archiver-live-bench-") as tmp:
        tmp_path = Path(tmp)
        for case in cases:
            for tier in tiers:
                rows.append(run_live_case(case, tier=tier, config=cfg, out_dir=tmp_path / tier))

    md = render_markdown(rows)
    if args.output_json:
        out_json = Path(args.output_json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps({"rows": rows}, indent=2) + "\n", encoding="utf-8")
    if args.output_md:
        out_md = Path(args.output_md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md, encoding="utf-8")

    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
