"""Retain recent native Hermes session history, not Agent Memory or ingested messages."""

import argparse
import logging
import os
import shutil
import sys
import time
from pathlib import Path

RETENTION_DAYS = 30
SWEEP_SECONDS = 24 * 60 * 60
LOG = logging.getLogger("hermes-state-db")


def maintain(home: Path, *, startup: bool) -> None:
    path = home / "state.db"
    if path.is_symlink() or not path.is_file():
        return  # Fresh homes are initialized by Hermes, not maintenance.

    from hermes_state import SessionDB, collect_state_db_stats  # ty: ignore[unresolved-import]

    with SessionDB(db_path=path) as db:
        # Use Hermes' deletion logic to preserve its indexes and references.
        # Omit sessions_dir: only the SQLite store is in scope.
        pruned = db.prune_sessions(older_than_days=RETENTION_DAYS)
        if pruned:
            LOG.info("Pruned %d ended sessions inactive for more than %d days", pruned, RETENTION_DAYS)

        if not startup:
            return  # SQLite reuses freed pages. Never VACUUM or truncate WAL alongside the gateway.

        stats = collect_state_db_stats(path)
        pages, free_pages = stats["page_count"], stats["freelist_count"]
        size = stats["logical_size_bytes"]
        if pages and free_pages and free_pages * 4 >= pages and size:
            # VACUUM can need up to twice the DB size in free disk space.
            if shutil.disk_usage(home).free < 2 * size:
                LOG.warning("Skipping state.db compaction: not enough free disk space")
            else:
                db.vacuum()
                LOG.info("Compacted state.db before gateway startup")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--startup", action="store_true", help="run once before starting the gateway")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(levelname)s: %(message)s")
    home = Path(os.environ.get("HERMES_HOME", "/opt/data"))
    os.environ["HERMES_HOME"] = str(home)
    sys.path.insert(0, "/opt/hermes")

    while True:
        if not args.startup:
            time.sleep(SWEEP_SECONDS)  # Startup already did the first pass.
        try:
            maintain(home, startup=args.startup)
        except Exception as exc:
            LOG.warning("state.db maintenance failed; leaving recovery to Hermes: %s", exc)
        if args.startup:
            return


if __name__ == "__main__":
    main()
