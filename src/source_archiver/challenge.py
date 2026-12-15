"""Detection for anti-bot challenges, captchas, and interstitial pages."""

from __future__ import annotations

CHALLENGE_MARKERS: tuple[str, ...] = (
    "recaptchachallengepageui",
    "google.com/recaptcha/challengepage",
    "javascript is required to open this file directly",
    "cf-challenge",
    "challenge-platform",
    "just a moment...",
    "verify you are human",
    "attention required! | cloudflare",
    "access denied | cloudflare",
    "enable javascript and cookies to continue",
    "checking your browser before accessing",
    "<h1>cookies must be enabled</h1>",
    "ddos-guard",
    "perimeterx",
    "px-captcha",
    "are you a robot?",
    "bot verification",
)

CHALLENGE_TITLE_MARKERS: tuple[str, ...] = (
    "just a moment",
    "attention required",
    "access denied",
    "verify you are human",
    "are you a robot",
    "human verification",
    "security check",
)


def match_challenge_marker(
    content: bytes | str,
    *,
    title: str = "",
    sample_limit: int = 16384,
) -> str | None:
    """Return the first matching anti-bot/challenge marker, or None if clean."""
    lowered_title = title.strip().lower()
    if lowered_title:
        for marker in CHALLENGE_TITLE_MARKERS:
            if marker in lowered_title:
                return f"title:{marker}"

    if isinstance(content, bytes):
        sample = content[:sample_limit].decode("utf-8", errors="ignore").lower()
    else:
        sample = content[:sample_limit].lower()

    for marker in CHALLENGE_MARKERS:
        if marker in sample:
            return f"body:{marker}"
    return None


def looks_like_challenge(
    content: bytes | str,
    *,
    title: str = "",
    sample_limit: int = 16384,
) -> bool:
    """Return True if the page looks like an anti-bot challenge or interstitial."""
    return match_challenge_marker(content, title=title, sample_limit=sample_limit) is not None
