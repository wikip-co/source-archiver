from __future__ import annotations

import pytest

from source_archiver.challenge import looks_like_challenge, match_challenge_marker


@pytest.mark.parametrize(
    ("content", "title", "expected_prefix"),
    [
        ("<html><body><div id='cf-challenge'>Checking</div></body></html>", "", "body:"),
        (b"<html><title>Just a moment...</title><body>Enable JavaScript and cookies to continue</body></html>", "Just a moment...", "title:"),
        ("<html><body><script src='https://google.com/recaptcha/challengepage'></script></body></html>", "", "body:"),
        ("<html><body><h1>Attention Required! | Cloudflare</h1></body></html>", "", "body:"),
        ("<html><body>Please complete px-captcha</body></html>", "", "body:"),
        (b"<h1>Cookies must be enabled</h1><p>Enable cookies for PubMed</p>", "", "body:"),
        ("<html><body>normal body</body></html>", "Verify you are human", "title:"),
    ],
)
def test_detects_known_challenge_pages(
    content: bytes | str, title: str, expected_prefix: str
) -> None:
    marker = match_challenge_marker(content, title=title)
    assert marker is not None
    assert marker.startswith(expected_prefix)
    assert looks_like_challenge(content, title=title) is True


def test_clean_scholarly_article_not_flagged() -> None:
    article = (
        "<html><head><title>Effects of Dietary Polyphenols in Randomized Trials</title></head>"
        "<body><article><h1>Abstract</h1>"
        "<p>Background: Polyphenols were evaluated across 120 participants over 12 weeks.</p>"
        "</article></body></html>"
    )
    assert match_challenge_marker(article, title="Effects of Dietary Polyphenols") is None
    assert looks_like_challenge(article) is False
