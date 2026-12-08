"""Payloads, user text and phone numbers must not reach the logs."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel

from tac_aws.connectors.bedrock_agentcore.websocket import stream_from_websocket

SENTINEL = "sentinel-user-text-4f2a"
PHONE = "+15558675309"


@pytest.fixture
def tac_logs(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """Capture `tac.*` records even after TAC's setup stops them propagating."""
    tac_logger = logging.getLogger("tac")
    tac_logger.addHandler(caplog.handler)
    caplog.set_level(logging.DEBUG, logger="tac")
    yield caplog
    tac_logger.removeHandler(caplog.handler)


def _logged(caplog: pytest.LogCaptureFixture) -> str:
    """Everything a handler could write: message, extra fields and traceback."""
    formatter = logging.Formatter()
    parts: list[str] = []
    for record in caplog.records:
        parts.append(record.getMessage())
        parts.extend(str(value) for value in record.__dict__.values())
        if record.exc_info:
            parts.append(formatter.formatException(record.exc_info))
    return "\n".join(parts)


class _Communication(BaseModel):
    recipients: list[str]


async def test_invalid_webhook_payload_is_not_logged(
    tac_logs: pytest.LogCaptureFixture,
) -> None:
    from tac_aws.server.agentcore_app import TACAgentCoreApp

    payload = {"recipients": f"{SENTINEL} {PHONE}"}
    channel = MagicMock()
    channel.get_channel_name.return_value = "SMS"
    channel.process_webhook = AsyncMock(
        side_effect=lambda *_: _Communication.model_validate(payload)
    )

    await TACAgentCoreApp._process_webhook(channel, payload, None)

    logged = _logged(tac_logs)
    assert SENTINEL not in logged
    assert PHONE not in logged
    assert "recipients: Input should be a valid list" in logged


async def test_invalid_agent_frame_is_not_logged(tac_logs: pytest.LogCaptureFixture) -> None:
    frames = [f"not json: {SENTINEL}"]
    agent_ws = MagicMock()
    agent_ws.__aiter__.return_value = frames

    tokens = [token async for token in stream_from_websocket(agent_ws)]

    assert tokens == []
    logged = _logged(tac_logs)
    assert "Invalid JSON from agent WebSocket" in logged
    assert SENTINEL not in logged


def test_invalid_signature_does_not_log_query_string(
    tac_logs: pytest.LogCaptureFixture,
) -> None:
    pytest.importorskip("twilio.request_validator")
    from tac_aws.proxy.validation import TwilioSignatureValidator

    event: dict[str, Any] = {
        "headers": {"host": "example.lambda-url.aws", "x-twilio-signature": "bad"},
        "rawPath": "/twiml",
        "rawQueryString": f"From=%2B15558675309&CallerName={SENTINEL}",
        "body": "",
    }

    assert TwilioSignatureValidator("test_token").validate(event) is False

    logged = _logged(tac_logs)
    assert SENTINEL not in logged
    assert "15558675309" not in logged
    assert "https://example.lambda-url.aws/twiml" in logged
