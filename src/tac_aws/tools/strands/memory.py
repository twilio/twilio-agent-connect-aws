"""Strands tool for Twilio Memory retrieval using TAC MemoryClient."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tac.context.memory import MemoryClient
    from tac.models.session import ConversationSession


def create_memory_tool(memory_client: MemoryClient, session: ConversationSession) -> Any:
    """
    Create a Strands tool for retrieving Twilio Memory data for one conversation.

    The tool reads memories for the session's profile only. The model supplies the
    search query, never the profile, so a prompt can't reach another profile's
    memories. Create one tool per conversation, for example in a Strands agent factory.

    Uses the Strands @tool decorator pattern for automatic metadata extraction
    and proper tool registration.

    Args:
        memory_client: Configured TAC MemoryClient instance
        session: Current conversation session; its profile_id is the profile searched

    Returns:
        DecoratedFunctionTool configured for memory retrieval

    Example:
        ```python
        from tac import TAC, TACConfig
        from tac_aws.tools.strands import create_memory_tool

        tac = TAC(config=TACConfig.from_env())


        def agent_factory(session: ConversationSession) -> Agent:
            return Agent(
                model="amazon.nova-pro-v1:0",
                system_prompt="You are helpful.",
                tools=[create_memory_tool(tac.conversation_memory_client, session)],
            )
        ```
    """
    from strands import tool

    profile_id = session.profile_id

    @tool
    async def retrieve_twilio_memory(query: str) -> dict:
        """
        Search and retrieve relevant memories for the current profile.

        Performs semantic search across the user's conversation history, observations,
        and summaries to find contextually relevant information.

        Args:
            query: What to search for in the user's memory (e.g., "preferences about food",
                   "previous complaints"), max 1024 characters

        Returns:
            Dictionary containing memory data with observations, summaries, sessions, and metadata
        """
        if not profile_id:
            raise ValueError("Failed to retrieve memory: this conversation has no profile")
        try:
            memory_response = await memory_client.retrieve_memory(
                profile_id=profile_id,
                query=query,
            )

            # Convert response to dict and return (Strands will handle serialization)
            return memory_response.model_dump(by_alias=True, exclude_none=True)

        except Exception as e:
            # Raise exception - Strands decorator will handle error formatting
            raise ValueError(f"Failed to retrieve memory: {str(e)}") from e

    return retrieve_twilio_memory
