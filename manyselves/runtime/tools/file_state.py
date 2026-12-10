import hashlib
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

from loguru import logger


class FileState:
    __slots__ = ("mtime", "size", "hash", "read_at")

    def __init__(self, mtime: float, size: int, hash: str, read_at: float | None = None):
        self.mtime = mtime
        self.size = size
        self.hash = hash
        self.read_at = read_at if read_at is not None else time.time()

    @classmethod
    def from_file(cls, path: Path) -> "FileState":
        stat = path.stat()
        sha256 = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha256.update(chunk)
        return cls(mtime=stat.st_mtime_ns if hasattr(stat, "st_mtime_ns") else stat.st_mtime, size=stat.st_size, hash=sha256.hexdigest())

    def matches_current(self, path: Path) -> Tuple[bool, "FileState"]:
        try:
            current = FileState.from_file(path)
        except FileNotFoundError:
            return False, None

        match = self.mtime == current.mtime and self.size == current.size and self.hash == current.hash
        return match, current


class FileStateManager:
    def __init__(self, workspace: Path | None = None):
        self.workspace = Path(workspace).resolve() if workspace is not None else None
        self._states: Dict[str, FileState] = {}

    def _display_path(self, file_path: Path) -> str:
        if self.workspace is not None:
            try:
                return file_path.relative_to(self.workspace).as_posix()
            except ValueError:
                pass
        return file_path.name

    def record_read(self, file_path: Path) -> None:
        try:
            state = FileState.from_file(file_path)
            self._states[str(file_path)] = state
            logger.debug("FileState recorded: {} (hash={}..., mtime={})", file_path.name, state.hash[:12], state.mtime)
        except FileNotFoundError:
            pass

    def get_state(self, file_path: Path) -> Optional[FileState]:
        return self._states.get(str(file_path))

    def check_read_before_write(self, file_path: Path) -> Dict:
        key = str(file_path)
        recorded = self._states.get(key)

        if recorded is None:
            display_path = self._display_path(file_path)
            return {
                "has_read": False,
                "is_stale": False,
                "warning": (f"⚠️ You are about to modify '{file_path.name}' without having read it first. Use read('{display_path}') first to see the current content and avoid accidentally overwriting changes."),
                "state": None,
            }

        try:
            match, current = recorded.matches_current(file_path)
            if not match:
                return {"has_read": True, "is_stale": True, "warning": (f"⚠️ '{file_path.name}' has changed since you last read it (mtime or content hash differ). Use read to see the latest version before editing."), "state": recorded}
        except FileNotFoundError:
            return {"has_read": True, "is_stale": True, "warning": (f"⚠️ '{file_path.name}' no longer exists on disk since you read it. Use read to verify current state."), "state": recorded}

        return {"has_read": True, "is_stale": False, "warning": None, "state": recorded}

    def clear(self) -> None:
        self._states.clear()
        logger.debug("FileStateManager cleared all states")
