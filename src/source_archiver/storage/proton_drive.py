"""Proton Drive storage backend powered by the local proton-drive CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..capture import sha256_file
from ..config import ProtonDriveConfig
from ..errors import SourceNotFoundError, StorageError
from ..models import UploadResult


def resolve_proton_drive_cli(configured: str | None = None) -> str | None:
    """Locate an executable proton-drive CLI binary."""
    candidates = [
        (configured or "").strip(),
        os.environ.get("PROTON_DRIVE_CLI", "").strip(),
        shutil.which("proton-drive") or "",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path.resolve())
    return None


def parse_proton_json(stdout: str) -> Any:
    """Parse JSON emitted by proton-drive, tolerating leading banner/status lines."""
    text = stdout.strip()
    if not text:
        return {}
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch in "{[":
            try:
                obj, _ = decoder.raw_decode(text[idx:])
                return obj
            except json.JSONDecodeError:
                continue
    raise StorageError(f"proton-drive returned non-JSON output: {text[:300]}")


def _run_proton(
    cli: str,
    args: list[str],
    *,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [cli, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _extract_share_url(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    direct = payload.get("url")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    url_access = payload.get("urlAccess")
    if isinstance(url_access, dict):
        nested = url_access.get("url")
        if isinstance(nested, str) and nested.strip():
            return nested.strip()
    return ""


class ProtonDriveStorage:
    """Upload archived source files to Proton Drive and mint public viewer URLs."""

    name = "proton"

    def __init__(self, config: ProtonDriveConfig) -> None:
        self.config = config

    def upload(
        self,
        local_path: str | Path,
        *,
        subdir: str = "",
        create_public_url: bool = True,
    ) -> UploadResult:
        cli = resolve_proton_drive_cli(self.config.cli_path)
        if not cli:
            raise StorageError(
                "proton-drive CLI not found; install proton-drive on PATH or set PROTON_DRIVE_CLI"
            )

        local_file = Path(local_path).expanduser().resolve()
        if not local_file.is_file():
            raise SourceNotFoundError(f"Archive file not found: {local_file}")

        target_folder = self.config.remote_root.rstrip("/")
        if subdir.strip("/"):
            for segment in subdir.strip("/").split("/"):
                if segment in {".", ".."}:
                    raise StorageError(f"Invalid Proton Drive subdir segment: {segment!r}")
                _run_proton(
                    cli,
                    ["filesystem", "create-folder", target_folder, segment, "--json"],
                    timeout=min(self.config.timeout_seconds, 60),
                )
                target_folder = f"{target_folder}/{segment}"

        upload_proc = _run_proton(
            cli,
            [
                "filesystem",
                "upload",
                "-f",
                "skip",
                "-d",
                "merge",
                "-t",
                str(local_file),
                target_folder,
                "--json",
            ],
            timeout=self.config.timeout_seconds,
        )
        if upload_proc.returncode != 0:
            detail = (upload_proc.stderr or upload_proc.stdout).strip()[:1000]
            raise StorageError(
                f"proton-drive upload failed (exit {upload_proc.returncode}): {detail}"
            )

        remote_path = f"{target_folder}/{local_file.name}"
        public_url = ""
        if create_public_url:
            public_url = self._ensure_viewer_url(cli, remote_path)

        return UploadResult(
            backend=self.name,
            uploaded=True,
            local_path=str(local_file),
            remote_path=remote_path,
            sha256=sha256_file(local_file),
            bytes=local_file.stat().st_size,
            public_url=public_url,
            cli=cli,
        )

    def _ensure_viewer_url(self, cli: str, remote_path: str) -> str:
        share_timeout = min(self.config.timeout_seconds, 60)
        share_proc = _run_proton(
            cli,
            ["sharing", "set-url", "--role", "viewer", remote_path, "--json"],
            timeout=share_timeout,
        )
        if share_proc.returncode == 0:
            try:
                url = _extract_share_url(parse_proton_json(share_proc.stdout))
                if url:
                    return url
            except StorageError:
                pass

        status_proc = _run_proton(
            cli,
            ["sharing", "status", remote_path, "--json"],
            timeout=share_timeout,
        )
        if status_proc.returncode == 0:
            try:
                return _extract_share_url(parse_proton_json(status_proc.stdout))
            except StorageError:
                return ""
        return ""
