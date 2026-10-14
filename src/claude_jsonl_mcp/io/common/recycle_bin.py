# [TEMPLATE:FILE id=01KR6N6EVGCZJDD335RFM8B6ZT]
"""Recoverable delete engine using a recycle bin with HMAC-signed manifest.

This module provides a recycle bin pattern for safe file deletion with recovery:
- RecycleBin: Main engine for recycle/restore/cleanup operations
- RecycleEntry: Dataclass representing a recycled file record
- RestoreResult: Dataclass representing the outcome of a restore operation

The manifest (.manifest.jsonl) uses JSONL format (one JSON object per line):
- Recycle operations append to the manifest (open 'a') for performance
- Restore/cleanup operations read fully, modify in-memory, and rewrite atomically

HMAC-SHA256 signatures protect original_path fields against manifest tampering.
The HMAC key is passed to RecycleBin.__init__; use RecycleBin.load_or_create_key()
to provision a persistent key from disk (auto-generated on first use).

Concurrency: asyncio.Lock protects all manifest operations within one event loop.
Not designed for multi-process safety (use LockManager from lock_manager.py if needed).

Dependencies:
- file_io.py (sibling): compute_hash, compute_file_hash, atomic_write, safe_rename
- stdlib: hmac, hashlib, json, asyncio, dataclasses, os, time, uuid, pathlib
"""

import asyncio
import dataclasses
import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path
from typing import Optional

from .file_io import atomic_write, compute_file_hash, safe_rename

MANIFEST_FILENAME = '.manifest.jsonl'


@dataclasses.dataclass
class RecycleEntry:
    """Metadata record for a single recycled file.

    Fields:
        recycle_name: UUID-based unique name used as filename inside recycle_dir.
        original_path: Absolute path where the file lived before recycling.
        deleted_hash: SHA-256 hash of file contents at deletion time ('sha256:<hex>').
        timestamp: Unix epoch (time.time()) when the file was recycled.
        reason: Human-readable description of why the file was recycled.
        size_bytes: File size in bytes at deletion time.
        status: Lifecycle state - 'recycled', 'restored', or 'purged'.
        signature: HMAC-SHA256 hex digest of original_path for tamper detection.
    """

    recycle_name: str
    original_path: str
    deleted_hash: str
    timestamp: float
    reason: str
    size_bytes: int
    status: str  # 'recycled' | 'restored' | 'purged'
    signature: str


@dataclasses.dataclass
class RestoreResult:
    """Outcome of a restore operation.

    Fields:
        success: True if the file was restored successfully.
        recycle_name: UUID name of the recycled file that was restored.
        restored_to: Absolute path where the file was written.
        hash_verified: True if the restored file hash matched deleted_hash.
        message: Human-readable summary or error description.
    """

    success: bool
    recycle_name: str
    restored_to: str
    hash_verified: bool
    message: str


class RecycleBin:
    """Recoverable delete engine.

    Usage:
        key = RecycleBin.load_or_create_key(Path(get_data_dir()) / 'recycle_hmac.key')
        rb = RecycleBin(Path(get_data_dir()) / 'recycle', key)

        entry = await rb.recycle('/path/to/file.db', reason='Replaced by migration')
        result = await rb.restore(entry.recycle_name)
        purged = await rb.cleanup(retention_days=30)
    """

    def __init__(self, recycle_dir: Path, hmac_key: bytes) -> None:
        """Initialize the recycle bin.

        Args:
            recycle_dir: Directory where recycled files and the manifest are stored.
                         Created on first use if it does not exist.
            hmac_key: 32-byte (or longer) secret key for HMAC-SHA256 signatures.
                      Use load_or_create_key() to provision from disk.
        """
        self._recycle_dir = recycle_dir
        self._hmac_key = hmac_key
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Key provisioning
    # ------------------------------------------------------------------

    @classmethod
    def load_or_create_key(cls, key_path: Path) -> bytes:
        """Load HMAC key from file, generating a new one if not present.

        Args:
            key_path: Path to the key file (e.g., get_data_dir() / 'recycle_hmac.key').

        Returns:
            32-byte HMAC key loaded from or written to key_path.

        Note:
            The key file is created with mode 0o600 on Unix.
            On Windows, no explicit permission change is applied.
        """
        if key_path.exists():
            return key_path.read_bytes()

        key_path.parent.mkdir(parents=True, exist_ok=True)
        key = os.urandom(32)
        # Write atomically so a partial write never produces a corrupt key
        atomic_write(str(key_path), key)

        # Restrict permissions on Unix
        try:
            os.chmod(str(key_path), 0o600)
        except OSError:
            pass

        return key

    # ------------------------------------------------------------------
    # HMAC helpers
    # ------------------------------------------------------------------

    def _sign(self, original_path: str) -> str:
        """Compute HMAC-SHA256 signature over original_path.

        Args:
            original_path: Absolute path to sign.

        Returns:
            Hex digest string.
        """
        return hmac.new(
            self._hmac_key,
            original_path.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()

    def _verify_signature(self, entry: RecycleEntry) -> bool:
        """Return True if entry.signature matches a freshly computed signature."""
        expected = self._sign(entry.original_path)
        return hmac.compare_digest(expected, entry.signature)

    # ------------------------------------------------------------------
    # Manifest helpers
    # ------------------------------------------------------------------

    @property
    def _manifest_path(self) -> Path:
        return self._recycle_dir / MANIFEST_FILENAME

    def _read_manifest(self) -> list[RecycleEntry]:
        """Read all entries from the JSONL manifest.

        Returns:
            List of RecycleEntry objects; empty list if manifest absent.
        """
        if not self._manifest_path.exists():
            return []

        entries: list[RecycleEntry] = []
        with open(str(self._manifest_path), 'r', encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                data = json.loads(line)
                entries.append(RecycleEntry(**data))
        return entries

    def _append_entry(self, entry: RecycleEntry) -> None:
        """Append a single RecycleEntry to the JSONL manifest (open 'a').

        Creates the manifest file (and parent directory) if not present.
        """
        self._recycle_dir.mkdir(parents=True, exist_ok=True)
        line = json.dumps(dataclasses.asdict(entry)) + '\n'
        with open(str(self._manifest_path), 'a', encoding='utf-8') as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

    def _rewrite_manifest(self, entries: list[RecycleEntry]) -> None:
        """Atomically rewrite the full manifest from an in-memory entry list."""
        lines = [json.dumps(dataclasses.asdict(e)) + '\n' for e in entries]
        atomic_write(str(self._manifest_path), ''.join(lines), encoding='utf-8')

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def recycle(
        self,
        path: str,
        reason: str,
        hash_value: Optional[str] = None,
    ) -> RecycleEntry:
        """Move a file into the recycle bin and record it in the manifest.

        Args:
            path: Absolute path to the file to recycle. Must exist.
            reason: Human-readable description of why the file is being recycled.
            hash_value: Pre-computed hash in 'sha256:<hex>' format. If None,
                        the hash is computed from the file contents.

        Returns:
            RecycleEntry describing the recycled file.

        Raises:
            FileNotFoundError: If path does not exist.
            OSError: If the file cannot be moved or the manifest cannot be written.
        """
        if not os.path.exists(path):
            raise FileNotFoundError(f"Cannot recycle non-existent file: {path}")

        # Compute hash before moving (file still at original location)
        deleted_hash = hash_value if hash_value is not None else compute_file_hash(path)

        size_bytes = os.path.getsize(path)
        recycle_name = str(uuid.uuid4())

        self._recycle_dir.mkdir(parents=True, exist_ok=True)
        dst = str(self._recycle_dir / recycle_name)
        safe_rename(path, dst)

        signature = self._sign(path)
        entry = RecycleEntry(
            recycle_name=recycle_name,
            original_path=path,
            deleted_hash=deleted_hash,
            timestamp=time.time(),
            reason=reason,
            size_bytes=size_bytes,
            status='recycled',
            signature=signature,
        )

        async with self._lock:
            self._append_entry(entry)

        return entry

    async def restore(
        self,
        recycle_name: str,
        destination: Optional[str] = None,
        force: bool = False,
    ) -> RestoreResult:
        """Restore a recycled file to its original (or specified) destination.

        Args:
            recycle_name: UUID name of the recycled file (entry.recycle_name).
            destination: Override restore path. If None, restores to original_path.
            force: If True, overwrite destination if it already exists.

        Returns:
            RestoreResult with success status, path, and hash verification outcome.

        Raises:
            ValueError: If the manifest entry's HMAC signature does not match
                        (indicates manifest tampering).
            FileNotFoundError: If the recycled file is not found in recycle_dir.
        """
        async with self._lock:
            entries = self._read_manifest()

            target_entry: Optional[RecycleEntry] = None
            for e in entries:
                if e.recycle_name == recycle_name:
                    target_entry = e
                    break

            if target_entry is None:
                return RestoreResult(
                    success=False,
                    recycle_name=recycle_name,
                    restored_to='',
                    hash_verified=False,
                    message=f"Entry '{recycle_name}' not found in manifest",
                )

            # HMAC integrity check
            if not self._verify_signature(target_entry):
                raise ValueError(
                    f"Manifest signature mismatch for entry '{recycle_name}': "
                    "possible tampering detected"
                )

            restore_path = destination if destination is not None else target_entry.original_path
            recycled_file = str(self._recycle_dir / recycle_name)

            if not os.path.exists(recycled_file):
                return RestoreResult(
                    success=False,
                    recycle_name=recycle_name,
                    restored_to=restore_path,
                    hash_verified=False,
                    message=f"Recycled file '{recycle_name}' not found on disk",
                )

            if os.path.exists(restore_path) and not force:
                return RestoreResult(
                    success=False,
                    recycle_name=recycle_name,
                    restored_to=restore_path,
                    hash_verified=False,
                    message=(
                        f"Destination '{restore_path}' already exists; "
                        "pass force=True to overwrite"
                    ),
                )

            # Verify content hash before moving
            current_hash = compute_file_hash(recycled_file)
            hash_verified = current_hash == target_entry.deleted_hash

            # Ensure destination parent exists
            os.makedirs(os.path.dirname(restore_path) or '.', exist_ok=True)
            safe_rename(recycled_file, restore_path)

            # Update manifest entry status to 'restored'
            for e in entries:
                if e.recycle_name == recycle_name:
                    e.status = 'restored'
                    break

            self._rewrite_manifest(entries)

        return RestoreResult(
            success=True,
            recycle_name=recycle_name,
            restored_to=restore_path,
            hash_verified=hash_verified,
            message=(
                "Restored successfully"
                if hash_verified
                else "Restored but hash mismatch (file may have changed while recycled)"
            ),
        )

    async def list_entries(self, status_filter: Optional[str] = None) -> list[RecycleEntry]:
        """List manifest entries, optionally filtered by status.

        Args:
            status_filter: If provided, return only entries with this status
                           ('recycled', 'restored', or 'purged').

        Returns:
            List of RecycleEntry objects in manifest order.
        """
        async with self._lock:
            entries = self._read_manifest()

        if status_filter is not None:
            entries = [e for e in entries if e.status == status_filter]
        return entries

    async def cleanup(self, retention_days: int = 30) -> int:
        """Purge recycled entries older than retention_days.

        Args:
            retention_days: Entries with status='recycled' older than this many
                            days are deleted from disk and marked 'purged'.

        Returns:
            Number of entries purged in this call.
        """
        cutoff = time.time() - retention_days * 86400

        async with self._lock:
            entries = self._read_manifest()
            purged = 0

            for entry in entries:
                if entry.status != 'recycled':
                    continue
                if entry.timestamp > cutoff:
                    continue

                # Delete file from recycle_dir if it exists
                recycled_file = self._recycle_dir / entry.recycle_name
                if recycled_file.exists():
                    try:
                        recycled_file.unlink()
                    except OSError:
                        pass

                entry.status = 'purged'
                purged += 1

            if purged:
                self._rewrite_manifest(entries)

        return purged
