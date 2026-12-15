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
