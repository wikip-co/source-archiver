"""Multi-tier source archival capture (local, PDF, Unpaywall, Chromium PDF/PNG, HTTP HTML)."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request

from . import jats
from .challenge import match_challenge_marker
from .config import DEFAULT_TIERS, ArchiveConfig
from .errors import (
    CaptureError,
    ChallengeBlockedError,
    InvalidArgumentError,
    SourceNotFoundError,
)
from .models import CaptureAttempt, CaptureResult
from .pdf_discovery import (
    discover_candidate_pdf_urls,
    extract_meta_citation_pdf_url,
    fetch_unpaywall_pdf_urls,
    is_pmc_url,
    normalize_doi,
)
from .url_safety import make_playwright_route_guard, public_urlopen, validate_public_url

VALID_TIERS = frozenset({"native_pdf", "unpaywall_pdf", "chromium_pdf", "http_raw", "pmc_bioc", "europe_pmc"})
OVERLAY_SELECTORS: tuple[str, ...] = (
    "[class*='cookie']",
    "[id*='cookie']",
    "[class*='consent']",
    "[id*='consent']",
    "[class*='banner']",
    "[id*='banner']",
    "[class*='popup']",
    "[id*='popup']",
    "[aria-modal='true']",
    "[role='dialog']",
)


def slugify(value: str, *, max_len: int = 64) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return cleaned[:max_len].strip("-") or "source"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def overlay_cleanup_script(selectors: Sequence[str] = OVERLAY_SELECTORS) -> str:
    selectors_json = json.dumps(list(selectors))
    return f"""
(() => {{
  const selectors = {selectors_json};
  let removed = 0;
  for (const selector of selectors) {{
    for (const element of document.querySelectorAll(selector)) {{
      const style = window.getComputedStyle(element);
      const rect = element.getBoundingClientRect();
      const looksLikeOverlay =
        style.position === "fixed" ||
        style.position === "sticky" ||
        element.getAttribute("aria-modal") === "true" ||
        element.getAttribute("role") === "dialog" ||
        (rect.width >= window.innerWidth * 0.75 && rect.height >= window.innerHeight * 0.2);
      if (looksLikeOverlay) {{
        element.remove();
        removed += 1;
      }}
    }}
  }}
  document.documentElement.style.overflow = "auto";
  if (document.body) {{
    document.body.style.overflow = "auto";
  }}
  return removed;
}})()
""".strip()


def fetch_public_bytes(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float = 45.0,
    max_bytes: int = 60 * 1024 * 1024,
) -> tuple[bytes, str, str]:
    validate_public_url(url)
    request = Request(url, headers=headers)
    started = time.monotonic()
    try:
        opened = public_urlopen(request, timeout=timeout)
    except HTTPError as error:
        # Retry once within the original budget. Never shorten a server cooldown.
        delay = error.headers.get("Retry-After", "1") if error.headers else "1"
        remaining = timeout - (time.monotonic() - started)
        if (error.code not in {429, 502, 503, 504} or not re.fullmatch(r"[0-5]", delay)
                or remaining <= int(delay) + 1):
            raise
        error.close()
        time.sleep(int(delay))
        opened = public_urlopen(request, timeout=remaining - int(delay))
    with opened as response:
        payload = response.read(max_bytes + 1)
        if len(payload) > max_bytes:
            raise CaptureError(f"Response exceeded {max_bytes} byte limit")
        content_type = str(response.headers.get_content_type() or "")
        final_url = str(response.geturl() or url)
    return payload, content_type, final_url


def download_pdf(
    url: str,
    destination: Path,
    *,
    config: ArchiveConfig,
) -> tuple[bool, str]:
    """Download a candidate PDF URL safely and verify the %PDF header."""
    headers = {
        "User-Agent": config.user_agent,
        "Accept": "application/pdf,*/*;q=0.8",
    }
    try:
        payload, content_type, final_url = fetch_public_bytes(
            url,
            headers=headers,
            timeout=config.timeout_seconds,
            max_bytes=config.max_pdf_bytes,
        )
        if payload.startswith(b"%PDF-") and len(payload) >= config.min_pdf_bytes:
            destination.write_bytes(payload)
            return True, final_url

        if b"<html" in payload[:2048].lower():
            text = payload.decode("utf-8", errors="ignore")
            nested = extract_meta_citation_pdf_url(text, final_url)
            if nested and nested != url:
                payload2, _, final_url2 = fetch_public_bytes(
                    nested,
                    headers=headers,
                    timeout=config.timeout_seconds,
                    max_bytes=config.max_pdf_bytes,
                )
                if payload2.startswith(b"%PDF-") and len(payload2) >= config.min_pdf_bytes:
                    destination.write_bytes(payload2)
                    return True, final_url2

        return False, f"not_pdf:{content_type or 'unknown'}"
    except Exception as exc:
        return False, str(exc)


def capture_chromium_pdf(
    url: str,
    destination: Path,
    *,
    config: ArchiveConfig,
    strip_overlays: bool = True,
) -> tuple[bool, str, str]:
    """Render a public article page to a searchable PDF via Playwright headless Chromium.

    Returns (ok, detail, final_url).
    """
    validate_public_url(url)
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        return False, f"playwright_unavailable:{exc}", url

    timeout_ms = max(10, int(config.timeout_seconds)) * 1000
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    user_agent=config.user_agent,
                    viewport={
                        "width": config.viewport_width,
                        "height": config.viewport_height,
                    },
                    service_workers="block",
                )
                page = context.new_page()
                page.route("**/*", make_playwright_route_guard())
                resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                if config.chromium_wait_ms > 0:
                    page.wait_for_timeout(config.chromium_wait_ms)
                final_url = page.url or url
                validate_public_url(final_url)

                title = page.title() or ""
                html = page.content() or ""
                marker = match_challenge_marker(html, title=title)
                if marker is not None:
                    return False, f"chromium_pdf_blocked_challenge:{marker}", final_url

                if strip_overlays:
                    try:
                        page.evaluate(overlay_cleanup_script())
                        page.wait_for_timeout(200)
                    except Exception:
                        pass

                body_text = (page.inner_text("body") or "").strip()
                if len(body_text) < config.min_chromium_body_chars:
                    return (
                        False,
                        f"chromium_pdf_thin_body:{len(body_text)}",
                        final_url,
                    )

                pdf_bytes = page.pdf(format="Letter", print_background=True)
                if not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) < 4096:
                    return False, "chromium_pdf_invalid_pdf", final_url

                destination.write_bytes(pdf_bytes)
                status = resp.status if resp else 0
                return (
                    True,
                    f"chromium_pdf:status={status},body_chars={len(body_text)}",
                    final_url,
                )
            finally:
                browser.close()
    except Exception as exc:
        return False, f"chromium_pdf_error:{str(exc)[:300]}", url


def capture_chromium_screenshot(
    url: str,
    destination: Path,
    *,
    config: ArchiveConfig,
    full_page: bool = False,
    strip_overlays: bool = True,
) -> tuple[bool, str, str, str]:
    """Capture a PNG screenshot of a public webpage via Playwright headless Chromium.

    Returns (ok, detail, final_url, page_title).
    """
    validate_public_url(url)
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        return False, f"playwright_unavailable:{exc}", url, ""

    timeout_ms = max(10, int(config.timeout_seconds)) * 1000
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    user_agent=config.user_agent,
                    viewport={
                        "width": config.viewport_width,
                        "height": config.viewport_height,
                    },
                    service_workers="block",
                )
                page = context.new_page()
                page.route("**/*", make_playwright_route_guard())
                resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                if config.chromium_wait_ms > 0:
                    page.wait_for_timeout(config.chromium_wait_ms)

                final_url = page.url or url
                validate_public_url(final_url)
                title = page.title() or ""
                html = page.content() or ""
                marker = match_challenge_marker(html, title=title)
                if marker is not None:
                    return (
                        False,
                        f"screenshot_blocked_challenge:{marker}",
                        final_url,
                        title,
                    )

                if strip_overlays:
                    try:
                        page.evaluate(overlay_cleanup_script())
                        page.wait_for_timeout(200)
                    except Exception:
                        pass

                page.screenshot(path=str(destination), full_page=full_page, type="png")
                if not destination.is_file() or destination.stat().st_size == 0:
                    return False, "screenshot_not_created", final_url, title

                status = resp.status if resp else 0
                return (
                    True,
                    f"chromium_screenshot:status={status},full_page={full_page}",
                    final_url,
                    title,
                )
            finally:
                browser.close()
    except Exception as exc:
        return False, f"screenshot_error:{str(exc)[:300]}", url, ""


def _create_archive_dir(output_dir: Path, now: datetime, slug: str) -> Path:
    timestamp = now.strftime("%Y%m%dT%H%M%SZ")
    parent_dir = output_dir.expanduser().resolve() / timestamp[:4] / timestamp[4:6]
    parent_dir.mkdir(parents=True, exist_ok=True)
    for _ in range(16):
        suffix = secrets.token_hex(4)
        archive_dir = parent_dir / f"{timestamp}-{slug}-{suffix}"
        try:
            archive_dir.mkdir(parents=False, exist_ok=False)
            return archive_dir
        except FileExistsError:
            continue
    raise CaptureError(f"Could not allocate unique archive directory for {slug}")


def _cleanup_empty_dir(path: Path) -> None:
    try:
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    except OSError:
        pass


def _normalize_tiers(tiers: Sequence[str] | None) -> tuple[str, ...]:
    if not tiers:
        return DEFAULT_TIERS
    normalized: list[str] = []
    for raw in tiers:
        for item in raw.split(","):
            name = item.strip().lower()
            if not name:
                continue
            if name not in VALID_TIERS:
                allowed = ", ".join(sorted(VALID_TIERS))
                raise InvalidArgumentError(
                    f"Unknown capture tier {name!r}; expected one of: {allowed}"
                )
            if name not in normalized:
                normalized.append(name)
    if not normalized:
        raise InvalidArgumentError("At least one capture tier must be enabled")
    return tuple(normalized)


def capture_screenshot(
    url: str,
    *,
    config: ArchiveConfig | None = None,
    output_dir: Path | None = None,
    doi: str = "",
    title: str = "",
    full_page: bool = False,
    strip_overlays: bool = True,
) -> CaptureResult:
    """Capture a verified PNG screenshot archive + metadata.json for a public URL."""
    cfg = config or ArchiveConfig()
    validate_public_url(url)

    now = datetime.now(UTC)
    cleaned_doi = normalize_doi(doi)
    slug = slugify(cleaned_doi or title or url)
    archive_dir = _create_archive_dir(output_dir or cfg.output_dir, now, slug)

    destination = archive_dir / f"{slug}.png"
    started = time.perf_counter()
    ok, detail, final_url, page_title = capture_chromium_screenshot(
        url,
        destination,
        config=cfg,
        full_page=full_page,
        strip_overlays=strip_overlays,
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    attempt = CaptureAttempt(
        method="chromium_screenshot",
        url=url,
        ok=ok,
        detail=detail,
        duration_ms=elapsed_ms,
    )

    if not ok:
        destination.unlink(missing_ok=True)
        _cleanup_empty_dir(archive_dir)
        if detail.startswith("screenshot_blocked_challenge:"):
            raise ChallengeBlockedError(
                f"Screenshot blocked by challenge/interstitial for {url} ({detail})",
                details={"attempts": [attempt.to_dict()]},
            )
        raise CaptureError(
            f"Screenshot capture failed for {url}: {detail}",
            details={"attempts": [attempt.to_dict()]},
        )

    return _finalize_archive(
        archive_dir=archive_dir,
        archive_path=destination,
        now=now,
        requested_source=url,
        final_url=final_url,
        capture_method="chromium_screenshot",
        doi=cleaned_doi,
        title=title or page_title,
        content_type="image/png",
        attempts=[attempt],
    )


def capture_source(
    source: str,
    *,
    config: ArchiveConfig | None = None,
    output_dir: Path | None = None,
    doi: str = "",
    title: str = "",
    explicit_pdf_urls: Sequence[str] = (),
    tiers: Sequence[str] | None = None,
    prefer_chromium_for_pmc: bool = True,
) -> CaptureResult:
    """Preserve an archival copy of a local file or public URL using a multi-tier ladder."""
    cfg = config or ArchiveConfig()
    active_tiers = _normalize_tiers(tiers or cfg.tiers)

    now = datetime.now(UTC)
    cleaned_doi = normalize_doi(doi)
    slug = slugify(cleaned_doi or title or source)
    archive_dir = _create_archive_dir(output_dir or cfg.output_dir, now, slug)

    attempts: list[CaptureAttempt] = []
    archive_path: Path | None = None
    capture_method = ""
    final_url = ""
    content_type = ""

    try:
        if not source.startswith(("http://", "https://")):
            local_path = Path(source).expanduser().resolve()
            if not local_path.is_file():
                raise SourceNotFoundError(f"Archive source not found: {source}")
            started = time.perf_counter()
            ext = local_path.suffix or ".bin"
            dest = archive_dir / f"{slug}{ext}"
            shutil.copy2(local_path, dest)
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            attempts.append(
                CaptureAttempt(
                    method="local_copy",
                    url=str(local_path),
                    ok=True,
                    detail="copied",
                    duration_ms=elapsed_ms,
                )
            )
            archive_path = dest
            capture_method = "local_copy"
        else:
            validate_public_url(source)
            final_url = source
            ordered_tiers = list(active_tiers)
            if (
                prefer_chromium_for_pmc
                and is_pmc_url(source)
                and "chromium_pdf" in ordered_tiers
            ):
                ordered_tiers.remove("chromium_pdf")
                ordered_tiers.insert(0, "chromium_pdf")

            tried_pdf_urls: set[str] = set()
            blocked_by_challenge = False

            for tier in ordered_tiers:
                if archive_path is not None:
                    break

                if tier == "native_pdf":
                    for pdf_url in discover_candidate_pdf_urls(
                        source,
                        doi=cleaned_doi,
                        explicit_pdf_urls=explicit_pdf_urls,
                    ):
                        if pdf_url in tried_pdf_urls:
                            continue
                        tried_pdf_urls.add(pdf_url)
                        pdf_dest = archive_dir / f"{slug}.pdf"
                        started = time.perf_counter()
                        ok, detail = download_pdf(pdf_url, pdf_dest, config=cfg)
                        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        attempts.append(
                            CaptureAttempt(
                                method="native_pdf",
                                url=pdf_url,
                                ok=ok,
                                detail=detail,
                                duration_ms=elapsed_ms,
                            )
                        )
                        if ok:
                            archive_path = pdf_dest
                            capture_method = "native_pdf"
                            final_url = detail
                            content_type = "application/pdf"
                            break

                elif tier == "unpaywall_pdf":
                    if not cleaned_doi or not cfg.unpaywall_email:
                        continue
                    oa_urls = fetch_unpaywall_pdf_urls(
                        cleaned_doi,
                        email=cfg.unpaywall_email,
                        timeout=min(cfg.timeout_seconds, 25),
                        user_agent=cfg.user_agent,
                    )
                    for oa_url in oa_urls:
                        if oa_url in tried_pdf_urls:
                            continue
                        tried_pdf_urls.add(oa_url)
                        pdf_dest = archive_dir / f"{slug}.pdf"
                        started = time.perf_counter()
                        ok, detail = download_pdf(oa_url, pdf_dest, config=cfg)
                        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        attempts.append(
                            CaptureAttempt(
                                method="unpaywall_pdf",
                                url=oa_url,
                                ok=ok,
                                detail=detail,
                                duration_ms=elapsed_ms,
                            )
                        )
                        if ok:
                            archive_path = pdf_dest
                            capture_method = "unpaywall_pdf"
                            final_url = detail
                            content_type = "application/pdf"
                            break

                elif tier == "chromium_pdf":
                    pdf_dest = archive_dir / f"{slug}.pdf"
                    started = time.perf_counter()
                    ok, detail, resolved_url = capture_chromium_pdf(
                        source,
                        pdf_dest,
                        config=cfg,
                    )
                    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                    attempts.append(
                        CaptureAttempt(
                            method="chromium_pdf",
                            url=source,
                            ok=ok,
                            detail=detail,
                            duration_ms=elapsed_ms,
                        )
                    )
                    if detail.startswith("chromium_pdf_blocked_challenge:"):
                        blocked_by_challenge = True
                    if ok:
                        archive_path = pdf_dest
                        capture_method = "chromium_pdf"
                        final_url = resolved_url
                        content_type = "application/pdf"

                elif tier in {"pmc_bioc", "europe_pmc"}:
                    # A separate NCBI open-access route, only for a canonical PMC identifier.
                    pmc = re.fullmatch(r"https://pmc\.ncbi\.nlm\.nih\.gov/articles/(PMC\d+)/?", source, re.I)
                    if not pmc or not cleaned_doi:
                        continue
                    identifier = pmc[1].upper()
                    api = ("https://www.ncbi.nlm.nih.gov/research/bionlp/RESTful/"
                           f"pmcoa.cgi/BioC_json/{identifier}/unicode")
                    xml = tier == "europe_pmc"
                    if xml:
                        api = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{identifier}/fullTextXML"
                    started = time.perf_counter()
                    try:
                        payload, ctype, resolved_url = fetch_public_bytes(
                            api, headers={"User-Agent": cfg.user_agent, "Accept": "application/xml" if xml else "application/json"},
                            timeout=cfg.timeout_seconds, max_bytes=cfg.max_html_bytes,
                        )
                        if xml:
                            jats.article(payload, identifier, cleaned_doi)
                        else:
                            doc = json.loads(payload)[0]["documents"][0]
                            raw_doc_id = str(doc.get("id") or "").strip().upper()
                            if raw_doc_id.isdecimal():
                                raw_doc_id = "PMC" + raw_doc_id
                            actual = normalize_doi(str(doc["passages"][0]["infons"].get("article-id_doi") or ""))
                            if raw_doc_id != identifier or not actual or actual.casefold() != cleaned_doi.casefold():
                                raise ValueError("PMC article identity mismatch")
                    except Exception as exc:
                        attempts.append(CaptureAttempt(method=tier, url=api, ok=False, detail=str(exc),
                                                       duration_ms=round((time.perf_counter()-started)*1000, 2)))
                        continue
                    archive_path = archive_dir / (f"{slug}.xml" if xml else f"{slug}.json")
                    archive_path.write_bytes(payload)
                    capture_method, final_url, content_type = tier, resolved_url, ctype
                    attempts.append(CaptureAttempt(method=tier, url=api, ok=True, detail=identifier,
                                                   duration_ms=round((time.perf_counter()-started)*1000, 2)))

                elif tier == "http_raw":
                    started = time.perf_counter()
                    try:
                        payload, ctype, resolved_url = fetch_public_bytes(
                            source,
                            headers={
                                "User-Agent": cfg.user_agent,
                                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                            },
                            timeout=cfg.timeout_seconds,
                            max_bytes=cfg.max_html_bytes,
                        )
                        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        marker = match_challenge_marker(payload)
                        if marker is not None:
                            blocked_by_challenge = True
                            attempts.append(
                                CaptureAttempt(
                                    method="http_raw",
                                    url=source,
                                    ok=False,
                                    detail=f"blocked_challenge:{marker}",
                                    duration_ms=elapsed_ms,
                                )
                            )
                            continue

                        is_pdf = ctype == "application/pdf" or payload.startswith(b"%PDF-")
                        ext = ".pdf" if is_pdf else ".html"
                        raw_dest = archive_dir / f"{slug}{ext}"
                        raw_dest.write_bytes(payload)
                        archive_path = raw_dest
                        capture_method = "http_raw"
                        final_url = resolved_url
                        content_type = ctype or ("application/pdf" if is_pdf else "text/html")
                        attempts.append(
                            CaptureAttempt(
                                method="http_raw",
                                url=source,
                                ok=True,
                                detail=content_type,
                                duration_ms=elapsed_ms,
                            )
                        )
                    except Exception as exc:
                        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        attempts.append(
                            CaptureAttempt(
                                method="http_raw",
                                url=source,
                                ok=False,
                                detail=str(exc),
                                duration_ms=elapsed_ms,
                            )
                        )

            if archive_path is None:
                if blocked_by_challenge:
                    raise ChallengeBlockedError(
                        f"Source archival blocked by anti-bot challenge for {source}",
                        details={"attempts": [a.to_dict() for a in attempts]},
                    )
                raise CaptureError(
                    f"All archive capture tiers failed for {source}",
                    details={"attempts": [a.to_dict() for a in attempts]},
                )

        return _finalize_archive(
            archive_dir=archive_dir,
            archive_path=archive_path,
            now=now,
            requested_source=source,
            final_url=final_url,
            capture_method=capture_method,
            doi=cleaned_doi,
            title=title,
            content_type=content_type,
            attempts=attempts,
        )
    except Exception:
        if archive_path is not None and archive_path.exists():
            archive_path.unlink(missing_ok=True)
        _cleanup_empty_dir(archive_dir)
        raise


def _finalize_archive(
    *,
    archive_dir: Path,
    archive_path: Path,
    now: datetime,
    requested_source: str,
    final_url: str,
    capture_method: str,
    doi: str,
    title: str,
    content_type: str,
    attempts: list[CaptureAttempt],
) -> CaptureResult:
    metadata_path = archive_dir / "metadata.json"
    result = CaptureResult(
        archived_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        requested_source=requested_source,
        final_url=final_url,
        archive_path=str(archive_path),
        archive_filename=archive_path.name,
        archive_kind=archive_path.suffix.lstrip(".").lower(),
        capture_method=capture_method,
        bytes=archive_path.stat().st_size,
        sha256=sha256_file(archive_path),
        metadata_path=str(metadata_path),
        doi=doi,
        title=title,
        content_type=content_type,
        attempts=attempts,
    )
    metadata_path.write_text(
        json.dumps(result.to_dict(), indent=2) + "\n",
        encoding="utf-8",
    )
    return result
