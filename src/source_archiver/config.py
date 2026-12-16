from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigurationError

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_TIERS = ("native_pdf", "unpaywall_pdf", "chromium_pdf", "http_raw")


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def parse_dotenv_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        normalized_key = key.strip()
        if not normalized_key:
            continue
        values[normalized_key] = _strip_quotes(value.strip())
    return values


def load_env(
    *,
    env_file: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
    load_cwd_dotenv: bool = True,
) -> dict[str, str]:
    merged: dict[str, str] = {}
    if env_file is not None:
        path = Path(env_file).expanduser()
        if not path.is_file():
            raise ConfigurationError(f"Environment file not found: {path}")
        merged.update(parse_dotenv_text(path.read_text(encoding="utf-8")))
    elif load_cwd_dotenv:
        cwd_env = Path.cwd() / ".env"
        if cwd_env.is_file():
            merged.update(parse_dotenv_text(cwd_env.read_text(encoding="utf-8")))

    source_env = environ if environ is not None else os.environ
    merged.update(source_env)
    return merged


@dataclass(frozen=True, slots=True)
class ArchiveConfig:
    output_dir: Path = Path("./archives")
    unpaywall_email: str | None = None
    timeout_seconds: int = 60
    max_pdf_bytes: int = 60 * 1024 * 1024
    max_html_bytes: int = 25 * 1024 * 1024
    min_pdf_bytes: int = 1024
    min_chromium_body_chars: int = 400
    chromium_wait_ms: int = 1500
    viewport_width: int = 1440
    viewport_height: int = 900
    user_agent: str = DEFAULT_USER_AGENT
    tiers: tuple[str, ...] = DEFAULT_TIERS

    @classmethod
    def from_env(
        cls,
        *,
        env_file: str | Path | None = None,
        environ: Mapping[str, str] | None = None,
        load_cwd_dotenv: bool = True,
    ) -> ArchiveConfig:
        merged = load_env(
            env_file=env_file,
            environ=environ,
            load_cwd_dotenv=load_cwd_dotenv,
        )
        output_dir = Path(
            merged.get("SOURCE_ARCHIVER_OUTPUT_DIR", "").strip() or "./archives"
        ).expanduser()
        unpaywall_email = merged.get("UNPAYWALL_EMAIL", "").strip() or None
        return cls(
            output_dir=output_dir,
            unpaywall_email=unpaywall_email,
        )


@dataclass(frozen=True, slots=True)
class ProtonDriveConfig:
    remote_root: str
    cli_path: str | None = None
    timeout_seconds: int = 180

    def __post_init__(self) -> None:
        if not self.remote_root or not self.remote_root.strip():
            raise ConfigurationError(
                "Proton Drive remote_root is required (set --proton-root or PROTON_DRIVE_REMOTE_ROOT)"
            )

    @classmethod
    def from_env(
        cls,
        *,
        remote_root: str | None = None,
        cli_path: str | None = None,
        timeout_seconds: int = 180,
        env_file: str | Path | None = None,
        environ: Mapping[str, str] | None = None,
        load_cwd_dotenv: bool = True,
    ) -> ProtonDriveConfig:
        merged = load_env(
            env_file=env_file,
            environ=environ,
            load_cwd_dotenv=load_cwd_dotenv,
        )
        resolved_root = (
            (remote_root or "").strip()
            or merged.get("PROTON_DRIVE_REMOTE_ROOT", "").strip()
            or merged.get("PROTON_DRIVE_ROOT", "").strip()
        )
        resolved_cli = (
            (cli_path or "").strip()
            or merged.get("PROTON_DRIVE_CLI", "").strip()
            or None
        )
        return cls(
            remote_root=resolved_root,
            cli_path=resolved_cli,
            timeout_seconds=timeout_seconds,
        )
