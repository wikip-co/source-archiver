"""Independently check content, identity and coverage of a scholarly capture."""
import hashlib
import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

from .challenge import match_challenge_marker
from .errors import CaptureError


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def read_article(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            return subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                                  timeout=40, capture_output=True, check=True).stdout.decode()
        except (OSError, subprocess.SubprocessError) as exc:
            raise CaptureError("PDF extraction failed. Install Poppler and check the file.") from exc
    raw = path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".md":
        if match_challenge_marker(raw):
            raise CaptureError("Capture contains an interstitial")
        return raw
    if suffix == ".json":
        passages = json.loads(raw)[0]["documents"][0]["passages"]
        return "\n".join(p["text"] for p in passages)
    if suffix not in (".html", ".htm"):
        raise CaptureError("Unsupported research archive format")
    if match_challenge_marker(raw):
        raise CaptureError("Capture contains an interstitial")
    reader = VisibleText()
    reader.feed(raw)
    return " ".join(reader.parts)


# @lat: [[lat.md/operation#Preserve an evidence copy]]
def verify(path: Path, *, title: str, doi: str, sha256: str, text_out: Path | None = None) -> dict:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != sha256:
        raise CaptureError("Archive checksum mismatch")
    if path.suffix == ".abstract":
        # An abstract never qualifies as full text, irrespective of length or headings.
        abstract = json.loads(path.read_text())
        if (abstract.get("doi") != doi or abstract.get("title") != title or not doi or not title
                or not isinstance(abstract.get("text"), str) or not 300 <= len(abstract["text"].strip()) <= 12000
                or match_challenge_marker(abstract["text"])):
            raise CaptureError("Invalid abstract snapshot")
        raw = abstract["text"]
        if text_out:
            with text_out.open("x", encoding="utf-8") as out:
                out.write(raw)
        return {"sha256": digest, "coverage": "abstract", "chars": len(raw)}
    if path.suffix == ".xml":
        from .jats import article
        raw = article(path.read_bytes(), "", doi)
    else:
        raw = read_article(path)
    text = " ".join(raw.split())
    lead = text[:6000].lower()
    words = set(re.findall(r"\w{4,}", title.lower()))
    overlap = len(words.intersection(re.findall(r"\w{4,}", lead))) / max(1, len(words))
    doi_match = bool(doi and re.search(re.escape(doi.lower()) + r"(?![a-z0-9])", lead))
    if doi_match and len(words) >= 5 and overlap < .5:
        raise CaptureError("DOI appears in an unrelated document")
    if not doi_match and (len(words) < 3 or overlap < .8):
        raise CaptureError("Cannot confirm article identity in archive")
    if len(text) < 650 or not re.search(r"\b(abstract|results|conclusions?|findings|summary)\b", text, re.I):
        raise CaptureError("Insufficient article content")
    preview = re.search(r"preview of subscription content|access to this article|purchase access|get access", lead)
    # A publisher can expose the abstract followed by a loading widget and
    # hundreds of links to references. Count only the article before that tail.
    article = re.split(r"(?:#{1,6}\s+References\b|\bFull text loading[.]{3})", text,
                       maxsplit=1, flags=re.I)[0]
    full = (len(article) > 6000 and not preview and
            re.search(r"\bdiscussion\b", article[1800:], re.I) and
            re.search(r"\b(methods|results|introduction|materials)\b", article, re.I))
    if text_out:
        if text_out.exists():
            raise CaptureError("Refusing to overwrite existing extraction")
        with text_out.open("x", encoding="utf-8") as out:
            out.write(raw)
    return {"sha256": digest, "coverage": "full" if full else "abstract_or_partial",
            "title_overlap": round(overlap, 3), "doi_in_text": doi_match, "chars": len(text)}
