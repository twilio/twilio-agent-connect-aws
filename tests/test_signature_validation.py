"""Signature validation against requests signed with a real Auth Token."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock
from urllib.parse import urlencode

import pytest

pytest.importorskip("twilio.request_validator")
from twilio.request_validator import RequestValidator  # noqa: E402

from tac_aws.proxy.validation import TwilioSignatureValidator  # noqa: E402

AUTH_TOKEN = "test_auth_token_0123456789abcdef"
HOST = "abc123.lambda-url.us-east-1.on.aws"
SIGNER = RequestValidator(AUTH_TOKEN)

FORM = {"CallSid": "CA1234567890abcdef", "From": "+15551234567", "To": "+15557654321"}
WEBHOOK = {"eventType": "COMMUNICATION_CREATED", "data": {"conversationId": "conv_test_1"}}


def _form_event(params: dict[str, str], *, signed_params: dict[str, str] | None = None) -> dict:
    url = f"https://{HOST}/twiml"
    signature = SIGNER.compute_signature(url, signed_params or params)
    return {
        "headers": {
            "host": HOST,
            "content-type": "application/x-www-form-urlencoded",
            "x-twilio-signature": signature,
        },
        "rawPath": "/twiml",
        "rawQueryString": "",
        "body": urlencode(params),
    }


def _json_event(body: str, *, signed_body: str | None = None, with_hash: bool = True) -> dict:
    query = urlencode({"bodySHA256": SIGNER.compute_hash(signed_body or body)}) if with_hash else ""
    url = f"https://{HOST}/webhook" + (f"?{query}" if query else "")
    return {
        "headers": {
            "host": HOST,
            "content-type": "application/json",
            "x-twilio-signature": SIGNER.compute_signature(url, {}),
        },
        "rawPath": "/webhook",
        "rawQueryString": query,
        "body": body,
    }


class TestRealSignatures:
    def test_signed_form_request_is_valid(self) -> None:
        assert TwilioSignatureValidator(AUTH_TOKEN).validate(_form_event(FORM)) is True

    def test_tampered_form_param_is_invalid(self) -> None:
        tampered = {**FORM, "From": "+15550000000"}
        event = _form_event(tampered, signed_params=FORM)

        assert TwilioSignatureValidator(AUTH_TOKEN).validate(event) is False

    def test_other_auth_token_is_invalid(self) -> None:
        assert TwilioSignatureValidator("another_token").validate(_form_event(FORM)) is False

    def test_signed_json_request_is_valid(self) -> None:
        event = _json_event(json.dumps(WEBHOOK))

        assert TwilioSignatureValidator(AUTH_TOKEN).validate(event) is True

    def test_tampered_json_body_is_invalid(self) -> None:
        tampered = json.dumps({**WEBHOOK, "eventType": "CONVERSATION_UPDATED"})
        event = _json_event(tampered, signed_body=json.dumps(WEBHOOK))

        assert TwilioSignatureValidator(AUTH_TOKEN).validate(event) is False

    def test_json_body_without_body_hash_is_invalid(self) -> None:
        event = _json_event(json.dumps(WEBHOOK), with_hash=False)

        assert TwilioSignatureValidator(AUTH_TOKEN).validate(event) is False


class TestLambdaHandlerRejectsUnsigned:
    @pytest.fixture
    def proxy(self) -> Any:
        proxy_module = pytest.importorskip("tac_aws.proxy")
        proxy = proxy_module.AgentCoreLambdaProxy(
            agentcore_runtime_arn="arn:aws:bedrock:us-east-1:123456789012:runtime/test",
            conversation_configuration_id="test-config",
            twilio_auth_token=AUTH_TOKEN,
            aws_region="us-east-1",
        )
        proxy.agent_core_client = MagicMock()
        proxy.agentcore_runtime_client = MagicMock()
        return proxy

    def test_signed_webhook_is_forwarded(self, proxy: Any) -> None:
        response = proxy.lambda_handler(_json_event(json.dumps(WEBHOOK)), None)

        assert response["statusCode"] == 200
        proxy.agent_core_client.invoke_agent_runtime.assert_called_once()

    @pytest.mark.parametrize(
        "event",
        [
            pytest.param(
                _json_event(json.dumps({**WEBHOOK, "x": 1}), signed_body=json.dumps(WEBHOOK)),
                id="tampered_body",
            ),
            pytest.param(_json_event(json.dumps(WEBHOOK), with_hash=False), id="no_body_hash"),
            pytest.param(
                {**_json_event(json.dumps(WEBHOOK)), "headers": {"host": HOST}},
                id="no_signature",
            ),
        ],
    )
    def test_unsigned_webhook_gets_403_and_is_not_forwarded(
        self, proxy: Any, event: dict[str, Any]
    ) -> None:
        response = proxy.lambda_handler(event, None)

        assert response["statusCode"] == 403
        proxy.agent_core_client.invoke_agent_runtime.assert_not_called()

    def test_unsigned_voice_request_gets_403_and_no_twiml(self, proxy: Any) -> None:
        event = _form_event({**FORM, "From": "+15550000000"}, signed_params=FORM)

        response = proxy.lambda_handler(event, None)

        assert response["statusCode"] == 403
        proxy.agentcore_runtime_client.generate_presigned_url.assert_not_called()
