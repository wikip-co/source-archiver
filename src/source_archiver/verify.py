"""Independently check content, identity and coverage of a scholarly capture."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

from .challenge import match_challenge_marker
from .errors import CaptureError, SourceNotFoundError

_HIDDEN_TAGS = frozenset({"script", "style", "noscript", "svg"})
_BLOCK_TAGS = frozenset({
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "div",
    "li",
    "section",
    "article",
    "tr",
    "br",
    "blockquote",
    "header",
    "footer",
    "main",
    "aside",
    "pre",
    "dt",
    "dd",
    "figcaption",
    "table",
    "hr",
})
_CELL_TAGS = frozenset({"td", "th"})


class VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        lowered = tag.lower()
        if lowered in _HIDDEN_TAGS:
            self.hidden += 1
        elif not self.hidden:
            if lowered in _BLOCK_TAGS:
                self.parts.append("\n")
            elif lowered in _CELL_TAGS:
                self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs) -> None:
        lowered = tag.lower()
        if not self.hidden and lowered in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in _HIDDEN_TAGS:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden:
            if lowered in _BLOCK_TAGS:
                self.parts.append("\n")
            elif lowered in _CELL_TAGS:
                self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)

    def get_text(self) -> str:
        raw_text = "".join(self.parts)
        lines = [" ".join(line.split()) for line in raw_text.splitlines()]
        return "\n".join(line for line in lines if line)


def read_article(path: Path) -> str:
    if not path.exists():
        raise SourceNotFoundError(f"Archive file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            text = subprocess.run(
                ["pdftotext", "-enc", "UTF-8", str(path), "-"],
                timeout=40,
                capture_output=True,
                check=True,
            ).stdout.decode("utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError) as exc:
            raise CaptureError("PDF extraction failed. Install Poppler and check the file.") from exc
        if match_challenge_marker(text):
            raise CaptureError("Capture contains an interstitial")
        return text
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise SourceNotFoundError(f"Archive file not found: {path}") from exc
    except OSError as exc:
        raise CaptureError(f"Could not read archive file: {path}") from exc
    if suffix == ".md":
        if match_challenge_marker(raw):
            raise CaptureError("Capture contains an interstitial")
        return raw
    if suffix == ".json":
        try:
            passages = json.loads(raw)[0]["documents"][0]["passages"]
            text = "\n".join(p["text"] for p in passages)
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise CaptureError("Invalid BioC JSON archive") from exc
        if match_challenge_marker(text):
            raise CaptureError("Capture contains an interstitial")
        return text
    if suffix not in (".html", ".htm"):
        raise CaptureError("Unsupported research archive format")
    if match_challenge_marker(raw):
        raise CaptureError("Capture contains an interstitial")
    reader = VisibleText()
    reader.feed(raw)
    return reader.get_text()


def _write_text_out(text_out: Path, content: str) -> None:
    if text_out.exists():
        raise CaptureError("Refusing to overwrite existing extraction")
    try:
        with text_out.open("x", encoding="utf-8") as out:
            out.write(content)
    except FileExistsError as exc:
        raise CaptureError("Refusing to overwrite existing extraction") from exc
    except OSError as exc:
        raise CaptureError(f"Could not write extracted text: {exc}") from exc


# @lat: [[lat.md/operation#Preserve an evidence copy]]
def verify(path: Path, *, title: str, doi: str, sha256: str, text_out: Path | None = None) -> dict:
    try:
        raw_bytes = path.read_bytes()
    except FileNotFoundError as exc:
        raise SourceNotFoundError(f"Archive file not found: {path}") from exc
    except OSError as exc:
        raise CaptureError(f"Could not read archive file: {path}") from exc
    digest = hashlib.sha256(raw_bytes).hexdigest()
    if digest != sha256:
        raise CaptureError("Archive checksum mismatch")
    suffix = path.suffix.lower()
    if suffix == ".abstract":
        # An abstract never qualifies as full text, irrespective of length or headings.
        try:
            abstract = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise CaptureError("Invalid abstract snapshot") from exc
        if (
            not isinstance(abstract, dict)
            or abstract.get("doi") != doi
            or abstract.get("title") != title
            or not doi
            or not title
            or not isinstance(abstract.get("text"), str)
            or not 300 <= len(abstract["text"].strip()) <= 12000
            or match_challenge_marker(abstract["text"])
        ):
            raise CaptureError("Invalid abstract snapshot")
        raw = abstract["text"]
        if text_out:
            _write_text_out(text_out, raw)
        return {"sha256": digest, "coverage": "abstract", "chars": len(raw)}
    if suffix == ".xml":
        from .jats import article
        raw = article(raw_bytes, "", doi)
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
        _write_text_out(text_out, raw)
    return {"sha256": digest, "coverage": "full" if full else "abstract_or_partial",
            "title_overlap": round(overlap, 3), "doi_in_text": doi_match, "chars": len(text)}
