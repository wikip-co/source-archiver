from __future__ import annotations

from typing import Any


class SourceArchiverError(Exception):
    """Base error for source-archiver operations."""

    code: str = "source_archiver_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.details = details or {}


class ConfigurationError(SourceArchiverError):
    code = "configuration_error"


class InvalidArgumentError(SourceArchiverError):
    code = "invalid_argument"


class UnsafeURLError(SourceArchiverError):
    code = "unsafe_url"


class SourceNotFoundError(SourceArchiverError):
    code = "source_not_found"


class ChallengeBlockedError(SourceArchiverError):
    code = "challenge_blocked"


class CaptureError(SourceArchiverError):
    code = "capture_error"


class StorageError(SourceArchiverError):
    code = "storage_error"
