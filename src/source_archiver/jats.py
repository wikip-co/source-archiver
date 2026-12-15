"""Bounded Europe PMC JATS articles. Keep XML immutable and omit the reference list."""

from xml.etree import ElementTree

from .errors import CaptureError


def article(raw: bytes, pmcid: str, doi: str) -> str:
    if b"<!ENTITY" in raw.upper() or b"\x00" in raw:
        raise CaptureError("Unsupported XML entities or encoding")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise CaptureError("Invalid JATS article") from exc
    meta = root.find("./front/article-meta")
    body = root.find("body")
    if root.tag != "article" or meta is None or body is None:
        raise CaptureError("Missing JATS article text")
    ids = {x.get("pub-id-type"): (x.text or "").strip() for x in meta.findall("article-id")}
    actual = ids.get("pmcid") or ids.get("pmc", "")
    if actual.isdecimal():
        actual = "PMC" + actual
    if (
        not doi
        or ids.get("doi", "").casefold() != doi.casefold()
        or not actual.startswith("PMC")
        or (pmcid and actual != pmcid)
    ):
        raise CaptureError("Europe PMC identity mismatch")
    parts = [meta.find("title-group/article-title"), meta.find("abstract"), body]

    # Preserve inline order, including superscripts and following text.
    def flatten(element):
        if element.tag in {"title", "p", "sec", "tr", "td"}:
            yield "\n"
        yield element.text or ""
        for child in element:
            yield from flatten(child)
            yield child.tail or ""

    return "\n".join("".join(flatten(part)) for part in parts if part is not None)
