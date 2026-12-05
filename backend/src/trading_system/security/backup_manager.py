"""Automated AES-256-GCM Encrypted Backup & Verified Recovery Manager (complements pg_dump scripts)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trading_system.security.crypto import SecretBox


class BackupManager:
    """Creates AES-256-GCM encrypted runtime snapshots with SHA-256 checksums and verified recovery."""

    def __init__(self, secret_box: SecretBox, backup_dir: str | Path = "./backups") -> None:
        self.secret_box = secret_box
        self.backup_dir = Path(backup_dir)

    def create_encrypted_backup(self, snapshot: dict[str, Any], *, label: str = "auto") -> dict[str, Any]:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_label = "".join(c for c in label if c.isalnum() or c in ("-", "_"))[:32] or "auto"
        filename = f"backup_{safe_label}_{ts}.enc"
        out_path = self.backup_dir / filename

        plaintext = json.dumps(snapshot, sort_keys=True, default=str)
        ciphertext = self.secret_box.encrypt(plaintext)
        out_path.write_text(ciphertext, encoding="utf-8")

        digest = hashlib.sha256(ciphertext.encode("utf-8")).hexdigest()
        sha_path = self.backup_dir / f"{filename}.sha256"
        sha_path.write_text(f"{digest}  {filename}\n", encoding="utf-8")

        return {
            "filename": filename,
            "path": str(out_path),
            "sha256": digest,
            "size_bytes": len(ciphertext.encode("utf-8")),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    def verify_and_restore_backup(
        self,
        backup_path: str | Path,
        *,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        path = Path(backup_path)
        if not path.exists():
            raise FileNotFoundError(f"Backup file not found: {path}")

        ciphertext = path.read_text(encoding="utf-8").strip()
        actual_sha = hashlib.sha256(ciphertext.encode("utf-8")).hexdigest()

        if expected_sha256 is None:
            sha_file = Path(f"{path}.sha256")
            if sha_file.exists():
                expected_sha256 = sha_file.read_text(encoding="utf-8").strip().split()[0]

        if expected_sha256 and actual_sha != expected_sha256:
            raise ValueError(f"Backup integrity SHA-256 mismatch! expected={expected_sha256[:12]} actual={actual_sha[:12]}")

        plaintext = self.secret_box.decrypt(ciphertext)
        return json.loads(plaintext)
