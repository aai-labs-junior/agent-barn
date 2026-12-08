import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from api.domains.agents.models import AgentType
from api.domains.communications.models import CommunicationConnection, CommunicationConnectionUpdate
from api.domains.communications.plugins.registry import PlatformPluginRegistry
from api.domains.communications.plugins.slack import SlackPlatformPlugin
from api.domains.communications.service import CommunicationsService
from api.infrastructure.crypto import decrypt_token, encrypt_token


@pytest.fixture
def slack_connection():
    agent = SimpleNamespace(id=uuid4(), organization_id=uuid4(), agent_type=AgentType.HERMES)
    key = Fernet.generate_key().decode()
    connection = CommunicationConnection(
        agent_id=agent.id,
        organization_id=agent.organization_id,
        platform_key="slack",
        display_name="Slack",
        credentials_encrypted=encrypt_token(json.dumps({"bot_token": "old-bot", "app_token": "old-app"}), key),
    )
    authorization = Mock()
    authorization.require_action.return_value = agent
    repository = Mock()
    repository.get_active_in_scope.return_value = connection
    repository.update.side_effect = lambda updated, **_: updated
    service = CommunicationsService(
        config=Mock(agent_token_encryption_key=key, api_external_url=""),
        authorization=authorization,
        repository=repository,
        addresses=Mock(),
        plugins=PlatformPluginRegistry([SlackPlatformPlugin(SimpleNamespace(skip_slack_token_validation=True))]),
        usage=Mock(),
    )
    return service, connection, key


@pytest.mark.parametrize("patch", [{"bot_token": "new-bot"}, {"bot_token": "new-bot", "app_token": "  "}])
def test_edit_replaces_only_filled_credential_fields(slack_connection, patch):
    service, connection, key = slack_connection

    result = service.update_connection(
        connection.agent_id, connection.id, CommunicationConnectionUpdate(revision=1, credentials=patch), Mock()
    )

    assert json.loads(decrypt_token(connection.credentials_encrypted, key)) == {
        "bot_token": "new-bot",
        "app_token": "old-app",
    }
    assert "credentials" not in result.model_dump()


def test_unreadable_credentials_require_a_full_replacement(slack_connection):
    service, connection, key = slack_connection
    connection.credentials_encrypted = "unreadable"
    with pytest.raises(HTTPException) as caught:
        service.update_connection(
            connection.agent_id,
            connection.id,
            CommunicationConnectionUpdate(revision=1, credentials={"bot_token": "new-bot"}),
            Mock(),
        )
    assert caught.value.status_code == 400
    assert "every credential field" in caught.value.detail
    assert connection.credentials_encrypted == "unreadable"

    service.update_connection(
        connection.agent_id,
        connection.id,
        CommunicationConnectionUpdate(revision=1, credentials={"bot_token": "new-bot", "app_token": "new-app"}),
        Mock(),
    )
    assert json.loads(decrypt_token(connection.credentials_encrypted, key)) == {
        "bot_token": "new-bot",
        "app_token": "new-app",
    }


@pytest.mark.parametrize(
    ("changes", "field", "problem"),
    [
        ({"credentials": {"bot_token": ["private-draft"]}}, "bot_token", "valid string"),
        ({"settings": {"group_policy": "private-draft"}}, "group_policy", "pattern"),
        ({"settings": {"listen_in_channel_ids": ["private-draft"]}}, "listen_in_channel_ids", "Allowed channels"),
        ({"credentials": {"private-draft": "private-draft"}}, "credentials", "Extra inputs"),
    ],
)
def test_invalid_configuration_names_the_problem_without_echoing_values(slack_connection, changes, field, problem):
    service, connection, _ = slack_connection
    with pytest.raises(HTTPException) as caught:
        service.update_connection(
            connection.agent_id, connection.id, CommunicationConnectionUpdate(revision=1, **changes), Mock()
        )
    assert caught.value.status_code == 400
    assert field in caught.value.detail
    assert problem in caught.value.detail
    assert "private-draft" not in caught.value.detail
