from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from source_archiver.capture import capture_screenshot, capture_source, sha256_file
from source_archiver.config import ArchiveConfig
from source_archiver.errors import (
    CaptureError,
    ChallengeBlockedError,
    InvalidArgumentError,
    SourceNotFoundError,
)

FAKE_PDF = b"%PDF-1.7\n" + b"0" * 2048


def test_capture_local_file_writes_archive_and_metadata(tmp_path: Path) -> None:
    src = tmp_path / "study.pdf"
    src.write_bytes(FAKE_PDF)
    out = tmp_path / "archives"

    result = capture_source(
        str(src),
        output_dir=out,
        doi="10.1000/local-test",
        title="Local Study",
    )

    archive_file = Path(result.archive_path)
    metadata_file = Path(result.metadata_path)
    assert archive_file.is_file()
    assert metadata_file.is_file()
    assert result.capture_method == "local_copy"
    assert result.archive_kind == "pdf"
    assert result.sha256 == sha256_file(src)
    assert result.bytes == len(FAKE_PDF)

    meta = json.loads(metadata_file.read_text(encoding="utf-8"))
    assert meta["sha256"] == result.sha256
    assert meta["doi"] == "10.1000/local-test"


def test_missing_local_file_cleans_up_empty_dir(tmp_path: Path) -> None:
    out = tmp_path / "archives"
    with pytest.raises(SourceNotFoundError):
        capture_source(str(tmp_path / "does-not-exist.pdf"), output_dir=out)
    # Leaf archive dir must not be left behind
    assert list(out.rglob("*metadata.json")) == []
    leaf_dirs = [p for p in out.rglob("*") if p.is_dir() and not any(p.iterdir())]
    # Only parent YYYY/MM dirs may remain; no timestamped leaf dir
    assert all(len(d.name) <= 4 for d in leaf_dirs)


def test_capture_native_pdf_follows_citation_pdf_meta(tmp_path: Path) -> None:
    out = tmp_path / "archives"
    cfg = ArchiveConfig(output_dir=out)

    html_landing = (
        b"<html><head><meta name='citation_pdf_url' content='https://cdn.example.org/full.pdf'></head></html>"
    )

    def fake_fetch(url: str, *, headers, timeout, max_bytes):
        if url.endswith("/full.pdf"):
            return FAKE_PDF, "application/pdf", url
        return html_landing, "text/html", url

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch("source_archiver.capture.fetch_public_bytes", side_effect=fake_fetch),
    ):
        result = capture_source(
            "https://www.mdpi.com/2072-6643/15/1/100",
            config=cfg,
            tiers=("native_pdf",),
        )

    assert result.capture_method == "native_pdf"
    assert result.final_url == "https://cdn.example.org/full.pdf"
    assert Path(result.archive_path).read_bytes() == FAKE_PDF


def test_capture_falls_back_to_unpaywall_pdf(tmp_path: Path) -> None:
    out = tmp_path / "archives"
    cfg = ArchiveConfig(output_dir=out, unpaywall_email="ops@example.org")

    def fake_download(url: str, dest: Path, *, config):
        if "unpaywall-host" in url:
            dest.write_bytes(FAKE_PDF)
            return True, url
        return False, "not_pdf:text/html"

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch("source_archiver.capture.download_pdf", side_effect=fake_download),
        patch(
            "source_archiver.capture.fetch_unpaywall_pdf_urls",
            return_value=["https://unpaywall-host.example.org/paper.pdf"],
        ),
    ):
        result = capture_source(
            "https://publisher.example.org/article/1",
            config=cfg,
            doi="10.1000/oa",
            tiers=("native_pdf", "unpaywall_pdf"),
        )

    assert result.capture_method == "unpaywall_pdf"
    assert result.final_url == "https://unpaywall-host.example.org/paper.pdf"


def test_capture_falls_back_to_http_raw_html(tmp_path: Path) -> None:
    out = tmp_path / "archives"
    cfg = ArchiveConfig(output_dir=out)
    html_bytes = b"<html><body><article>Full open article text</article></body></html>"

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch(
            "source_archiver.capture.fetch_public_bytes",
            return_value=(html_bytes, "text/html", "https://example.org/final"),
        ),
    ):
        result = capture_source(
            "https://example.org/article",
            config=cfg,
            tiers=("http_raw",),
        )

    assert result.capture_method == "http_raw"
    assert result.archive_kind == "html"
    assert result.final_url == "https://example.org/final"
    assert Path(result.archive_path).read_bytes() == html_bytes


def test_capture_rejects_challenge_page_and_cleans_up(tmp_path: Path) -> None:
    out = tmp_path / "archives"
    cfg = ArchiveConfig(output_dir=out)
    challenge = b"<html><title>Just a moment...</title><body>cf-challenge</body></html>"

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch(
            "source_archiver.capture.fetch_public_bytes",
            return_value=(challenge, "text/html", "https://example.org/article"),
        ),
        pytest.raises(ChallengeBlockedError) as exc_info,
    ):
        capture_source("https://example.org/article", config=cfg, tiers=("http_raw",))

    assert exc_info.value.code == "challenge_blocked"
    assert len(exc_info.value.details["attempts"]) == 1
    assert list(out.rglob("*.html")) == []


def test_capture_unknown_tier_rejected(tmp_path: Path) -> None:
    with pytest.raises(InvalidArgumentError, match="Unknown capture tier"):
        capture_source(
            "https://example.org/article",
            output_dir=tmp_path,
            tiers=("html2svg",),
        )


def test_capture_screenshot_success_and_challenge_error(tmp_path: Path) -> None:
    out = tmp_path / "archives"
    cfg = ArchiveConfig(output_dir=out)
    fake_png = b"\x89PNG\r\n\x1a\n" + b"x" * 128

    def fake_shot(url: str, dest: Path, *, config, full_page, strip_overlays):
        dest.write_bytes(fake_png)
        return True, "chromium_screenshot:status=200,full_page=True", f"{url}?final=1", "Example Title"

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch("source_archiver.capture.capture_chromium_screenshot", side_effect=fake_shot),
    ):
        result = capture_screenshot("https://example.org/page", config=cfg, full_page=True)

    assert result.capture_method == "chromium_screenshot"
    assert result.archive_kind == "png"
    assert result.title == "Example Title"
    assert result.final_url == "https://example.org/page?final=1"
    assert Path(result.archive_path).read_bytes() == fake_png

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch(
            "source_archiver.capture.capture_chromium_screenshot",
            return_value=(False, "screenshot_blocked_challenge:title:just a moment", "https://example.org/page", ""),
        ),
        pytest.raises(ChallengeBlockedError),
    ):
        capture_screenshot("https://example.org/page", config=cfg)

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch(
            "source_archiver.capture.capture_chromium_screenshot",
            return_value=(False, "playwright_unavailable:missing", "https://example.org/page", ""),
        ),
        pytest.raises(CaptureError),
    ):
        capture_screenshot("https://example.org/page", config=cfg)


def test_europe_pmc_fallback_requires_both_ids_and_excludes_references(tmp_path):
    from source_archiver.jats import article
    from source_archiver.verify import verify

    title = "A trial of ginger supplementation"
    xml = (f'<article><front><article-meta><article-id pub-id-type="pmcid">PMC23</article-id>'
           f'<article-id pub-id-type="doi">10.1234/example</article-id>'
           f'<title-group><article-title>{title}</article-title></title-group>'
           '</article-meta></front><body><sec><title>Methods</title><p>'
           + 'We evaluated the trial. '*300 + '</p></sec><sec><title>Discussion</title>'
           '<p>Results showed there was <italic>no</italic> difference.</p></sec></body>'
           '<back>Unrelated article</back></article>').encode()
    src = "https://pmc.ncbi.nlm.nih.gov/articles/PMC23/"
    with patch("source_archiver.capture.validate_public_url"), patch(
            "source_archiver.capture.fetch_public_bytes", side_effect=[OSError(), (xml, "application/xml", src)]):
        capture = capture_source(src, title=title, doi="10.1234/example", output_dir=tmp_path,
                                 tiers=("pmc_bioc","europe_pmc"))
    assert capture.capture_method == "europe_pmc"
    text = tmp_path / "test.txt"
    assert verify(Path(capture.archive_path), title=title, doi=capture.doi, sha256=capture.sha256,
                  text_out=text)["coverage"] == "full"
    assert "no difference" in text.read_text() and "Unrelated" not in text.read_text()
    for pmc, doi in [("PMC25",capture.doi), ("PMC23","10.1234/other")]:
        with pytest.raises(CaptureError):
            article(xml, pmc, doi)
    with pytest.raises(CaptureError):
        article(b'<!ENTITY test "x">'+xml, "PMC23", capture.doi)
