from __future__ import annotations

import io
import json
from unittest.mock import patch

from source_archiver.pdf_discovery import (
    discover_candidate_pdf_urls,
    extract_meta_citation_pdf_url,
    fetch_unpaywall_pdf_urls,
    is_pmc_url,
    normalize_doi,
)


def test_normalize_doi_strips_resolver_prefix() -> None:
    assert normalize_doi("https://doi.org/10.1000/xyz123") == "10.1000/xyz123"
    assert normalize_doi("http://dx.doi.org/10.1000/xyz123") == "10.1000/xyz123"
    assert normalize_doi("  10.1000/xyz123 ") == "10.1000/xyz123"
    assert normalize_doi(None) == ""


def test_discover_candidate_pdf_urls_publishers() -> None:
    pmc = discover_candidate_pdf_urls("https://pmc.ncbi.nlm.nih.gov/articles/PMC9876543/")
    assert "https://pmc.ncbi.nlm.nih.gov/articles/PMC9876543/pdf/" in pmc
    assert is_pmc_url("https://pmc.ncbi.nlm.nih.gov/articles/PMC9876543/") is True

    arxiv = discover_candidate_pdf_urls("https://arxiv.org/abs/2401.12345v2")
    assert arxiv == ["https://arxiv.org/pdf/2401.12345v2.pdf"]

    biorxiv = discover_candidate_pdf_urls("https://www.biorxiv.org/content/10.1101/2024.01.01.123456v1")
    assert biorxiv == ["https://www.biorxiv.org/content/10.1101/2024.01.01.123456v1.full.pdf"]

    mdpi = discover_candidate_pdf_urls("https://www.mdpi.com/2072-6643/15/1/100")
    assert mdpi == ["https://www.mdpi.com/2072-6643/15/1/100/pdf"]

    frontiers = discover_candidate_pdf_urls(
        "https://www.frontiersin.org/articles/10.3389/fnut.2024.12345/full"
    )
    assert frontiers == ["https://www.frontiersin.org/articles/10.3389/fnut.2024.12345/pdf"]

    nature = discover_candidate_pdf_urls("https://www.nature.com/articles/s41598-024-00001-1")
    assert nature == ["https://www.nature.com/articles/s41598-024-00001-1.pdf"]

    bmc = discover_candidate_pdf_urls(
        "https://nutritionj.biomedcentral.com/articles/10.1186/s12937-024-00001-1",
        doi="10.1186/s12937-024-00001-1",
    )
    assert "https://nutritionj.biomedcentral.com/counter/pdf/10.1186/s12937-024-00001-1.pdf" in bmc
    assert "https://link.springer.com/content/pdf/10.1186/s12937-024-00001-1.pdf" in bmc


def test_discover_deduplicates_explicit_and_direct_pdf() -> None:
    url = "https://example.org/files/paper.pdf"
    urls = discover_candidate_pdf_urls(url, explicit_pdf_urls=[url, "https://cdn.example.org/paper.pdf"])
    assert urls == [url, "https://cdn.example.org/paper.pdf"]


def test_extract_meta_citation_pdf_url_handles_both_attribute_orders() -> None:
    html1 = '<head><meta name="citation_pdf_url" content="/download/paper.pdf"></head>'
    assert (
        extract_meta_citation_pdf_url(html1, "https://journal.example.org/article/1")
        == "https://journal.example.org/download/paper.pdf"
    )
    html2 = "<head><meta content='https://cdn.example.org/p.pdf' name='citation_pdf_url'></head>"
    assert (
        extract_meta_citation_pdf_url(html2, "https://journal.example.org/article/1")
        == "https://cdn.example.org/p.pdf"
    )


def test_fetch_unpaywall_pdf_urls_deduplicates_locations() -> None:
    payload = json.dumps(
        {
            "best_oa_location": {"url_for_pdf": "https://oa.example.org/best.pdf"},
            "oa_locations": [
                {"url_for_pdf": "https://oa.example.org/best.pdf"},
                {"url_for_pdf": "https://repo.example.org/alt.pdf"},
                {"url_for_pdf": None},
            ],
        }
    ).encode("utf-8")

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with (
        patch("source_archiver.pdf_discovery.validate_public_url", side_effect=lambda u: u),
        patch("source_archiver.pdf_discovery.public_urlopen", return_value=_FakeResp(payload)),
    ):
        urls = fetch_unpaywall_pdf_urls("10.1000/test", email="research@example.org")

    assert urls == ["https://oa.example.org/best.pdf", "https://repo.example.org/alt.pdf"]


def test_fetch_unpaywall_returns_empty_without_email() -> None:
    assert fetch_unpaywall_pdf_urls("10.1000/test", email=None) == []
