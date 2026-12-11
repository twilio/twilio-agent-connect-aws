"""Tests for Strands memory tool."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from tac.context.memory import MemoryClient
from tac.models.session import ConversationSession

from tac_aws.tools.strands import create_memory_tool


@pytest.fixture
def mock_memory_client() -> MagicMock:
    """Create a mock MemoryClient."""
    client = MagicMock(spec=MemoryClient)
    client.retrieve_memory = AsyncMock()
    return client


@pytest.fixture
def mock_memory_response() -> MagicMock:
    """Create a mock memory response."""
    response = MagicMock()
    response.model_dump = MagicMock(
        return_value={
            "profile_id": "prof_123",
            "observations": [{"text": "User prefers Python"}],
            "summaries": [{"text": "Developer"}],
            "sessions": [],
        }
    )
    return response


def _tac(memory_client: MagicMock | None) -> MagicMock:
    tac = MagicMock()
    tac.conversation_memory_client = memory_client
    return tac


def _session(profile_id: str | None = "prof_123") -> ConversationSession:
    return ConversationSession(conversation_id="conv_456", profile_id=profile_id, channel="SMS")


async def _invoke_as_model(tool: Any, tool_input: dict[str, Any]) -> dict[str, Any]:
    """Run the tool the way a Strands agent does when the model calls it."""
    tool_use = {"toolUseId": "tool_1", "name": tool.tool_name, "input": tool_input}
    result: dict[str, Any] = {}
    async for event in tool.stream(tool_use, {}):
        result = event
    return result


class TestMemoryTool:
    """Test suite for Strands memory tool."""

    def test_create_memory_tool_returns_callable(self, mock_memory_client: MagicMock) -> None:
        tool = create_memory_tool(_tac(mock_memory_client), _session())

        assert callable(tool)
        assert tool.__name__ == "retrieve_twilio_memory"

    def test_model_can_only_pass_query(self, mock_memory_client: MagicMock) -> None:
        tool = create_memory_tool(_tac(mock_memory_client), _session())

        schema = tool.tool_spec["inputSchema"]["json"]
        assert set(schema["properties"]) == {"query"}

    @pytest.mark.asyncio
    async def test_profile_from_model_is_ignored(
        self, mock_memory_client: MagicMock, mock_memory_response: MagicMock
    ) -> None:
        mock_memory_client.retrieve_memory.return_value = mock_memory_response
        tool = create_memory_tool(_tac(mock_memory_client), _session("prof_123"))

        result = await _invoke_as_model(
            tool, {"query": "preferences", "profile_id": "prof_someone_else"}
        )

        assert result["tool_result"]["status"] == "success"
        mock_memory_client.retrieve_memory.assert_called_once_with(
            profile_id="prof_123", query="preferences"
        )

    @pytest.mark.asyncio
    async def test_memory_tool_with_query(
        self, mock_memory_client: MagicMock, mock_memory_response: MagicMock
    ) -> None:
        mock_memory_client.retrieve_memory.return_value = mock_memory_response

        tool = create_memory_tool(_tac(mock_memory_client), _session())
        result = await tool(query="Tell me about the user's programming preferences")

        mock_memory_client.retrieve_memory.assert_called_once_with(
            profile_id="prof_123",
            query="Tell me about the user's programming preferences",
        )
        assert result["profile_id"] == "prof_123"
        assert "observations" in result

    @pytest.mark.parametrize("profile_id", [None, ""])
    def test_session_without_profile_gets_no_tool(
        self, mock_memory_client: MagicMock, profile_id: str | None
    ) -> None:
        assert create_memory_tool(_tac(mock_memory_client), _session(profile_id)) is None

    def test_tac_without_memory_client_gets_no_tool(self) -> None:
        assert create_memory_tool(_tac(None), _session()) is None

    @pytest.mark.asyncio
    async def test_memory_tool_error_handling(self, mock_memory_client: MagicMock) -> None:
        mock_memory_client.retrieve_memory.side_effect = Exception("Network error")

        tool = create_memory_tool(_tac(mock_memory_client), _session())

        with pytest.raises(ValueError) as exc_info:
            await tool(query="anything")

        assert "Failed to retrieve memory" in str(exc_info.value)
        assert "Network error" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_memory_tool_model_dump_called_correctly(
        self, mock_memory_client: MagicMock, mock_memory_response: MagicMock
    ) -> None:
        mock_memory_client.retrieve_memory.return_value = mock_memory_response

        tool = create_memory_tool(_tac(mock_memory_client), _session())
        await tool(query="anything")

        mock_memory_response.model_dump.assert_called_once_with(by_alias=True, exclude_none=True)

    @pytest.mark.asyncio
    async def test_each_tool_reads_its_own_session_profile(
        self, mock_memory_response: MagicMock
    ) -> None:
        client = MagicMock(spec=MemoryClient)
        client.retrieve_memory = AsyncMock(return_value=mock_memory_response)

        tool1 = create_memory_tool(_tac(client), _session("prof_1"))
        tool2 = create_memory_tool(_tac(client), _session("prof_2"))

        await tool1(query="q")
        await tool2(query="q")

        assert [c.kwargs["profile_id"] for c in client.retrieve_memory.call_args_list] == [
            "prof_1",
            "prof_2",
        ]
