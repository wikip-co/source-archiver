"""Regression tests for AUD-008 and AUD-025 audit findings in source-archiver."""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

import source_archiver
from source_archiver.capture import _create_archive_dir, capture_source
from source_archiver.cli import main
from source_archiver.config import ArchiveConfig, ProtonDriveConfig
from source_archiver.errors import CaptureError, SourceNotFoundError, StorageError
from source_archiver.pdf_discovery import normalize_doi
from source_archiver.storage.proton_drive import ProtonDriveStorage
from source_archiver.verify import read_article, verify

FAKE_PDF = b"%PDF-1.7\n" + b"0" * 4096


def test_html_verify_preserves_block_level_newlines(tmp_path: Path) -> None:
    title = "Effects of Curcumin in Male Wistar Rats"
    html = (
        "<html><head><title>Paper</title><script>var hidden = 1;</script></head><body>"
        f"<article><h1>{title}</h1>"
        "<section><h2>Abstract</h2><p>Male Wistar rats were treated with curcumin for 8 weeks.<br/>"
        "Results showed reduced liver inflammation and oxidative stress across all groups. "
        + "Detailed animal study findings in Wistar rats. " * 25
        + "</p></section>"
        "<div><h2>References</h2><ol>"
        "<li>Doe et al. Systematic review and meta-analysis of randomized controlled trials in humans.</li>"
        "</ol></div>"
        "<blockquote>Summary quote</blockquote>"
        "<table><tr><td>Group A</td><td>12.5</td></tr></table>"
        "</article></body></html>"
    )
    archive = tmp_path / "article.html"
    archive.write_text(html, encoding="utf-8")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    out = tmp_path / "extracted.txt"

    result = verify(archive, title=title, doi="", sha256=digest, text_out=out)
    assert result["sha256"] == digest

    extracted = out.read_text(encoding="utf-8")
    lines = extracted.splitlines()
    assert len(lines) >= 6
    assert title in lines
    assert "References" in lines
    assert "hidden" not in extracted
    # No messy double spaces inside lines
    assert all("  " not in line for line in lines)


def test_verify_detects_challenge_markers_in_pdf_and_json(tmp_path: Path) -> None:
    pdf_path = tmp_path / "blocked.pdf"
    pdf_path.write_bytes(FAKE_PDF)
    fake_proc = subprocess.CompletedProcess(
        ["pdftotext"],
        0,
        b"Just a moment... Verify you are human before accessing this article.",
        b"",
    )
    with (
        patch("source_archiver.verify.subprocess.run", return_value=fake_proc),
        pytest.raises(CaptureError, match="interstitial"),
    ):
        read_article(pdf_path)

    bioc_path = tmp_path / "blocked.json"
    bioc_path.write_text(
        json.dumps([{"documents": [{"passages": [{"text": "Checking your browser before accessing..."}]}]}]),
        encoding="utf-8",
    )
    with pytest.raises(CaptureError, match="interstitial"):
        read_article(bioc_path)


def test_verify_case_insensitive_abstract_and_xml_suffixes(tmp_path: Path) -> None:
    abstract_text = "Methods and Results: " + "Clinical evidence from this trial. " * 20
    abs_path = tmp_path / "RECORD.ABSTRACT"
    abs_path.write_text(
        json.dumps({"title": "Trial Paper", "doi": "10.1000/case", "text": abstract_text}),
        encoding="utf-8",
    )
    res = verify(
        abs_path,
        title="Trial Paper",
        doi="10.1000/case",
        sha256=hashlib.sha256(abs_path.read_bytes()).hexdigest(),
    )
    assert res["coverage"] == "abstract"

    xml_title = "Clinical Trial of Ginger Supplementation"
    xml_body = (
        '<article><front><article-meta>'
        '<article-id pub-id-type="pmcid">PMC99</article-id>'
        '<article-id pub-id-type="doi">10.1000/xmlcase</article-id>'
        f'<title-group><article-title>{xml_title}</article-title></title-group>'
        '</article-meta></front><body><sec><title>Results</title><p>'
        + "Detailed findings from the trial. " * 40
        + "</p></sec></body></article>"
    ).encode("utf-8")
    xml_path = tmp_path / "ARTICLE.XML"
    xml_path.write_bytes(xml_body)
    xml_res = verify(
        xml_path,
        title=xml_title,
        doi="10.1000/xmlcase",
        sha256=hashlib.sha256(xml_body).hexdigest(),
    )
    assert xml_res["chars"] > 650


def test_verify_missing_and_corrupt_archives_raise_structured_errors(
    tmp_path: Path, capsys
) -> None:
    missing = tmp_path / "missing.html"
    with pytest.raises(SourceNotFoundError):
        verify(missing, title="Missing", doi="", sha256="0" * 64)

    # CLI verify against metadata pointing to a missing archive must emit source_not_found
    meta_path = tmp_path / "metadata.json"
    meta_path.write_text(
        json.dumps(
            {
                "archive_filename": "missing.html",
                "title": "Missing",
                "doi": "",
                "sha256": "0" * 64,
            }
        ),
        encoding="utf-8",
    )
    code = main(["verify", str(meta_path), "--compact"])
    err_payload = json.loads(capsys.readouterr().err)
    assert code == 1
    assert err_payload["code"] == "source_not_found"

    # Corrupt BioC JSON returns CaptureError / capture_error (not unexpected_error)
    corrupt_json = tmp_path / "corrupt.json"
    corrupt_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(CaptureError, match="Invalid BioC JSON"):
        verify(
            corrupt_json,
            title="Corrupt",
            doi="",
            sha256=hashlib.sha256(corrupt_json.read_bytes()).hexdigest(),
        )

    # Corrupt .abstract JSON returns CaptureError
    corrupt_abs = tmp_path / "corrupt.abstract"
    corrupt_abs.write_text("{bad json", encoding="utf-8")
    with pytest.raises(CaptureError, match="Invalid abstract"):
        verify(
            corrupt_abs,
            title="Corrupt",
            doi="10.1000/x",
            sha256=hashlib.sha256(corrupt_abs.read_bytes()).hexdigest(),
        )


def test_concurrent_archive_dirs_are_unique_within_same_second(tmp_path: Path) -> None:
    fixed_now = datetime(2026, 6, 15, 12, 30, 45, tzinfo=UTC)
    dir1 = _create_archive_dir(tmp_path, fixed_now, "10-1000-test")
    dir2 = _create_archive_dir(tmp_path, fixed_now, "10-1000-test")
    assert dir1 != dir2
    assert dir1.is_dir() and dir2.is_dir()
    assert dir1.name.startswith("20260615T123045Z-10-1000-test-")
    assert dir2.name.startswith("20260615T123045Z-10-1000-test-")


def test_prefer_chromium_for_pmc_prioritizes_chromium_tier(tmp_path: Path) -> None:
    pmc_url = "https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/"
    call_order: list[str] = []

    def fake_download(url: str, dest: Path, *, config):
        call_order.append("native_pdf")
        return False, "not_pdf"

    def fake_chromium(url: str, dest: Path, *, config, strip_overlays: bool = True):
        call_order.append("chromium_pdf")
        dest.write_bytes(FAKE_PDF)
        return True, "chromium_pdf:status=200", url

    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch("source_archiver.capture.download_pdf", side_effect=fake_download),
        patch("source_archiver.capture.capture_chromium_pdf", side_effect=fake_chromium),
    ):
        res = capture_source(
            pmc_url,
            config=ArchiveConfig(output_dir=tmp_path),
            prefer_chromium_for_pmc=True,
        )

    assert res.capture_method == "chromium_pdf"
    assert call_order == ["chromium_pdf"]

    # Also verify custom tiers with chromium_pdf first are NOT demoted
    call_order.clear()
    with (
        patch("source_archiver.capture.validate_public_url", side_effect=lambda u: u),
        patch("source_archiver.capture.download_pdf", side_effect=fake_download),
        patch("source_archiver.capture.capture_chromium_pdf", side_effect=fake_chromium),
    ):
        res2 = capture_source(
            pmc_url,
            config=ArchiveConfig(output_dir=tmp_path),
            tiers=("chromium_pdf", "native_pdf", "http_raw"),
            prefer_chromium_for_pmc=True,
        )
    assert res2.capture_method == "chromium_pdf"
    assert call_order == ["chromium_pdf"]


def test_pmc_bioc_normalizes_numeric_id_and_prefixed_doi(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from source_archiver import capture

    url = "https://pmc.ncbi.nlm.nih.gov/articles/PMC12345678/"
    monkeypatch.setattr(capture, "validate_public_url", lambda u: u)

    def fake_fetch(api: str, **kwargs):
        passages = [{"infons": {"article-id_doi": "https://doi.org/10.1234/abc."}, "text": "Trial"}]
        # Numeric doc id without PMC prefix
        payload = json.dumps([{"documents": [{"id": "12345678", "passages": passages}]}]).encode()
        return payload, "application/json", api

    monkeypatch.setattr(capture, "fetch_public_bytes", fake_fetch)
    res = capture.capture_source(url, output_dir=tmp_path, doi="doi:10.1234/ABC", tiers=["pmc_bioc"])
    assert res.capture_method == "pmc_bioc"


def test_normalize_doi_canonicalizes_prefixes_suffixes_and_parens() -> None:
    assert normalize_doi("doi:10.1000/xyz123.") == "10.1000/xyz123"
    assert normalize_doi("DOI: 10.3389/fnut.2024.12345/full") == "10.3389/fnut.2024.12345"
    assert normalize_doi("https://doi.org/10.1000/paper/abstract?x=1") == "10.1000/paper"
    assert normalize_doi("https://doi.org/10.1000/paper.pdf") == "10.1000/paper"
    # Balanced parens preserved; unbalanced trailing paren stripped
    assert normalize_doi("10.1016/S0140-6736(20)30183-5") == "10.1016/S0140-6736(20)30183-5"
    assert normalize_doi("10.1016/S0140-6736(20)30183-5).") == "10.1016/S0140-6736(20)30183-5"


def test_proton_drive_checks_create_folder_and_wraps_timeout(tmp_path: Path) -> None:
    fake_bin = tmp_path / "proton-drive"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    local_file = tmp_path / "paper.pdf"
    local_file.write_bytes(FAKE_PDF)

    storage = ProtonDriveStorage(
        ProtonDriveConfig(remote_root="/my-files/archives", cli_path=str(fake_bin))
    )

    # Non-zero create-folder without "already exists" must fail with StorageError
    with (
        patch(
            "source_archiver.storage.proton_drive._run_proton",
            return_value=subprocess.CompletedProcess(["proton-drive"], 1, "", "permission denied"),
        ),
        pytest.raises(StorageError, match="create-folder failed"),
    ):
        storage.upload(local_file, subdir="2026/06")

    # TimeoutExpired from subprocess.run must be wrapped into StorageError
    with (
        patch(
            "source_archiver.storage.proton_drive.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["proton-drive"], 60),
        ),
        pytest.raises(StorageError, match="timed out"),
    ):
        storage.upload(local_file, subdir="2026")


def test_public_exports_include_verify_and_jats() -> None:
    assert "verify" in source_archiver.__all__
    assert "jats" in source_archiver.__all__
    assert source_archiver.verify is verify
    assert hasattr(source_archiver.jats, "article")
