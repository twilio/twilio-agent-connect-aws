"""Strands tool for Twilio Memory retrieval, wrapping the core TAC memory tool."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from tac import TAC
    from tac.models.session import ConversationSession


def create_memory_tool(tac: TAC, session: ConversationSession) -> Any:
    """
    Create a Strands tool for retrieving Twilio Memory data for one conversation.

    Wraps the core SDK's ``tac.tools.create_memory_tool``, so the tool reads memories
    for the session's profile only. The model supplies the search query, never the
    profile, so a prompt can't reach another profile's memories. Create one tool per
    conversation, for example in a Strands agent factory.

    Uses the Strands @tool decorator pattern for automatic metadata extraction
    and proper tool registration.

    Args:
        tac: TAC instance; its conversation_memory_client does the retrieval
        session: Current conversation session; its profile_id is the profile searched

    Returns:
        DecoratedFunctionTool configured for memory retrieval, or None if TAC has no
        memory client or the session has no profile_id

    Example:
        ```python
        from tac import TAC, TACConfig
        from tac_aws.tools.strands import create_memory_tool

        tac = TAC(config=TACConfig.from_env())


        def agent_factory(session: ConversationSession) -> Agent:
            memory_tool = create_memory_tool(tac, session)
            return Agent(
                model="amazon.nova-pro-v1:0",
                system_prompt="You are helpful.",
                tools=[memory_tool] if memory_tool else [],
            )
        ```
    """
    memory_client = tac.conversation_memory_client
    if memory_client is None or not session.profile_id:
        return None

    from strands import tool
    from tac.tools import create_memory_tool as create_core_memory_tool

    core_tool = create_core_memory_tool(memory_client, session)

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
        try:
            return cast(dict[str, Any], await core_tool(query=query))
        except Exception as e:
            # Raise exception - Strands decorator will handle error formatting
            raise ValueError(f"Failed to retrieve memory: {str(e)}") from e

    return retrieve_twilio_memory
