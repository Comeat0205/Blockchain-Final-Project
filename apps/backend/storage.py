"""Content-addressed storage for the original UTF-8 document bytes."""

import hashlib
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock


class DocumentStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._lock = Lock()

    def read(self, digest: str) -> bytes:
        if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError("Invalid document hash")
        return (self.directory / digest).read_bytes()

    def put(self, content: str) -> str:
        raw = content.encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        destination = self.directory / digest

        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                if destination.read_bytes() != raw:
                    raise OSError("Existing document bytes do not match their digest")
                return digest

            temporary_path = None
            try:
                with NamedTemporaryFile(dir=self.directory, delete=False) as temporary:
                    temporary_path = Path(temporary.name)
                    temporary.write(raw)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                temporary_path.replace(destination)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
        return digest
