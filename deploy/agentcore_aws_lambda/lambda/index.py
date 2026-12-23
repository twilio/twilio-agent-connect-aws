"""
Lambda Function - Twilio Webhook Proxy with TAC Integration

Endpoints:
- /twiml: Voice calls (generates TwiML using TAC)
- /webhook: Conversation webhooks (forwards to AgentCore)
"""

import os

from credentials import fetch_twilio_auth_token
from tac.core.logging import setup_logging
from tac.models.voice import TwiMLOptions

from tac_aws.proxy import AgentCoreLambdaProxy

# TAC isn't constructed here, so install the SDK's scrubbing log formatters directly.
setup_logging(log_level=os.environ.get("TWILIO_LOG_LEVEL", "INFO"), log_format="json")

# Environment variables
AGENTCORE_RUNTIME_ARN = os.environ["AGENTCORE_RUNTIME_ARN"]
TWILIO_SECRET_ARN = os.environ["TWILIO_SECRET_ARN"]
TWILIO_CONVERSATION_CONFIGURATION_ID = os.environ["TWILIO_CONVERSATION_CONFIGURATION_ID"]
TWILIO_PHONE_NUMBER = os.environ["TWILIO_PHONE_NUMBER"]

# Fetch Twilio auth token from Secrets Manager
twilio_auth_token = fetch_twilio_auth_token(TWILIO_SECRET_ARN)

proxy = AgentCoreLambdaProxy(
    agentcore_runtime_arn=AGENTCORE_RUNTIME_ARN,
    conversation_configuration_id=TWILIO_CONVERSATION_CONFIGURATION_ID,
    twilio_auth_token=twilio_auth_token,
    # Calls to any other number routed to this webhook are rejected.
    phone_numbers=[TWILIO_PHONE_NUMBER],
    # ConversationRelay TwiML customization. Every <ConversationRelay>
    # attribute is available here (voice, language, interruptible, ...);
    # for per-call overrides use proxy.on_inbound_call_twiml().
    # No welcome_greeting here — it never reaches the caller on AgentCore; the
    # agent sends it over the WebSocket instead (see agent/main.py).
    twiml_options=TwiMLOptions(interruptible="speech"),
)

# Expose lambda_handler for AWS Lambda runtime
lambda_handler = proxy.lambda_handler
