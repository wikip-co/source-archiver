from __future__ import annotations

from . import jats
from .capture import (
    capture_chromium_pdf,
    capture_chromium_screenshot,
    capture_screenshot,
    capture_source,
    sha256_file,
    slugify,
)
from .challenge import looks_like_challenge, match_challenge_marker
from .cli import main
from .config import ArchiveConfig, ProtonDriveConfig
from .errors import (
    CaptureError,
    ChallengeBlockedError,
    ConfigurationError,
    InvalidArgumentError,
    SourceArchiverError,
    SourceNotFoundError,
    StorageError,
    UnsafeURLError,
)
from .models import CaptureAttempt, CaptureResult, DiscoverResult, UploadResult
from .pdf_discovery import (
    discover_candidate_pdf_urls,
    extract_meta_citation_pdf_url,
    fetch_unpaywall_pdf_urls,
    is_pmc_url,
    normalize_doi,
)
from .storage.proton_drive import ProtonDriveStorage, resolve_proton_drive_cli
from .url_safety import (
    PublicRedirectHandler,
    make_playwright_route_guard,
    public_urlopen,
    validate_public_url,
)
from .verify import read_article, verify

__all__ = [
    "ArchiveConfig",
    "CaptureAttempt",
    "CaptureError",
    "CaptureResult",
    "ChallengeBlockedError",
    "ConfigurationError",
    "DiscoverResult",
    "InvalidArgumentError",
    "ProtonDriveConfig",
    "ProtonDriveStorage",
    "PublicRedirectHandler",
    "SourceArchiverError",
    "SourceNotFoundError",
    "StorageError",
    "UnsafeURLError",
    "UploadResult",
    "capture_chromium_pdf",
    "capture_chromium_screenshot",
    "capture_screenshot",
    "capture_source",
    "discover_candidate_pdf_urls",
    "extract_meta_citation_pdf_url",
    "fetch_unpaywall_pdf_urls",
    "is_pmc_url",
    "jats",
    "looks_like_challenge",
    "main",
    "make_playwright_route_guard",
    "match_challenge_marker",
    "normalize_doi",
    "public_urlopen",
    "read_article",
    "resolve_proton_drive_cli",
    "sha256_file",
    "slugify",
    "validate_public_url",
    "verify",
]
