import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from database import DATABASE_PATH


def integrity_check(path: Path) -> None:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        result = connection.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        connection.close()
    if result != "ok":
        raise RuntimeError(f"SQLite integrity check failed: {result}")


def backup_database(source: Path, destination_dir: Path, keep: int) -> Path:
    if not source.exists():
        raise FileNotFoundError(f"database not found: {source}")
    destination_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = destination_dir / f"ai_core-{timestamp}.db"

    source_connection = sqlite3.connect(source)
    destination_connection = sqlite3.connect(destination)
    try:
        source_connection.backup(destination_connection)
    finally:
        destination_connection.close()
        source_connection.close()

    integrity_check(destination)
    backups = sorted(destination_dir.glob("ai_core-*.db"), reverse=True)
    for stale in backups[max(1, keep):]:
        stale.unlink()
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or verify an SQLite backup")
    parser.add_argument("--source", type=Path, default=DATABASE_PATH)
    parser.add_argument("--destination-dir", type=Path, default=Path("/app/backups"))
    parser.add_argument("--keep", type=int, default=7)
    parser.add_argument("--verify-only", type=Path)
    args = parser.parse_args()

    if args.verify_only:
        integrity_check(args.verify_only)
        print(f"verified: {args.verify_only}")
        return
    destination = backup_database(args.source, args.destination_dir, args.keep)
    print(f"backup created and verified: {destination}")


if __name__ == "__main__":
    main()
