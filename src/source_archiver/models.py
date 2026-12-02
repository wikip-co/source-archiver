from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class CaptureAttempt:
    method: str
    url: str
    ok: bool
    detail: str
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class UploadResult:
    backend: str
    uploaded: bool
    local_path: str
    remote_path: str
    sha256: str
    bytes: int
    public_url: str = ""
    cli: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class CaptureResult:
    archived_at: str
    requested_source: str
    final_url: str
    archive_path: str
    archive_filename: str
    archive_kind: str
    capture_method: str
    bytes: int
    sha256: str
    metadata_path: str
    doi: str = ""
    title: str = ""
    content_type: str = ""
    attempts: list[CaptureAttempt] = field(default_factory=list)
    upload: UploadResult | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "archived_at": self.archived_at,
            "requested_source": self.requested_source,
            "final_url": self.final_url,
            "archive_path": self.archive_path,
            "archive_filename": self.archive_filename,
            "archive_kind": self.archive_kind,
            "capture_method": self.capture_method,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "metadata_path": self.metadata_path,
            "doi": self.doi,
            "title": self.title,
            "content_type": self.content_type,
            "attempts": [attempt.to_dict() for attempt in self.attempts],
        }
        if self.upload is not None:
            payload["upload"] = self.upload.to_dict()
        return payload


@dataclass(frozen=True, slots=True)
class DiscoverResult:
    source_url: str
    doi: str
    candidate_urls: list[str]
    unpaywall_urls: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
