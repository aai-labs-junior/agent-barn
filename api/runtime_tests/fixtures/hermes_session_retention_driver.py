"""Seed and observe real Hermes session rows while a writer stays open."""

import os
import runpy
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

_DAY = 86_400


def exercise(config_dir: Path, home: Path) -> None:
    os.environ["HERMES_HOME"] = str(home)
    from hermes_state import SessionDB  # ty: ignore[unresolved-import]

    (home / "config.yaml").write_bytes((config_dir / "hermes-config.yaml").read_bytes())
    memory = home / "memories" / "MEMORY.md"
    memory.parent.mkdir()
    memory.write_text("durable memory\n")
    now = time.time()

    with SessionDB() as writer:
        for session_id, age in (("expired", 40), ("recent", 1), ("open", 40), ("pinned", 40)):
            writer.create_session(session_id, "cron")
            writer.append_message(session_id, "user", session_id, timestamp=now - age * _DAY)
            if session_id != "open":
                writer.end_session(session_id, "cron_complete")
        writer.set_session_pinned("pinned", True)
        assert writer.get_messages("expired"), "expired transcript was not seeded"

        # On the original ConfigMap there is no periodic maintenance to invoke.
        helper = config_dir / "session-retention.py"
        if helper.is_file():
            sweep = runpy.run_path(str(helper))["sweep"]
            sweep()

        assert writer.get_session("expired") is None, "expired cron session still in state.db"
        assert not writer.get_messages("expired"), "expired transcript still in state.db"
        for session_id in ("recent", "open", "pinned"):
            assert writer.get_messages(session_id), f"{session_id} transcript was lost"
        assert memory.read_text() == "durable memory\n", "native memory was modified"

        writer.end_session("open", "cron_complete")
        sweep()
        assert writer.get_session("open") is not None, "maintenance ran again before the daily interval"
        writer.set_meta("last_auto_prune", str(now - 2 * _DAY))
        sweep()
        assert writer.get_session("open") is None, "a later sweep did not reclaim history while still running"
        with sqlite3.connect(home / "state.db") as conn:
            assert conn.execute("PRAGMA quick_check").fetchone() == ("ok",), "cleanup left an invalid database"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        exercise(Path(sys.argv[1]), Path(directory))
