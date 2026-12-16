import hashlib
import json

import pytest

from source_archiver.errors import CaptureError
from source_archiver.verify import verify


def test_archive_validates_identity_coverage_and_bytes(tmp_path):
    title = "A comparative study involving three groups"
    text = title + " Abstract Results " + "clinical finding " * 60
    path = tmp_path / "paper.html"
    path.write_text(text + "<script>" + "Discussion " * 1000 + "</script>")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert verify(path, title=title, doi="", sha256=digest)["coverage"] == "abstract_or_partial"
    with pytest.raises(CaptureError, match="identity"):
        verify(path, title="Mice fed synthetic control diets", doi="", sha256=digest)
    path.write_text("modified")
    with pytest.raises(CaptureError, match="checksum"):
        verify(path, title=title, doi="", sha256=digest)


def test_bioc(tmp_path):
    path = tmp_path / "paper.json"
    text = "10.1234/test Introduction Results " + "study finding " * 500 + "Discussion"
    path.write_text(json.dumps([{"documents": [{"passages": [{"text": text}]}]}]))
    out = tmp_path / "paper.txt"
    result = verify(path, title="", doi="10.1234/test", sha256=hashlib.sha256(path.read_bytes()).hexdigest(), text_out=out)
    assert result["coverage"] == "full" and text == out.read_text()


def test_doi_in_unrelated_document_is_not_enough(tmp_path):
    path = tmp_path / "other.html"
    path.write_text("A different paper citing 10.1111/example. Results " + "outcome " * 1000)
    with pytest.raises(CaptureError, match="unrelated"):
        verify(path, title="Specific results from multiple clinical trials", doi="10.1111/example",
               sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_pmc_fallback_checks_both_identifiers(monkeypatch, tmp_path):
    from source_archiver import capture
    pmc = "PMC12345678"
    url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/"
    monkeypatch.setattr(capture, "validate_public_url", lambda u: u)

    def fake(api, **kwargs):
        assert api.endswith("/PMC12345678/unicode")
        passages = [{"infons": {"article-id_doi": "10.1234/abc"}, "text": "Trial"}]
        return json.dumps([{"documents": [{"id": pmc, "passages": passages}]}]).encode(), "application/json", api

    monkeypatch.setattr(capture, "fetch_public_bytes", fake)
    for doi, link in [("10.1234/other", url), ("10.1234/abc", "https://example.org/articles/PMC12345678/")]:
        with pytest.raises(CaptureError):
            capture.capture_source(link, output_dir=tmp_path, doi=doi, tiers=["pmc_bioc"])
    result = capture.capture_source(url, output_dir=tmp_path, doi="10.1234/ABC", tiers=["pmc_bioc"])
    assert result.capture_method == "pmc_bioc" and result.archive_kind == "json"


def test_long_abstract_never_upgraded(tmp_path):
    paper = tmp_path/"source.abstract"
    abstract = "Methods Results " + "Study evidence. " * 500 + "Discussion"
    paper.write_text(json.dumps(dict(title="Paper", doi="10.1000/abc", text=abstract)))
    digest = hashlib.sha256(paper.read_bytes()).hexdigest()
    result = verify(paper, title="Paper", doi="10.1000/abc", sha256=digest, text_out=tmp_path/"body")
    assert result["coverage"] == "abstract" and (tmp_path/"body").read_text() == abstract
    with pytest.raises(CaptureError):
        verify(paper, title="Paper", doi="10.1000/other", sha256=digest)


@pytest.mark.parametrize("status,delay,count", [(503, "1", 2), (429, "60", 1), (403, "1", 1)])
def test_bounded_retry(status, delay, count):
    from unittest.mock import patch
    from urllib.error import HTTPError

    from source_archiver.capture import fetch_public_bytes
    url = "https://example.org/article"
    error = HTTPError(url, status, "failed", {"Retry-After": delay}, None)
    with patch("source_archiver.capture.validate_public_url"), patch("time.sleep"), \
            patch("source_archiver.capture.public_urlopen", side_effect=error) as fetch, pytest.raises(HTTPError):
        fetch_public_bytes(url, headers={})
    assert fetch.call_count == count


@pytest.mark.parametrize("boundary", ["## References", "Full text loading..."])
def test_abstract_with_long_reference_list_is_incomplete(tmp_path, boundary):
    path = tmp_path / "browser.md"
    lead = "10.1234/test Abstract Introduction " + "Findings in the summary. " * 90 + "Discussion."
    path.write_text(lead + " " + boundary + " Published work and external links. " * 500)
    result = verify(path, title="", doi="10.1234/test", sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert result["coverage"] == "abstract_or_partial"
    path.write_text(lead + " Results " + "Actual trial results. " * 300 + " Discussion. " + boundary)
    result = verify(path, title="", doi="10.1234/test", sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert result["coverage"] == "full"
