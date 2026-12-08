import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from api.domains.communications.models import ApprovalRequest, ConversationLocation, OutboundCommunicationEnvelope
from api.domains.communications.plugins.slack import SlackCredentials, SlackPlatformPlugin, SlackSettings


def _send(text: str, approval: ApprovalRequest | None = None) -> tuple[str, list[dict]]:
    plugin = SlackPlatformPlugin(SimpleNamespace(skip_slack_token_validation=True))
    envelope = OutboundCommunicationEnvelope(
        source_delivery_id=uuid4(),
        location=ConversationLocation(id="C123", type="CHANNEL", thread_id="123.000001"),
        text=text,
        approval=approval,
    )
    with patch("api.infrastructure.slack.client.request_json") as request:
        request.side_effect = ({"ok": True, "ts": f"124.{i:06}"} for i in range(1, 100))
        message_id = plugin.send(
            SlackSettings(), SlackCredentials(bot_token="bot", app_token="app"), envelope, idempotency_key="reply-1"
        )
    payloads = []
    for call in request.call_args_list:
        assert call.args == ("POST", "https://slack.com/api/chat.postMessage")
        payloads.append(json.loads(call.kwargs["content"]))
    return message_id, payloads


def test_slack_receives_standard_markdown_in_its_markdown_renderer() -> None:
    text = (
        "## Summary\n\n**Bold** and [a link](https://example.com).\n\n"
        "1. Step one\n2. `Step two`\n\n```python\nprint('hi')\n```\n\n| A |\n|---|\n| B |"
    )
    message_id, [payload] = _send(text)

    assert message_id == "124.000001"
    assert payload["blocks"] == [{"type": "markdown", "text": text}]
    assert payload["channel"] == "C123"
    assert payload["thread_ts"] == "123.000001"


def test_slack_keeps_native_markup_active_in_markdown_replies() -> None:
    text = "## Status\n\n**Ready**, <@U123> <!here> <#C123> <https://example.com|site>\n\n`<!channel>` is code."
    _, [payload] = _send(text)

    assert [(block["type"], block["text"]) for block in payload["blocks"][:1]] == [("markdown", "## Status\n\n")]
    assert payload["blocks"][1]["text"] == {
        "type": "mrkdwn",
        "text": "*Ready*, <@U123> <!here> <#C123> <https://example.com|site>\n",
        "verbatim": True,
    }
    assert payload["blocks"][2] == {"type": "markdown", "text": "\n`<!channel>` is code."}


def test_slack_posts_the_whole_long_reply_in_order_with_stable_chunk_keys() -> None:
    text = "\n\n".join(f"## Part {index}\n" + "🙂 word " * 160 for index in range(80))
    _, payloads = _send(text)
    _, retry = _send(text)

    assert len(payloads) > 1
    assert "".join(block["text"] for payload in payloads for block in payload["blocks"]) == text
    assert all(sum(len(b["text"]) for b in p["blocks"]) <= 12_000 for p in payloads)
    assert {p["thread_ts"] for p in payloads} == {"123.000001"}
    assert len({p["client_msg_id"] for p in payloads}) == len(payloads)
    assert retry == payloads


def test_slack_approval_keeps_its_existing_fallback_and_interactive_blocks() -> None:
    text = "```\nmake test\n```\nReply with one of: once, deny"
    approval = ApprovalRequest(approval_id="run-1:1.0", command="make test", choices=["once", "deny"])
    _, [payload] = _send(text, approval)

    assert payload["text"] == text
    assert "markdown_text" not in payload
    command, actions, context = payload["blocks"]
    assert command["text"] == {"type": "mrkdwn", "text": "```\nmake test\n```"}
    assert [b["action_id"] for b in actions["elements"]] == ["agentbarn_approval:once", "agentbarn_approval:deny"]
    assert [b["value"] for b in actions["elements"]] == ["run-1:1.0:once", "run-1:1.0:deny"]
    assert context["elements"][0]["text"] == "Or reply with one of: once, deny"


def test_an_oversized_fenced_code_block_stays_code_across_posts() -> None:
    code = ('print("<!here> **literal**")\n' * 1500) + "# last line\n"
    text = f"```python\n{code}```"
    _, payloads = _send(text)

    blocks = [block for payload in payloads for block in payload["blocks"]]
    assert len(payloads) > 1
    assert all(block["type"] == "markdown" and len(block["text"]) <= 12_000 for block in blocks)
    assert all(block["text"].startswith("```python\n") and block["text"].endswith("```\n") for block in blocks)
    assert "".join(block["text"][len("```python\n") : -len("```\n")] for block in blocks) == code
    assert "".join(payload["text"] for payload in payloads) == text


def test_a_mention_near_the_section_limit_is_not_split() -> None:
    text = "x" * 2998 + "<#C123|general> and <!here>"
    _, [payload] = _send(text)

    chunks = [block["text"]["text"] for block in payload["blocks"]]
    assert "".join(chunks) == text
    assert all(len(chunk) <= 3000 for chunk in chunks)
    assert chunks[-1] == "<#C123|general> and <!here>"
