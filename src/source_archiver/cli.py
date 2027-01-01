from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from .capture import capture_screenshot, capture_source
from .config import ArchiveConfig, ProtonDriveConfig
from .errors import CaptureError, InvalidArgumentError, SourceArchiverError, SourceNotFoundError
from .models import DiscoverResult
from .pdf_discovery import discover_candidate_pdf_urls, fetch_unpaywall_pdf_urls, normalize_doi
from .storage.proton_drive import ProtonDriveStorage


def _package_version() -> str:
    try:
        return version("source-archiver")
    except PackageNotFoundError:
        return "0.1.0"


def _emit_json(payload: dict[str, Any], *, compact: bool, stream: Any) -> None:
    if compact:
        print(json.dumps(payload, separators=(",", ":")), file=stream)
    else:
        print(json.dumps(payload, indent=2), file=stream)


def _parse_viewport(value: str) -> tuple[int, int]:
    parts = value.lower().split("x", 1)
    if len(parts) != 2:
        raise InvalidArgumentError(
            f"Invalid --viewport {value!r}; expected WIDTHxHEIGHT (e.g. 1440x900)"
        )
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise InvalidArgumentError(
            f"Invalid --viewport {value!r}; width and height must be integers"
        ) from exc
    if width < 320 or height < 240:
        raise InvalidArgumentError("Viewport dimensions must be at least 320x240")
    return width, height


def _build_common_parent() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--env-file",
        default=argparse.SUPPRESS,
        help="Path to a .env file for configuration.",
    )
    common.add_argument(
        "--compact",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit compact single-line JSON output.",
    )
    return common


def _add_proton_upload_flags(parser: argparse.ArgumentParser, *, optional_trigger: bool) -> None:
    if optional_trigger:
        parser.add_argument(
            "--upload-proton",
            action="store_true",
            help="Upload the archived file to Proton Drive after capture.",
        )
    parser.add_argument(
        "--proton-root",
        help="Remote Proton Drive root folder (or set PROTON_DRIVE_REMOTE_ROOT).",
    )
    parser.add_argument(
        "--proton-subdir",
        default="",
        help="Optional subdirectory inside the Proton Drive root folder.",
    )
    parser.add_argument(
        "--proton-cli",
        help="Path to the proton-drive executable (or set PROTON_DRIVE_CLI).",
    )
    parser.add_argument(
        "--no-public-url",
        action="store_true",
        help="Skip creating/fetching a public viewer share link on Proton Drive.",
    )


def build_parser() -> argparse.ArgumentParser:
    common = _build_common_parent()
    parser = argparse.ArgumentParser(
        prog="source-archiver",
        description="Archive web and academic sources (PDF, HTML, PNG screenshots) with optional Proton Drive upload.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_package_version()}",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help="Path to a .env file for configuration.",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        default=False,
        help="Emit compact single-line JSON output.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # capture
    capture_p = subparsers.add_parser(
        "capture",
        parents=[common],
        help="Capture a local file or public URL through the multi-tier archival ladder.",
    )
    capture_p.add_argument("source", help="Public HTTP(S) URL or local file path to archive.")
    capture_p.add_argument("--output-dir", help="Local root directory for archived files.")
    capture_p.add_argument("--doi", default="", help="Optional DOI to guide PDF/Unpaywall discovery.")
    capture_p.add_argument("--title", default="", help="Optional title used for slug/metadata.")
    capture_p.add_argument(
        "--pdf-url",
        action="append",
        default=[],
        dest="pdf_urls",
        help="Explicit candidate PDF URL (repeatable).",
    )
    capture_p.add_argument(
        "--tiers",
        action="append",
        default=[],
        help="Comma-separated capture tiers in priority order: native_pdf,unpaywall_pdf,chromium_pdf,http_raw. Optional PMC fallbacks: pmc_bioc,europe_pmc.",
    )
    capture_p.add_argument(
        "--unpaywall-email",
        help="Contact email for Unpaywall OA-PDF lookup (or set UNPAYWALL_EMAIL).",
    )
    capture_p.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="Per-step network/browser timeout in seconds (default: 60).",
    )
    capture_p.add_argument(
        "--wait-ms",
        type=int,
        default=1500,
        help="Extra settle wait for Chromium rendering in milliseconds (default: 1500).",
    )
    _add_proton_upload_flags(capture_p, optional_trigger=True)

    # screenshot
    shot_p = subparsers.add_parser(
        "screenshot",
        parents=[common],
        help="Capture a clean PNG screenshot archive of a public webpage via Playwright Chromium.",
    )
    shot_p.add_argument("url", help="Public HTTP(S) URL to screenshot.")
    shot_p.add_argument("--output-dir", help="Local root directory for archived screenshots.")
    shot_p.add_argument("--doi", default="", help="Optional DOI metadata.")
    shot_p.add_argument("--title", default="", help="Optional title override.")
    shot_p.add_argument(
        "--full-page",
        action="store_true",
        help="Capture the full scrollable page instead of the viewport.",
    )
    shot_p.add_argument(
        "--keep-overlays",
        action="store_true",
        help="Skip removing cookie banners, modals, and sticky overlays before capturing.",
    )
    shot_p.add_argument(
        "--viewport",
        default="1440x900",
        help="Browser viewport as WIDTHxHEIGHT (default: 1440x900).",
    )
    shot_p.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="Navigation timeout in seconds (default: 60).",
    )
    shot_p.add_argument(
        "--wait-ms",
        type=int,
        default=1500,
        help="Extra settle wait after load in milliseconds (default: 1500).",
    )
    _add_proton_upload_flags(shot_p, optional_trigger=True)

    # upload
    upload_p = subparsers.add_parser(
        "upload",
        parents=[common],
        help="Upload an already-archived local file to a remote storage backend.",
    )
    upload_p.add_argument("file", help="Local file path to upload.")
    upload_p.add_argument(
        "--backend",
        default="proton",
        choices=("proton",),
        help="Remote storage backend (default: proton).",
    )
    upload_p.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="Upload timeout in seconds (default: 180).",
    )
    upload_p.add_argument("--share-verified-pdf", metavar="SHA256",
                          help="Publish a content-addressed PDF after matching local and remote checksums.")
    _add_proton_upload_flags(upload_p, optional_trigger=False)

    # discover-pdf
    discover_p = subparsers.add_parser(
        "discover-pdf",
        parents=[common],
        help="Dry-run candidate PDF URL discovery (publisher rules + optional Unpaywall lookup).",
    )
    discover_p.add_argument("url", help="Article URL to inspect.")
    discover_p.add_argument("--doi", default="", help="Optional DOI for publisher/Unpaywall rules.")
    discover_p.add_argument(
        "--pdf-url",
        action="append",
        default=[],
        dest="pdf_urls",
        help="Explicit candidate PDF URL (repeatable).",
    )
    discover_p.add_argument(
        "--unpaywall",
        action="store_true",
        help="Also query Unpaywall API v2 when --doi and an email are provided.",
    )
    discover_p.add_argument(
        "--unpaywall-email",
        help="Contact email for Unpaywall API lookup (or set UNPAYWALL_EMAIL).",
    )

    check = subparsers.add_parser("verify", parents=[common], help="Check a research archive against its metadata")
    check.add_argument("metadata", type=Path)
    check.add_argument("--text-out", type=Path)
    return parser


def _maybe_upload_proton(
    local_path: str,
    args: argparse.Namespace,
) -> Any:
    proton_cfg = ProtonDriveConfig.from_env(
        remote_root=args.proton_root,
        cli_path=args.proton_cli,
        env_file=args.env_file,
    )
    storage = ProtonDriveStorage(proton_cfg)
    return storage.upload(
        local_path,
        subdir=args.proton_subdir,
        create_public_url=not args.no_public_url,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    compact: bool = args.compact

    try:
        if args.command == "verify":
            from .verify import verify
            try:
                raw_meta = args.metadata.read_text(encoding="utf-8")
            except FileNotFoundError as exc:
                raise SourceNotFoundError(f"Metadata file not found: {args.metadata}") from exc
            except OSError as exc:
                raise CaptureError(f"Could not read metadata file: {args.metadata}") from exc
            try:
                meta = json.loads(raw_meta)
                if not isinstance(meta, dict):
                    raise TypeError("Metadata must be a JSON object")
                archive_filename = str(meta["archive_filename"])
                title = str(meta["title"])
                doi = str(meta["doi"])
                sha256 = str(meta["sha256"])
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise CaptureError(f"Invalid archive metadata: {exc}") from exc
            path = args.metadata.parent / Path(archive_filename).name
            verified = verify(path, title=title, doi=doi, sha256=sha256, text_out=args.text_out)
            _emit_json({"ok": True, "result": verified}, compact=compact, stream=sys.stdout)
            return 0

        if args.command == "capture":
            base_cfg = ArchiveConfig.from_env(env_file=args.env_file)
            cfg = replace(
                base_cfg,
                output_dir=Path(args.output_dir).expanduser()
                if args.output_dir
                else base_cfg.output_dir,
                unpaywall_email=args.unpaywall_email
                if args.unpaywall_email is not None
                else base_cfg.unpaywall_email,
                timeout_seconds=args.timeout,
                chromium_wait_ms=args.wait_ms,
            )
            result = capture_source(
                args.source,
                config=cfg,
                doi=args.doi,
                title=args.title,
                explicit_pdf_urls=args.pdf_urls,
                tiers=args.tiers or None,
            )
            if args.upload_proton:
                upload_res = _maybe_upload_proton(result.archive_path, args)
                result = replace(result, upload=upload_res)
                Path(result.metadata_path).write_text(
                    json.dumps(result.to_dict(), indent=2) + "\n",
                    encoding="utf-8",
                )
            _emit_json({"ok": True, "result": result.to_dict()}, compact=compact, stream=sys.stdout)
            return 0

        if args.command == "screenshot":
            base_cfg = ArchiveConfig.from_env(env_file=args.env_file)
            width, height = _parse_viewport(args.viewport)
            cfg = replace(
                base_cfg,
                output_dir=Path(args.output_dir).expanduser()
                if args.output_dir
                else base_cfg.output_dir,
                timeout_seconds=args.timeout,
                chromium_wait_ms=args.wait_ms,
                viewport_width=width,
                viewport_height=height,
            )
            result = capture_screenshot(
                args.url,
                config=cfg,
                doi=args.doi,
                title=args.title,
                full_page=args.full_page,
                strip_overlays=not args.keep_overlays,
            )
            if args.upload_proton:
                upload_res = _maybe_upload_proton(result.archive_path, args)
                result = replace(result, upload=upload_res)
                Path(result.metadata_path).write_text(
                    json.dumps(result.to_dict(), indent=2) + "\n",
                    encoding="utf-8",
                )
            _emit_json({"ok": True, "result": result.to_dict()}, compact=compact, stream=sys.stdout)
            return 0

        if args.command == "upload":
            proton_cfg = ProtonDriveConfig.from_env(
                remote_root=args.proton_root,
                cli_path=args.proton_cli,
                timeout_seconds=args.timeout,
                env_file=args.env_file,
            )
            storage = ProtonDriveStorage(proton_cfg)
            if args.share_verified_pdf is not None:
                if args.no_public_url or args.proton_subdir:
                    raise InvalidArgumentError("Verified sharing requires the archive root and public URLs")
                upload_res = storage.share_verified_pdf(Path(args.file), args.share_verified_pdf)
            else:
                upload_res = storage.upload(args.file, subdir=args.proton_subdir,
                                            create_public_url=not args.no_public_url)
            _emit_json(
                {"ok": True, "result": upload_res.to_dict()},
                compact=compact,
                stream=sys.stdout,
            )
            return 0

        if args.command == "discover-pdf":
            base_cfg = ArchiveConfig.from_env(env_file=args.env_file)
            cleaned_doi = normalize_doi(args.doi)
            candidates = discover_candidate_pdf_urls(
                args.url,
                doi=cleaned_doi,
                explicit_pdf_urls=args.pdf_urls,
            )
            unpaywall_urls: list[str] = []
            if args.unpaywall and cleaned_doi:
                email = args.unpaywall_email or base_cfg.unpaywall_email
                unpaywall_urls = fetch_unpaywall_pdf_urls(cleaned_doi, email=email)
            discovered = DiscoverResult(
                source_url=args.url,
                doi=cleaned_doi,
                candidate_urls=candidates,
                unpaywall_urls=unpaywall_urls,
            )
            _emit_json(
                {"ok": True, "result": discovered.to_dict()},
                compact=compact,
                stream=sys.stdout,
            )
            return 0

        raise InvalidArgumentError(f"Unknown command: {args.command}")
    except SourceArchiverError as exc:
        payload: dict[str, Any] = {
            "ok": False,
            "code": exc.code,
            "error": str(exc),
        }
        if exc.details:
            payload["details"] = exc.details
        _emit_json(payload, compact=compact, stream=sys.stderr)
        return 1
    except Exception as exc:
        _emit_json(
            {"ok": False, "code": "unexpected_error", "error": str(exc)},
            compact=compact,
            stream=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
