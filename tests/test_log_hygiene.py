"""Payloads, user text and phone numbers must not reach the logs."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel, ValidationError, field_validator

from tac_aws.connectors.bedrock_agentcore.websocket import stream_from_websocket

SENTINEL = "sentinel-user-text-4f2a"
PHONE = "+15558675309"
KEY = "end_user_secret_key"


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


RESPONSE_SECRET = "sentinel-response-text-9c1e"


def _client_error(operation: str) -> Exception:
    """An AWS error whose message repeats the request, as a service error can."""
    from botocore.exceptions import ClientError

    return ClientError(
        {
            "Error": {
                "Code": "ValidationException",
                "Message": f"{RESPONSE_SECRET}: {SENTINEL} {PHONE}",
            },
            "ResponseMetadata": {"HTTPStatusCode": 400},
        },
        operation,
    )


def _assert_no_content(caplog: pytest.LogCaptureFixture) -> str:
    logged = _logged(caplog)
    assert SENTINEL not in logged
    assert PHONE not in logged
    assert RESPONSE_SECRET not in logged
    return logged


def _lambda_proxy(**kwargs: Any) -> Any:
    from unittest.mock import patch

    proxy_module = pytest.importorskip("tac_aws.proxy")
    with (
        patch("tac_aws.proxy.agentcore_lambda.boto3.client"),
        patch("tac_aws.proxy.agentcore_lambda.AgentCoreRuntimeClient") as runtime_client,
    ):
        runtime_client.return_value.generate_presigned_url.return_value = "wss://presigned.test/ws"
        proxy = proxy_module.AgentCoreLambdaProxy(
            agentcore_runtime_arn="arn:aws:bedrock:us-east-1:123456789012:runtime/test",
            conversation_configuration_id="test-config",
            twilio_auth_token="test_token",
            aws_region="us-east-1",
            **kwargs,
        )
    proxy.signature_validator.validate = MagicMock(return_value=True)
    return proxy


def test_failed_webhook_forward_logs_no_request_or_response_content(
    tac_logs: pytest.LogCaptureFixture,
) -> None:
    import json

    proxy = _lambda_proxy()
    proxy.agent_core_client.invoke_agent_runtime.side_effect = _client_error("InvokeAgentRuntime")
    body = {
        "eventType": "COMMUNICATION_CREATED",
        "data": {"conversationId": "conv_1", "content": {"text": f"{SENTINEL} {PHONE}"}},
    }
    event = {"headers": {}, "rawPath": "/webhook", "body": json.dumps(body)}

    assert proxy.lambda_handler(event, None)["statusCode"] == 500

    logged = _assert_no_content(tac_logs)
    assert "InvokeAgentRuntime: status 400, error code ValidationException" in logged


def test_failed_twiml_logs_no_caller_details(tac_logs: pytest.LogCaptureFixture) -> None:
    from urllib.parse import urlencode

    proxy = _lambda_proxy()
    proxy.on_inbound_call_twiml(
        lambda request: _Communication.model_validate(
            {"recipients": f"{request.from_number} {request.extra['CallerName']}"}
        )
    )
    form = {"CallSid": "CA123", "From": PHONE, "CallerName": SENTINEL}
    event = {"headers": {}, "rawPath": "/twiml", "body": urlencode(form)}

    assert proxy.lambda_handler(event, None)["statusCode"] == 500

    logged = _assert_no_content(tac_logs)
    assert "recipients: Input should be a valid list" in logged


def test_agent_error_frame_is_not_logged(tac_logs: pytest.LogCaptureFixture) -> None:
    import json

    agent_ws = MagicMock()
    agent_ws.__aiter__.return_value = [
        json.dumps({"type": "error", "message": f"{RESPONSE_SECRET}: {SENTINEL}"})
    ]

    async def drain() -> list[str]:
        return [token async for token in stream_from_websocket(agent_ws)]

    import asyncio

    assert asyncio.run(drain()) == []
    logged = _assert_no_content(tac_logs)
    assert "Agent sent an error" in logged


def _bedrock_connector(tac: MagicMock) -> Any:
    from tac_aws.connectors import BedrockConnector

    return BedrockConnector(tac=tac, invoke_fn=MagicMock(side_effect=_client_error("InvokeAgent")))


def _strands_connector(tac: MagicMock) -> Any:
    from tac_aws.connectors import StrandsConnector

    agent = MagicMock()
    agent.invoke_async = AsyncMock(side_effect=_client_error("ConverseStream"))
    return StrandsConnector(tac=tac, agent_factory=lambda _: agent)


def _agentcore_connector(tac: MagicMock) -> Any:
    from tac_aws.connectors import BedrockAgentCoreConnector

    return BedrockAgentCoreConnector(
        tac=tac, runtime={"http": MagicMock(side_effect=_client_error("InvokeAgentRuntime"))}
    )


@pytest.mark.parametrize(
    "make_connector",
    [_bedrock_connector, _strands_connector, _agentcore_connector],
    ids=["bedrock", "strands", "agentcore"],
)
async def test_failed_agent_call_logs_no_message_or_response_content(
    tac_logs: pytest.LogCaptureFixture,
    mock_tac: MagicMock,
    make_connector: Any,
) -> None:
    from unittest.mock import patch

    from tac.models.session import ConversationSession

    session = ConversationSession(conversation_id="conv_1", profile_id="prof_1", channel="SMS")
    with (
        patch("tac_aws.connectors.channels.VoiceChannel"),
        patch("tac_aws.connectors.channels.SMSChannel") as sms_channel,
    ):
        sms_channel.return_value.send_response = AsyncMock()
        connector = make_connector(mock_tac)
        await connector._handle_message(
            user_message=f"{SENTINEL} {PHONE}", context=session, memory_response=None
        )

    logged = _assert_no_content(tac_logs)
    assert "status 400, error code ValidationException" in logged


class _EchoingModel(BaseModel):
    numbers: dict[str, int]
    caller: str

    @field_validator("caller")
    @classmethod
    def _reject(cls, value: str) -> str:
        raise ValueError(f"unknown caller {value}")


def test_validation_description_leaves_out_validator_messages_and_dict_keys() -> None:
    from tac_aws._errors import describe_error

    with pytest.raises(ValidationError) as excinfo:
        _EchoingModel.model_validate(
            {"numbers": {PHONE: SENTINEL, KEY: SENTINEL}, "caller": SENTINEL}
        )

    description = describe_error(excinfo.value)
    assert SENTINEL not in description
    assert PHONE not in description
    assert KEY not in description
    assert "numbers.*: Input should be a valid integer" in description
    assert "caller: value_error" in description


def test_traceback_of_a_wrapped_aws_error_is_not_logged() -> None:
    from tac_aws._errors import traceback_is_safe

    def wrapped(*, explicit: bool) -> BaseException:
        try:
            try:
                raise _client_error("InvokeAgentRuntime")
            except Exception as e:
                if explicit:
                    raise RuntimeError("Agent invocation failed") from e
                raise RuntimeError("Agent invocation failed")  # noqa: B904
        except RuntimeError as outer:
            return outer

    assert traceback_is_safe(wrapped(explicit=True)) is False
    assert traceback_is_safe(wrapped(explicit=False)) is False
    assert traceback_is_safe(RuntimeError("Agent invocation failed")) is True


async def test_failed_agent_call_wrapping_an_aws_error_logs_no_response_content(
    tac_logs: pytest.LogCaptureFixture, mock_tac: MagicMock
) -> None:
    from unittest.mock import patch

    from tac.models.session import ConversationSession

    from tac_aws.connectors import BedrockAgentCoreConnector

    def invoke(*_: Any, **__: Any) -> Any:
        try:
            raise _client_error("InvokeAgentRuntime")
        except Exception as e:
            raise RuntimeError("Agent invocation failed") from e

    session = ConversationSession(conversation_id="conv_1", profile_id="prof_1", channel="SMS")
    with (
        patch("tac_aws.connectors.channels.VoiceChannel"),
        patch("tac_aws.connectors.channels.SMSChannel") as sms_channel,
    ):
        sms_channel.return_value.send_response = AsyncMock()
        connector = BedrockAgentCoreConnector(tac=mock_tac, runtime={"http": invoke})
        await connector._handle_message(
            user_message=f"{SENTINEL} {PHONE}", context=session, memory_response=None
        )

    logged = _assert_no_content(tac_logs)
    assert "RuntimeError: Agent invocation failed" in logged


async def test_aws_server_logs_through_tac_logger(
    tac_logs: pytest.LogCaptureFixture, mock_tac: MagicMock
) -> None:
    """The core SDK's formatters, which scrub phones and emails, see these records."""
    from tac_aws.server import TACAWSFastAPIServer
    from tac_aws.server.middleware import ALBForwardedHeadersMiddleware

    mock_tac.config.voice_public_domain = "example.ngrok.app"
    mock_tac.config.voice_websocket_path = "/ws"
    TACAWSFastAPIServer(tac=mock_tac)
    middleware = ALBForwardedHeadersMiddleware(AsyncMock(), "example.ngrok.app")
    await middleware({"type": "http", "headers": []}, AsyncMock(), AsyncMock())

    names = {r.name for r in tac_logs.records if "ALBForwardedHeaders" in r.getMessage()}
    names |= {r.name for r in tac_logs.records if "X-Forwarded" in r.getMessage()}
    assert names == {"tac.tac_aws.server.fastapi_server", "tac.tac_aws.server.middleware"}


def test_rejected_twiml_logs_no_dialed_number(tac_logs: pytest.LogCaptureFixture) -> None:
    from urllib.parse import urlencode

    proxy = _lambda_proxy(phone_numbers=["+15550001111"])
    form = {"CallSid": "CA123", "From": "+15550002222", "To": PHONE}
    event = {"headers": {}, "rawPath": "/twiml", "body": urlencode(form)}

    assert "<Reject" in proxy.lambda_handler(event, None)["body"]

    logged = _logged(tac_logs)
    assert "Rejected inbound call" in logged
    assert PHONE not in logged
