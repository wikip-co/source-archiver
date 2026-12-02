from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..models import UploadResult


class StorageBackend(Protocol):
    name: str

    def upload(
        self,
        local_path: str | Path,
        *,
        subdir: str = "",
        create_public_url: bool = True,
    ) -> UploadResult: ...
