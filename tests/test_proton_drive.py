from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from source_archiver.config import ProtonDriveConfig
from source_archiver.errors import ConfigurationError, SourceNotFoundError, StorageError
from source_archiver.storage.proton_drive import (
    ProtonDriveStorage,
    parse_proton_json,
    resolve_proton_drive_cli,
)


def test_parse_proton_json_tolerates_leading_banner() -> None:
    raw = "Connecting to Proton Drive...\nSyncing metadata\n{\"url\": \"https://drive.proton.me/urls/ABC\"}\n"
    assert parse_proton_json(raw) == {"url": "https://drive.proton.me/urls/ABC"}


def test_parse_proton_json_rejects_garbage() -> None:
    with pytest.raises(StorageError, match="non-JSON"):
        parse_proton_json("no json here at all")


def test_proton_config_requires_remote_root() -> None:
    with pytest.raises(ConfigurationError):
        ProtonDriveConfig(remote_root="")


def test_resolve_proton_drive_cli(tmp_path: Path) -> None:
    fake_bin = tmp_path / "proton-drive"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    assert resolve_proton_drive_cli(str(fake_bin)) == str(fake_bin.resolve())


def test_proton_upload_nested_subdir_and_status_fallback(tmp_path: Path) -> None:
    fake_bin = tmp_path / "proton-drive"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)

    local_file = tmp_path / "paper.pdf"
    local_file.write_bytes(b"%PDF-1.7\ncontent")

    calls: list[list[str]] = []

    def fake_run(cli: str, args: list[str], *, timeout: int = 120):
        calls.append(args)
        if args[:2] == ["filesystem", "create-folder"]:
            return subprocess.CompletedProcess([cli, *args], 0, "{}", "")
        if args[:2] == ["filesystem", "upload"]:
            return subprocess.CompletedProcess([cli, *args], 0, '{"ok": true}', "")
        if args[:2] == ["sharing", "set-url"]:
            # Simulate missing url in set-url response to exercise status fallback
            return subprocess.CompletedProcess([cli, *args], 0, "{}", "")
        if args[:2] == ["sharing", "status"]:
            return subprocess.CompletedProcess(
                [cli, *args],
                0,
                "Status:\n" + json.dumps({"urlAccess": {"url": "https://drive.proton.me/urls/XYZ"}}),
                "",
            )
        raise AssertionError(f"Unexpected proton args: {args}")

    cfg = ProtonDriveConfig(remote_root="/my-files/archives", cli_path=str(fake_bin))
    storage = ProtonDriveStorage(cfg)

    with patch("source_archiver.storage.proton_drive._run_proton", side_effect=fake_run):
        res = storage.upload(local_file, subdir="2026/12", create_public_url=True)

    assert res.uploaded is True
    assert res.remote_path == "/my-files/archives/2026/12/paper.pdf"
    assert res.public_url == "https://drive.proton.me/urls/XYZ"
    assert res.bytes == len(b"%PDF-1.7\ncontent")
    assert calls[0] == ["filesystem", "create-folder", "/my-files/archives", "2026", "--json"]
    assert calls[1] == ["filesystem", "create-folder", "/my-files/archives/2026", "12", "--json"]


def test_proton_upload_rejects_traversal_and_missing_file(tmp_path: Path) -> None:
    fake_bin = tmp_path / "proton-drive"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    local_file = tmp_path / "paper.pdf"
    local_file.write_bytes(b"data")

    cfg = ProtonDriveConfig(remote_root="/my-files/archives", cli_path=str(fake_bin))
    storage = ProtonDriveStorage(cfg)

    with pytest.raises(SourceNotFoundError):
        storage.upload(tmp_path / "missing.pdf")

    with pytest.raises(StorageError, match="Invalid Proton Drive subdir"):
        storage.upload(local_file, subdir="../escape")
