"""One shared executable and instructions for both existing Agent runtimes."""

from pathlib import Path

from kubernetes import client

ARTIFACT_TOOL = (Path(__file__).parent.parent / "scripts" / "agentbarn_artifacts.py").read_text()
ARTIFACT_COMMAND = '#!/bin/sh\nexec python3 /app/config/agentbarn_artifacts.py "$@"\n'
ARTIFACT_INSTRUCTIONS = """

## Files and download links

For file requests, create the actual format in your workspace; publish finished files automatically. Keep local if asked. Never upload scratch/drafts, unrelated files or credentials. Answer explanations/snippets normally.
Run `/usr/local/bin/agentbarn-artifacts upload <file>` via terminal; no user setup, upload or extra confirmation. In workflows pass the current `--attempt-id`, never the completion capability. Save exact IDs/SHA-256 for handoffs and reuse; URLs aren't IDs.
Same CLI: `list`, `link <id>` (renew, don't reupload), `retrieve <id> <new-path>` (verified bytes).
On success reply `[Download name](URL)` with the unchanged URL. Say anyone can download until expiry (15 min default). Share only via native messaging; creating a link doesn't send it. Follow tool approvals and messaging policy. Omit commands, storage addresses and IDs/checksums unless asked.
On failure say so; offer text/summary if useful, not fake links, paths or delivery claims.
"""


def artifact_command_mount() -> client.V1VolumeMount:
    return client.V1VolumeMount(
        name="artifact-command",
        mount_path="/usr/local/bin/agentbarn-artifacts",
        sub_path="agentbarn-artifacts",
        read_only=True,
    )


def artifact_command_volume(config_name: str) -> client.V1Volume:
    return client.V1Volume(
        name="artifact-command",
        config_map=client.V1ConfigMapVolumeSource(
            name=config_name,
            items=[client.V1KeyToPath(key="agentbarn-artifacts", path="agentbarn-artifacts", mode=0o555)],
        ),
    )
