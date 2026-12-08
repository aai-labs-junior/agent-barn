"""Run Hermes' startup-only session retention periodically on long-lived pods."""

import logging
import sys
import time

logger = logging.getLogger("hermes-session-retention")


def sweep() -> None:
    from hermes_cli.config import load_config_readonly  # ty: ignore[unresolved-import]
    from hermes_constants import get_hermes_home  # ty: ignore[unresolved-import]
    from hermes_state import SessionDB  # ty: ignore[unresolved-import]

    config = load_config_readonly().get("sessions") or {}
    home = get_hermes_home()
    db_path = home / "state.db"
    if not config.get("auto_prune") or not db_path.is_file():
        return

    with SessionDB(db_path) as db:
        # Reuse Hermes' persisted throttle and pruning rules. Leave freed pages
        # for reuse: VACUUM rewrites the DB and resets the WAL, so don't do it
        # from a second process while the gateway is serving traffic.
        db.maybe_auto_prune_and_vacuum(
            retention_days=int(config["retention_days"]),
            min_interval_hours=int(config["min_interval_hours"]),
            vacuum=False,
            sessions_dir=home / "sessions",
        )


def main() -> None:
    sys.path.insert(0, "/opt/hermes")
    logging.basicConfig(level=logging.INFO)
    while True:
        # Let Hermes do the startup sweep itself. Check hourly; the DB marker
        # limits actual pruning to once a day and survives pod restarts.
        time.sleep(3600)
        try:
            sweep()
        except Exception as exc:
            logger.warning("Session retention sweep failed (%s)", type(exc).__name__)


if __name__ == "__main__":
    main()
