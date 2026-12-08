"""Exercise Agent Barn's maintenance against the real Hermes SessionDB in the image."""

import os
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT = "/state-db-maintenance.py"
HOME = Path(tempfile.mkdtemp())
os.environ["HERMES_HOME"] = str(HOME)
sys.path.insert(0, "/opt/hermes")

from hermes_state import SessionDB  # ty: ignore[unresolved-import]


def plant_session(db, session_id: str, *, age_days: int, ended: bool, content: str = "keep this") -> None:
    db.create_session(session_id, "cron")
    db.append_message(session_id, "user", content, timestamp=time.time() - age_days * 86400)
    if ended:
        db.end_session(session_id, "cron_complete")


def main() -> None:
    path = HOME / "state.db"
    memory = HOME / "memories/MEMORY.md"
    memory.parent.mkdir()
    memory.write_text("Remember this")
    with SessionDB(db_path=path) as db:
        plant_session(db, "old-cron", age_days=45, ended=True, content="old cron output " * 32000)
        plant_session(db, "recent", age_days=1, ended=True)
        plant_session(db, "open", age_days=45, ended=False)
        plant_session(db, "pinned", age_days=45, ended=True)
        db.set_session_pinned("pinned", True)
        assert db.get_messages("old-cron"), "test fixture did not persist its old transcript"
    before = path.stat().st_size

    subprocess.run([sys.executable, SCRIPT, "--startup"], check=True, timeout=60)

    assert path.stat().st_size < before, "startup pruning should reclaim space from the database file"
    with SessionDB(db_path=path) as live_db:
        assert live_db.get_session("old-cron") is None
        assert not live_db.get_messages("old-cron")
        for session_id in ("recent", "open", "pinned"):
            assert live_db.get_messages(session_id)[0]["content"] == "keep this"

        # Simulate the next scheduled sweep without waiting a day or restarting
        # the gateway's long-lived database connection.
        plant_session(live_db, "now-expired", age_days=31, ended=True)
        runpy.run_path(SCRIPT)["maintain"](HOME, startup=False)
        assert live_db.get_session("now-expired") is None
        live_db.append_message("open", "assistant", "still writable after maintenance")
        assert live_db.get_messages("open")[-1]["content"] == "still writable after maintenance"

    assert memory.read_text() == "Remember this"
    print("Hermes state.db maintenance contract passed")


if __name__ == "__main__":
    main()
