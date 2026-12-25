#!/usr/bin/env python3
"""Atomic online SQLite backup script with gzip compression and retention pruning.

Safe to run while the web server is actively reading/writing (uses sqlite3's
built-in Online Backup API, never a raw file copy).

Example usage:
    python scripts/backup_sqlite.py --db data/study_buddy.db --out-dir backups --keep 14
"""

from __future__ import annotations

import argparse
import gzip
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

try:
    import sqlite3
except ImportError:
    from pysqlite3 import dbapi2 as sqlite3  # type: ignore


def backup_sqlite_db(db_path: Path, out_dir: Path, keep: int = 14) -> Path:
    """Create a verified, gzip-compressed online backup and prune older backups."""
    if not db_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {db_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stem = db_path.stem
    archive_path = out_dir / f"{stem}_{timestamp}.sqlite.gz"

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_db = Path(tmp_dir) / db_path.name
        src_conn = sqlite3.connect(str(db_path), timeout=30.0)
        dst_conn = sqlite3.connect(str(tmp_db))
        try:
            src_conn.backup(dst_conn)
            integrity = dst_conn.execute("PRAGMA integrity_check;").fetchone()
            if not integrity or integrity[0] != "ok":
                raise RuntimeError(f"Backup integrity check failed: {integrity}")
        finally:
            dst_conn.close()
            src_conn.close()

        with tmp_db.open("rb") as src_file, gzip.open(archive_path, "wb", compresslevel=6) as dst_file:
            shutil.copyfileobj(src_file, dst_file)

    prune_old_backups(out_dir, prefix=f"{stem}_", suffix=".sqlite.gz", keep=keep)
    return archive_path


def prune_old_backups(out_dir: Path, prefix: str, suffix: str, keep: int) -> list[Path]:
    """Delete oldest backup archives beyond the requested retention count."""
    if keep < 1:
        return []
    matches = sorted(
        (p for p in out_dir.iterdir() if p.is_file() and p.name.startswith(prefix) and p.name.endswith(suffix)),
        key=lambda p: p.name,
        reverse=True,
    )
    removed: list[Path] = []
    for old_path in matches[keep:]:
        old_path.unlink(missing_ok=True)
        removed.append(old_path)
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an atomic online SQLite backup.")
    parser.add_argument("--db", type=Path, default=Path("data/study_buddy.db"), help="Path to SQLite database")
    parser.add_argument("--out-dir", type=Path, default=Path("backups"), help="Directory to store backups")
    parser.add_argument("--keep", type=int, default=14, help="Number of newest backups to retain")
    args = parser.parse_args()

    archive = backup_sqlite_db(args.db, args.out_dir, keep=args.keep)
    size_bytes = archive.stat().st_size
    print(f"Backup created: {archive} ({size_bytes} bytes)")


if __name__ == "__main__":
    main()
