# [TEMPLATE:FILE id=01KR6N6EH4MABYGAG9AC4W363J]
"""
Port discovery manifest I/O.

Provides atomic read-modify-write operations for the mcp-daemons.json manifest
file, which tracks running daemon instances by port, PID, and username.

Cross-platform file locking:
- Unix: fcntl.flock with LOCK_EX
- Windows: msvcrt.locking with LK_LOCK

Atomic writes use a temp file + os.replace() to prevent partial writes.
"""

import getpass
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Generator, Optional


@dataclass
class ManifestEntry:
    """A single daemon instance entry in the manifest."""

    port: int
    pid: int
    username: str
    started_at: str
    health_url: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ManifestEntry":
        return cls(
            port=int(data["port"]),
            pid=int(data["pid"]),
            username=str(data["username"]),
            started_at=str(data["started_at"]),
            health_url=str(data["health_url"]),
        )


def _is_pid_running(pid: int) -> bool:
    """
    Check if a process with the given PID is still running.

    Returns True if running, False if not (or cannot determine).
    """
    if sys.platform == "win32":
        # Windows: use tasklist to check
        try:
            import subprocess

            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return str(pid) in result.stdout
        except Exception:
            return False
    else:
        # Unix: os.kill with signal 0 is a non-destructive existence check
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            # Process exists but we can't signal it
            return True
        except Exception:
            return False


@contextmanager
def _file_lock(lock_path: Path) -> Generator[None, None, None]:
    """
    Cross-platform exclusive file lock context manager.

    Creates and locks a .lock file for the duration of the context.
    """
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = None
    try:
        fd = open(lock_path, "w", encoding="utf-8")
        if sys.platform == "win32":
            import msvcrt

            # Lock 1 byte at current position
            msvcrt.locking(fd.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fd.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if fd is not None:
            if sys.platform == "win32":
                try:
                    import msvcrt

                    fd.seek(0)
                    msvcrt.locking(fd.fileno(), msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass
            else:
                try:
                    import fcntl

                    fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
                except Exception:
                    pass
            try:
                fd.close()
            except Exception:
                pass


class ManifestManager:
    """
    Manages the mcp-daemons.json port discovery manifest.

    Provides atomic register/unregister/cleanup operations using file locking
    to ensure concurrent-safe manifest updates.

    Args:
        manifest_path: Path to the manifest JSON file. Defaults to the
                       platform-specific runtime directory.
    """

    def __init__(self, manifest_path: Optional[Path] = None) -> None:
        if manifest_path is None:
            from .paths import get_runtime_dir

            manifest_path = get_runtime_dir() / "mcp-daemons.json"
        self.manifest_path = manifest_path
        self._lock_path = manifest_path.parent / (manifest_path.name + ".lock")

    def _read(self) -> Dict[str, dict]:
        """Read manifest from disk. Returns empty dict if file missing or invalid."""
        if not self.manifest_path.exists():
            return {}
        try:
            with open(self.manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return {}
            return data
        except (json.JSONDecodeError, OSError):
            return {}

    def _write(self, entries: Dict[str, dict]) -> None:
        """Write manifest to disk atomically using a temp file + os.replace()."""
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=self.manifest_path.parent,
            prefix=".mcp-daemons-",
            suffix=".tmp",
        )
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
                json.dump(entries, f, indent=2)
            os.replace(tmp_path, self.manifest_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def _entry_key(self) -> str:
        """Return the manifest key for the current process."""
        try:
            username = getpass.getuser()
        except Exception:
            username = "unknown"
        return f"{username}:{os.getpid()}"

    def register(self, port: int, host: str = "127.0.0.1") -> None:
        """
        Register the current daemon in the manifest.

        Creates an entry keyed by '{username}:{pid}' with port, PID, username,
        started_at (ISO8601), and health_url fields.

        Args:
            port: The health server port the daemon is listening on.
            host: The health server bind address.
        """
        try:
            username = getpass.getuser()
        except Exception:
            username = "unknown"

        entry = ManifestEntry(
            port=port,
            pid=os.getpid(),
            username=username,
            started_at=datetime.now(timezone.utc).isoformat(),
            health_url=f"http://{host}:{port}/health",
        )
        key = self._entry_key()

        with _file_lock(self._lock_path):
            entries = self._read()
            entries[key] = entry.to_dict()
            self._write(entries)

    def unregister(self) -> None:
        """
        Remove the current daemon's entry from the manifest.

        Uses the current PID/username to identify the entry.
        No-op if the entry doesn't exist.
        """
        key = self._entry_key()
        with _file_lock(self._lock_path):
            entries = self._read()
            if key in entries:
                del entries[key]
                self._write(entries)

    def cleanup_stale(self) -> int:
        """
        Remove entries for processes that are no longer running.

        Returns:
            Number of stale entries removed.
        """
        with _file_lock(self._lock_path):
            entries = self._read()
            stale_keys = [
                k for k, v in entries.items() if not _is_pid_running(int(v.get("pid", 0)))
            ]
            for key in stale_keys:
                del entries[key]
            if stale_keys:
                self._write(entries)
            return len(stale_keys)

    def get_all(self) -> Dict[str, ManifestEntry]:
        """
        Return all current manifest entries.

        Returns:
            Dict mapping '{username}:{pid}' keys to ManifestEntry objects.
        """
        raw = self._read()
        result: Dict[str, ManifestEntry] = {}
        for key, value in raw.items():
            try:
                result[key] = ManifestEntry.from_dict(value)
            except (KeyError, ValueError, TypeError):
                continue
        return result
