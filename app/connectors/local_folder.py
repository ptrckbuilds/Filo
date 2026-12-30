"""Reads files from a normal folder. Used for building and testing without Google Drive."""

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from .base import RemoteFile, type_from_name


class LocalFolder:
    def __init__(self, root: str):
        self.root = Path(root)
        if not self.root.is_dir():
            raise FileNotFoundError(f"Folder not found: {root}")

    def list_files(self) -> list[RemoteFile]:
        files = []
        for path in sorted(self.root.rglob("*")):
            relative = path.relative_to(self.root)
            if not path.is_file() or any(part.startswith(".") for part in relative.parts):
                continue
            files.append(
                RemoteFile(
                    doc_id=hashlib.sha256(str(relative).encode()).hexdigest()[:16],
                    name=path.name,
                    folder="" if str(relative.parent) == "." else relative.parent.as_posix(),
                    file_type=type_from_name(path.name),
                    source="local",
                    modified=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                    fingerprint=hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            )
        return files

    def download(self, file: RemoteFile) -> bytes:
        return (self.root / file.folder / file.name).read_bytes()
