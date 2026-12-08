"""Exercise the shipped retention sweep against the pinned Hermes SessionDB."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID

from hamcrest import assert_that, equal_to

from api.domains.agents.builders.hermes import build_hermes_config_map, build_hermes_gateway_config
from api.runtime_tests.file_sync_contract import selected_image

_DRIVER = Path(__file__).parent / "fixtures/hermes_session_retention_driver.py"


def test_hermes_prunes_expired_sessions_without_a_restart(tmp_path: Path) -> None:
    config = build_hermes_gateway_config("litellm/gpt-5", "http://litellm:4000", memory_enabled=True)
    agent_id = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    org_id = UUID("11111111-2222-3333-4444-555555555555")
    config_map = build_hermes_config_map(
        agent_id,
        org_id,
        "agent-farm",
        "Soul.",
        "Identity.",
        "User.",
        "Tools.",
        "Agents.",
        "Boot.",
        "Heartbeat.",
        config,
    )
    tmp_path.chmod(0o755)
    for name, content in config_map.data.items():
        (tmp_path / name).write_text(content)
        (tmp_path / name).chmod(0o644)

    if source := os.environ.get("HERMES_RETENTION_TEST_SOURCE"):
        # Local source-level reproduction when Docker is unavailable. CI uses the image below.
        command = [sys.executable, str(_DRIVER), str(tmp_path)]
        env = {**os.environ, "PYTHONPATH": source}
    else:
        env = None
        command = [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            "-v",
            f"{tmp_path}:/app/config:ro",
            "-v",
            f"{_DRIVER}:/driver.py:ro",
            "--entrypoint",
            "python3",
            selected_image("hermes"),
            "/driver.py",
            "/app/config",
        ]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=120, check=False)
    assert_that(result.returncode, equal_to(0), result.stdout + result.stderr)
