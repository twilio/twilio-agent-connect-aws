"""AWS Bedrock Agent connector with channel management."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from tac import PartnerConnector
from tac.adapters import MemoryPromptBuilder
from tac.channels.chat import ChatChannelConfig
from tac.channels.rcs import RCSChannelConfig
from tac.channels.sms import SMSChannelConfig
from tac.channels.voice import VoiceChannelConfig
from tac.channels.whatsapp import WhatsAppChannelConfig
from tac.core.logging import get_logger
from tac.core.tac import TAC
from tac.models.session import ConversationSession
from tac.models.tac import TACMemoryResponse

from tac_aws._errors import describe_error, traceback_is_safe
from tac_aws._version import __version__ as _tac_aws_version
from tac_aws.connectors.channels import ConnectorChannels

if TYPE_CHECKING:
    from mypy_boto3_bedrock_agent_runtime.client import AgentsforBedrockRuntimeClient
    from mypy_boto3_bedrock_agent_runtime.type_defs import (
        InvokeAgentRequestTypeDef,
        InvokeAgentResponseTypeDef,
    )

logger = get_logger(__name__)


class BedrockConnector:
    """
    Connector for AWS Bedrock Agents with multi-channel support.

    Supports two usage patterns:

    1. Simple config-based (recommended for most users)
    2. Custom invoke function (for advanced use cases needing dynamic behavior)

    Args:
        tac: TAC instance for channel integration
        bedrock_client: AWS Bedrock Agent Runtime client (required if using config)
        config: Static configuration dict for invoke_agent() call (InvokeAgentRequestTypeDef).
            Required fields agentId, agentAliasId will be used. sessionId and inputText
            are auto-injected by connector. (required if using config pattern)
        invoke_fn: Custom function to invoke agent. Receives:

            - context: ConversationSession with conversation_id, channel, etc.
            - user_message: The user's message text
            - memory_context: Optional memory context string (from TAC memory)

            Returns: InvokeAgentResponseTypeDef from client.invoke_agent()
            (required if not using config pattern)
        sms_config: Optional SMS channel configuration (SMSChannelConfig or dict)
        voice_config: Optional Voice channel configuration (VoiceChannelConfig or dict)
        rcs_config: Optional RCS channel tuning (RCSChannelConfig or dict). RCS
            itself is enabled by setting `TWILIO_RCS_SENDER_ID`.
        whatsapp_config: Optional WhatsApp channel tuning (WhatsAppChannelConfig
            or dict). WhatsApp itself is enabled by setting `TWILIO_WHATSAPP_NUMBER`.
        chat_config: Optional Chat channel configuration (ChatChannelConfig or dict)

    Attributes:
        channels: The full `ConnectorChannels` set. `channels.messaging` is the
            list to hand a server as `messaging_channels=`.
        voice: VoiceChannel instance for voice conversations
        sms: SMSChannel, or None without Conversation Orchestrator
        chat: ChatChannel, or None without Conversation Orchestrator
        rcs: RCSChannel, or None when no RCS sender ID is configured
        whatsapp: WhatsAppChannel, or None when no WhatsApp number is configured

    Example (Simple - Recommended):
        ```python
        import boto3
        from tac import TAC, TACConfig
        from tac.server import TACFastAPIServer
        from tac_aws.connectors import BedrockConnector

        tac = TAC(config=TACConfig.from_env())
        client = boto3.client("bedrock-agent-runtime", region_name="us-east-1")

        # Simple config-based approach
        connector = BedrockConnector(
            tac=tac,
            bedrock_client=client,
            config={
                "agentId": "AGENT123",
                "agentAliasId": "TSTALIASID",
                "enableTrace": False,  # Optional parameters
            }
        )

        server = TACFastAPIServer(
            tac=tac,
            voice_channel=connector.voice,
            messaging_channels=connector.channels.messaging,
        )
        server.start()
        ```

    Example (Advanced - Custom Logic):
        ```python
        import boto3
        from tac import TAC, TACConfig
        from tac.models.session import ConversationSession
        from tac.server import TACFastAPIServer
        from tac_aws.connectors import BedrockConnector

        tac = TAC(config=TACConfig.from_env())
        client = boto3.client("bedrock-agent-runtime", region_name="us-east-1")

        # Custom invoke function for dynamic behavior
        def invoke_agent(
            context: ConversationSession,
            user_message: str,
            memory_context: str | None
        ):
            # Dynamic agent selection based on channel
            agent_id = "VOICE_AGENT" if context.channel == "VOICE" else "SMS_AGENT"

            full_message = user_message
            if memory_context:
                full_message = f"{memory_context}\\n\\nUser: {user_message}"

            return client.invoke_agent(
                agentId=agent_id,
                agentAliasId="TSTALIASID",
                sessionId=context.conversation_id,
                inputText=full_message
            )

        connector = BedrockConnector(tac=tac, invoke_fn=invoke_agent)

        server = TACFastAPIServer(
            tac=tac,
            voice_channel=connector.voice,
            messaging_channels=connector.channels.messaging,
        )
        server.start()
        ```
    """

    def __init__(
        self,
        tac: TAC,
        bedrock_client: AgentsforBedrockRuntimeClient | None = None,
        config: InvokeAgentRequestTypeDef | dict[str, Any] | None = None,
        invoke_fn: Callable[[ConversationSession, str, str | None], InvokeAgentResponseTypeDef]
        | None = None,
        sms_config: SMSChannelConfig | dict[str, Any] | None = None,
        voice_config: VoiceChannelConfig | dict[str, Any] | None = None,
        rcs_config: RCSChannelConfig | dict[str, Any] | None = None,
        whatsapp_config: WhatsAppChannelConfig | dict[str, Any] | None = None,
        chat_config: ChatChannelConfig | dict[str, Any] | None = None,
    ) -> None:
        """
        Initialize Bedrock Agent connector.

        Args:
            tac: TAC instance
            bedrock_client: AWS Bedrock Agent Runtime client (required if using config)
            config: Static invoke_agent config dict (required if using config pattern)
            invoke_fn: Custom invoke function (required if not using config pattern)
            sms_config: Optional SMS channel configuration
            voice_config: Optional Voice channel configuration
            rcs_config: Optional RCS channel tuning; TWILIO_RCS_SENDER_ID enables RCS
            whatsapp_config: Optional WhatsApp channel tuning;
                TWILIO_WHATSAPP_NUMBER enables WhatsApp
            chat_config: Optional Chat channel configuration

        Raises:
            ValueError: If both invoke_fn and config are provided, or neither are provided
        """
        self.tac = tac
        self.tac.register_partner_connector(PartnerConnector.AWS_BEDROCK, _tac_aws_version)

        # Validate: Either invoke_fn OR (bedrock_client + config)
        if invoke_fn is not None:
            if bedrock_client is not None or config is not None:
                raise ValueError(
                    "Cannot use both invoke_fn and config-based approach. "
                    "Provide either invoke_fn OR (bedrock_client + config)."
                )
            self.invoke_fn = invoke_fn
            logger.debug("BedrockConnector initialized with custom invoke_fn")
        elif bedrock_client is not None and config is not None:
            # Build invoke function from config
            self.invoke_fn = self._build_invoke_fn_from_config(bedrock_client, config)
            logger.debug("BedrockConnector initialized with config-based approach")
        else:
            raise ValueError(
                "Must provide either invoke_fn OR (bedrock_client + config). "
                "Got neither or incomplete config parameters."
            )

        # Create channels
        self.channels = ConnectorChannels(
            tac,
            voice_config=voice_config,
            sms_config=sms_config,
            rcs_config=rcs_config,
            whatsapp_config=whatsapp_config,
            chat_config=chat_config,
        )
        self.voice = self.channels.voice
        self.sms = self.channels.sms
        self.rcs = self.channels.rcs
        self.whatsapp = self.channels.whatsapp
        self.chat = self.channels.chat

        # Register callbacks with TAC
        self.tac.on_message_ready(self._handle_message)

    def _build_invoke_fn_from_config(
        self,
        client: AgentsforBedrockRuntimeClient,
        base_config: InvokeAgentRequestTypeDef | dict[str, Any],
    ) -> Callable[[ConversationSession, str, str | None], InvokeAgentResponseTypeDef]:
        """
        Build an invoke function from static config.

        Args:
            client: Bedrock Agent Runtime client
            base_config: Base configuration for invoke_agent

        Returns:
            Function that invokes agent with merged config
        """

        def invoke_with_config(
            context: ConversationSession,
            user_message: str,
            memory_context: str | None,
        ) -> InvokeAgentResponseTypeDef:
            # Build full message with memory context
            full_message = user_message
            if memory_context:
                full_message = f"{memory_context}\n\nUser: {user_message}"

            # Merge base config with auto-injected values
            merged_config: dict[str, Any] = {
                **base_config,
                "sessionId": context.conversation_id,
                "inputText": full_message,
            }

            return client.invoke_agent(**merged_config)

        return invoke_with_config

    async def _handle_message(
        self,
        user_message: str,
        context: ConversationSession,
        memory_response: TACMemoryResponse | None,
    ) -> str | None:
        """
        Handler that processes messages through user's invoke function and routes responses.

        Builds memory context if available, calls user's invoke function,
        then parses the streaming response.

        Args:
            user_message: The user's message text
            context: Conversation session with metadata
            memory_response: Retrieved memory (if memory_mode="always")
        """
        try:
            # Build memory context if available
            memory_context: str | None = None
            if memory_response:
                memory_context = MemoryPromptBuilder.build(memory_response, context)

            # Call user's invoke function to get response object
            response = self.invoke_fn(context, user_message, memory_context)

            # Parse streaming response
            response_text = self._parse_response(response)

            # Route response to the appropriate channel
            await self.channels.send(context, response_text)

        except Exception as e:
            logger.error(
                "Error processing message",
                conversation_id=context.conversation_id,
                error=describe_error(e),
                exc_info=traceback_is_safe(e),
            )
            # Send error response
            error_msg = "I encountered an error processing your message. Please try again."
            await self.channels.send(context, error_msg)

        return None

    def _parse_response(self, response: InvokeAgentResponseTypeDef) -> str:
        """
        Parse streaming response from invoke_agent.

        Args:
            response: InvokeAgentResponseTypeDef from client.invoke_agent()

        Returns:
            Response text string
        """
        # Parse streaming completion
        full_response = ""
        for event in response.get("completion", []):
            if "chunk" in event:
                chunk = event["chunk"]
                if "bytes" in chunk:
                    text = chunk["bytes"].decode("utf-8")
                    full_response += text

        return full_response.strip()
