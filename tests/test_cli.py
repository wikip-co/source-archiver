from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from source_archiver.cli import main
from source_archiver.models import UploadResult


def test_cli_capture_local_file_and_compact_json(tmp_path: Path, capsys) -> None:
    src = tmp_path / "note.pdf"
    src.write_bytes(b"%PDF-1.7\n" + b"a" * 1500)
    out = tmp_path / "archives"

    code = main(["capture", str(src), "--output-dir", str(out), "--compact"])
    captured = capsys.readouterr()

    assert code == 0
    assert "\n" not in captured.out.strip()
    payload = json.loads(captured.out)
    assert payload["ok"] is True
    assert payload["result"]["capture_method"] == "local_copy"
    assert Path(payload["result"]["archive_path"]).is_file()


def test_cli_capture_with_proton_upload(tmp_path: Path, capsys) -> None:
    src = tmp_path / "paper.pdf"
    src.write_bytes(b"%PDF-1.7\n" + b"b" * 1500)
    out = tmp_path / "archives"

    fake_upload = UploadResult(
        backend="proton",
        uploaded=True,
        local_path=str(src),
        remote_path="/my-files/test/paper.pdf",
        sha256="abc",
        bytes=1509,
        public_url="https://drive.proton.me/urls/TEST",
        cli="/usr/bin/proton-drive",
    )
    with patch("source_archiver.cli._maybe_upload_proton", return_value=fake_upload):
        code = main(
            [
                "capture",
                str(src),
                "--output-dir",
                str(out),
                "--upload-proton",
                "--proton-root",
                "/my-files/test",
            ]
        )
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["result"]["upload"]["public_url"] == "https://drive.proton.me/urls/TEST"
    # Metadata file on disk also contains the upload block
    meta = json.loads(Path(payload["result"]["metadata_path"]).read_text(encoding="utf-8"))
    assert meta["upload"]["remote_path"] == "/my-files/test/paper.pdf"


def test_cli_discover_pdf_json(capsys) -> None:
    code = main(["discover-pdf", "https://arxiv.org/abs/2401.12345"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["ok"] is True
    assert payload["result"]["candidate_urls"] == ["https://arxiv.org/pdf/2401.12345.pdf"]


def test_cli_reports_structured_error_on_unsafe_url(capsys) -> None:
    code = main(["capture", "http://user:pass@127.0.0.1/secret"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    err = json.loads(captured.err)
    assert err["ok"] is False
    assert err["code"] == "unsafe_url"


def test_cli_screenshot_validates_viewport(capsys) -> None:
    code = main(["screenshot", "https://example.org", "--viewport", "badformat"])
    captured = capsys.readouterr()
    assert code == 1
    err = json.loads(captured.err)
    assert err["ok"] is False
    assert err["code"] == "invalid_argument"
