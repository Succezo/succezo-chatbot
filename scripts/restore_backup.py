#!/usr/bin/env python3
"""Restore a backup zip created by GET /api/v1/admin/backup.

Offline restore only: the server must be stopped first (the script
refuses if http://localhost:8000/api/v1/health answers, unless
--force is given — that guard only checks :8000, so stop the server
on any other port yourself before restoring). The existing database
is kept as app.db.bak-<timestamp> before being replaced. The vector
store is NOT in the backup — re-ingest documents afterwards to
rebuild it from the saved uploads in data_store/uploads.

v1.7 audit P0 fix: previously the script truncated the live file in
place (target.open("wb")) and streamed into it, so a crash mid-copy
left a truncated live database. Now it writes to a temp file in the
same directory and atomically renames it over the target, so the
live file is either the old database or the complete restored one,
never a partial one. Use --db-path when the live database is not
./data_store/app.db (custom DATABASE_URL).
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("backup_zip")
    p.add_argument("--data-dir", default="./data_store")
    p.add_argument("--db-path", default=None, help="Target DB file (default: <data-dir>/app.db)")
    p.add_argument("--force", action="store_true")
    args = p.parse_args()

    if not args.force:
        try:
            urllib.request.urlopen("http://localhost:8000/api/v1/health", timeout=2)
            print("Server appears to be running on :8000. Stop it first, or use --force.")
            return 2
        except Exception:
            pass

    zip_path = Path(args.backup_zip)
    if not zip_path.exists():
        print(f"Backup not found: {zip_path}")
        return 2
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        if "app.db" not in names:
            print("Backup zip does not contain app.db; refusing to restore.")
            return 2
        data_dir = Path(args.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        target = Path(args.db_path) if args.db_path else data_dir / "app.db"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            bak = target.parent / f"{target.name}.bak-{int(time.time())}"
            shutil.copy2(target, bak)
            print(f"Existing DB kept as {bak}")
        tmp = target.parent / f".{target.name}.restore-{int(time.time())}.tmp"
        try:
            with z.open("app.db") as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(target)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    print(f"Restored {target}. Re-ingest documents to rebuild the vector store.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
