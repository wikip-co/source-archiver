"""Declarative scholarly PDF URL discovery and Unpaywall OA lookup."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlparse
from urllib.request import Request

from .config import DEFAULT_USER_AGENT
from .url_safety import public_urlopen, validate_public_url

_PMC_RE = re.compile(
    r"(?:pmc\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pmc)/articles/(PMC\d+)",
    re.IGNORECASE,
)
_ARXIV_RE = re.compile(
    r"arxiv\.org/(?:abs|html|pdf)/([a-z\-]+(?:/\d{7})?|\d{4}\.\d{4,5}(?:v\d+)?)",
    re.IGNORECASE,
)
_BIORXIV_RE = re.compile(
    r"(https?://(?:www\.)?(?:bio|med)rxiv\.org/content/10\.\d{4,9}/[^\s?#]+?)(?:\.full(?:\.pdf)?)?(?:[?#].*)?$",
    re.IGNORECASE,
)
_CITATION_PDF_META_RE = re.compile(
    r"""<meta[^>]+name=["']citation_pdf_url["'][^>]+content=["']([^"']+)["']"""
    r"""|<meta[^>]+content=["']([^"']+)["'][^>]+name=["']citation_pdf_url["']""",
    re.IGNORECASE,
)
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_DOI_TRAILING_SEGMENT_RE = re.compile(
    r"/(?:full|fulltext|abstract|abs|pdf|epdf|pdfft|pdfdirect|html|xml)(?:/.*)?$",
    re.IGNORECASE,
)
_DOI_FILE_EXT_RE = re.compile(r"\.(?:pdf|html?|xml|full)$", re.IGNORECASE)


def _host_matches(host: str, domain: str) -> bool:
    h = host.lower().rstrip(".")
    d = domain.lower().rstrip(".")
    return h == d or h.endswith("." + d)


def _strip_trailing_doi_punct(value: str) -> str:
    cleaned = value.strip()
    while cleaned:
        if cleaned[-1] in ".,;:]}/" or (
            cleaned[-1] == ")" and cleaned.count(")") > cleaned.count("(")
        ):
            cleaned = cleaned[:-1].rstrip()
        else:
            break
    return cleaned


def normalize_doi(doi: str | None) -> str:
    if not doi:
        return ""
    cleaned = unquote(doi.strip())
    while True:
        updated = _DOI_PREFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = re.split(r"[?#]", cleaned, maxsplit=1)[0].strip()
    cleaned = _strip_trailing_doi_punct(cleaned)
    cleaned = _DOI_TRAILING_SEGMENT_RE.sub("", cleaned)
    cleaned = _DOI_FILE_EXT_RE.sub("", cleaned)
    return _strip_trailing_doi_punct(cleaned)


def is_pmc_url(url: str) -> bool:
    return bool(_PMC_RE.search(url or ""))


def extract_meta_citation_pdf_url(html: str, base_url: str) -> str | None:
    """Extract a <meta name='citation_pdf_url' content='...'> URL from HTML."""
    match = _CITATION_PDF_META_RE.search(html)
    if not match:
        return None
    raw = (match.group(1) or match.group(2) or "").strip()
    if not raw:
        return None
    resolved = urljoin(base_url, raw)
    return resolved if resolved.startswith(("http://", "https://")) else None


def discover_candidate_pdf_urls(
    source_url: str,
    *,
    doi: str | None = None,
    explicit_pdf_urls: Sequence[str] = (),
) -> list[str]:
    """Return an ordered, deduplicated list of candidate direct-PDF URLs for a source URL."""
    urls: list[str] = []
    source_str = (source_url or "").strip()
    cleaned_doi = normalize_doi(doi)

    if source_str.lower().endswith(".pdf") and source_str.startswith(("http://", "https://")):
        urls.append(source_str)

    for candidate in explicit_pdf_urls:
        val = (candidate or "").strip()
        if val.startswith(("http://", "https://")):
            urls.append(val)

    if source_str.startswith(("http://", "https://")):
        parsed = urlparse(source_str)
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""

        # PubMed Central
        pmc_match = _PMC_RE.search(source_str)
        if pmc_match:
            pmcid = pmc_match.group(1).upper()
            urls.append(f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/")

        # arXiv
        arxiv_match = _ARXIV_RE.search(source_str)
        if arxiv_match:
            paper_id = arxiv_match.group(1).removesuffix(".pdf")
            urls.append(f"https://arxiv.org/pdf/{paper_id}.pdf")

        # bioRxiv / medRxiv
        biorxiv_match = _BIORXIV_RE.match(source_str)
        if biorxiv_match:
            urls.append(f"{biorxiv_match.group(1)}.full.pdf")

        # MDPI
        if _host_matches(host, "mdpi.com") and not path.rstrip("/").endswith("/pdf"):
            urls.append(f"{parsed.scheme}://{parsed.netloc}{path.rstrip('/')}/pdf")

        # Frontiers
        if _host_matches(host, "frontiersin.org") and "/articles/" in path:
            if path.rstrip("/").endswith("/full"):
                urls.append(
                    f"{parsed.scheme}://{parsed.netloc}{path.rstrip('/')[:-5]}/pdf"
                )
            elif not path.rstrip("/").endswith("/pdf"):
                urls.append(f"{parsed.scheme}://{parsed.netloc}{path.rstrip('/')}/pdf")

        # Nature
        if _host_matches(host, "nature.com") and "/articles/" in path and not path.endswith(".pdf"):
            urls.append(f"{parsed.scheme}://{parsed.netloc}{path.rstrip('/')}.pdf")

        # SpringerLink / BioMedCentral
        if cleaned_doi and _host_matches(host, "springer.com"):
            urls.append(f"https://link.springer.com/content/pdf/{cleaned_doi}.pdf")
        if cleaned_doi and _host_matches(host, "biomedcentral.com"):
            urls.append(f"https://{host}/counter/pdf/{cleaned_doi}.pdf")
            urls.append(f"https://link.springer.com/content/pdf/{cleaned_doi}.pdf")

    deduped: list[str] = []
    seen: set[str] = set()
    for url in urls:
        if url not in seen:
            seen.add(url)
            deduped.append(url)
    return deduped


def fetch_unpaywall_pdf_urls(
    doi: str,
    *,
    email: str | None = None,
    timeout: float = 20.0,
    user_agent: str = DEFAULT_USER_AGENT,
) -> list[str]:
    """Query Unpaywall API v2 for open-access PDF URLs across all OA locations."""
    cleaned_doi = normalize_doi(doi)
    contact = (email or "").strip()
    if not cleaned_doi or not contact:
        return []

    api_url = (
        f"https://api.unpaywall.org/v2/{quote(cleaned_doi, safe='')}"
        f"?email={quote(contact)}"
    )
    try:
        validate_public_url(api_url)
        request = Request(
            api_url,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
        )
        with public_urlopen(request, timeout=timeout) as response:
            payload = response.read(2 * 1024 * 1024 + 1)
            if len(payload) > 2 * 1024 * 1024:
                return []
        data: Any = json.loads(payload.decode("utf-8", errors="replace"))
    except Exception:
        return []

    if not isinstance(data, dict):
        return []

    urls: list[str] = []
    seen: set[str] = set()
    locations = [data.get("best_oa_location"), *(data.get("oa_locations") or [])]
    for loc in locations:
        if not isinstance(loc, dict):
            continue
        pdf_url = str(loc.get("url_for_pdf") or "").strip()
        if pdf_url.startswith(("http://", "https://")) and pdf_url not in seen:
            seen.add(pdf_url)
            urls.append(pdf_url)
    return urls
