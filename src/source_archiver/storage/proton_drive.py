"""Proton Drive storage backend powered by the local proton-drive CLI."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import replace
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
        str(Path.home() / "Projects/proton-sdk/cli/release/proton-drive"),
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
    raise StorageError("proton-drive returned non-JSON output")


def _run_proton(
    cli: str,
    args: list[str],
    *,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [cli, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        subcmd = " ".join(args[:2]) if args else "command"
        raise StorageError(f"proton-drive {subcmd} timed out after {timeout}s") from exc
    except OSError as exc:
        raise StorageError(f"proton-drive execution failed: {exc}") from exc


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
                try:
                    folder_proc = _run_proton(
                        cli,
                        ["filesystem", "create-folder", target_folder, segment, "--json"],
                        timeout=min(self.config.timeout_seconds, 60),
                    )
                except subprocess.TimeoutExpired as exc:
                    raise StorageError("proton-drive create-folder timed out") from exc
                if folder_proc.returncode != 0:
                    combined = f"{folder_proc.stdout or ''}\n{folder_proc.stderr or ''}".lower()
                    if "already exists" not in combined:
                        raise StorageError(
                            f"proton-drive create-folder failed for {segment!r} (exit {folder_proc.returncode})"
                        )
                target_folder = f"{target_folder}/{segment}"

        try:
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
        except subprocess.TimeoutExpired as exc:
            raise StorageError("proton-drive upload timed out") from exc
        if upload_proc.returncode != 0:
            raise StorageError(
                f"proton-drive upload failed (exit {upload_proc.returncode})"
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
        try:
            share_proc = _run_proton(
                cli,
                ["sharing", "set-url", "--role", "viewer", remote_path, "--json"],
                timeout=share_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise StorageError("proton-drive sharing set-url timed out") from exc
        if share_proc.returncode == 0:
            try:
                url = _extract_share_url(parse_proton_json(share_proc.stdout))
                if url:
                    return url
            except StorageError:
                pass

        try:
            status_proc = _run_proton(
                cli,
                ["sharing", "status", remote_path, "--json"],
                timeout=share_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise StorageError("proton-drive sharing status timed out") from exc
        if status_proc.returncode == 0:
            try:
                return _extract_share_url(parse_proton_json(status_proc.stdout))
            except StorageError:
                return ""
        return ""

    def share_verified_pdf(self, path: Path, expected: str) -> UploadResult:
        """Share only a snapshot whose bytes match the approved and remote copies."""
        if not re.fullmatch(r"[a-f0-9]{64}", expected) or path.suffix.lower() != ".pdf":
            raise StorageError("Expected a PDF and lowercase SHA-256")
        root = self.config.remote_root.rstrip("/")
        if not root.startswith("/my-files/") or any(x in {"", ".", ".."} for x in root.split("/")[1:]):
            raise StorageError("Choose a specific Proton archive folder")
        with tempfile.TemporaryDirectory() as work:
            snapshot = Path(work) / (expected + ".pdf")
            shutil.copyfile(path, snapshot)
            with snapshot.open("rb") as stream:
                if stream.read(5) != b"%PDF-" or sha256_file(snapshot) != expected:
                    raise StorageError("Approved PDF does not match")
            result = self.upload(snapshot, create_public_url=False)
            remote = result.remote_path
            back = Path(work) / "readback"
            back.mkdir()
            try:
                proc = _run_proton(
                    result.cli,
                    ["filesystem", "download", "-f", "skip", "-d", "merge", remote, str(back), "--json"],
                    timeout=self.config.timeout_seconds,
                )
            except subprocess.TimeoutExpired as exc:
                raise StorageError("proton-drive download timed out") from exc
            copy = back / snapshot.name
            if proc.returncode or not copy.is_file() or sha256_file(copy) != expected:
                raise StorageError("Proton readback failed or differs from the approved PDF")

            def status():
                try:
                    response = _run_proton(result.cli, ["sharing", "status", remote, "--json"], timeout=60)
                except subprocess.TimeoutExpired as exc:
                    raise StorageError("proton-drive sharing status timed out") from exc
                if response.returncode:
                    raise StorageError("Cannot confirm Proton link status")
                # The SDK returns undefined for nodes without a shareId.
                if response.stdout.strip() == "undefined":
                    return None
                payload = parse_proton_json(response.stdout)
                if not isinstance(payload, dict) or "members" not in payload:
                    raise StorageError("Unrecognized sharing status")
                return payload.get("urlAccess")

            access = status()
            if access is None:
                try:
                    proc = _run_proton(
                        result.cli,
                        ["sharing", "set-url", "--role", "viewer", remote, "--json"],
                        timeout=60,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise StorageError("proton-drive sharing set-url timed out") from exc
                if proc.returncode:
                    raise StorageError("Proton viewer link creation failed. Check status before retrying")
                access = status()
            if (not isinstance(access, dict) or access.get("role") != "viewer"
                    or access.get("customPassword") or access.get("expiration")
                    or not re.fullmatch(r"https://drive[.]proton[.]me/urls/[A-Za-z0-9_-]+#[A-Za-z0-9_-]+",
                                        access.get("url") or "")):
                raise StorageError("Cannot confirm a permanent public viewer URL")
            return replace(result, local_path=str(path.resolve()), public_url=access["url"])
