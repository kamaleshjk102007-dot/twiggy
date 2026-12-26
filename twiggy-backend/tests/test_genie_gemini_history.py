from __future__ import annotations

from types import SimpleNamespace

from app.agent import genie_agent
from app.agent.providers import LLMResponse, ToolCall


def test_genie_round_trip_persists_gemini_provider_content(monkeypatch):
    provider_content = {
        "role": "model",
        "parts": [
            {
                "functionCall": {"name": "search_restaurants", "args": {"query": "biryani"}},
                "thoughtSignature": "opaque-test-signature",
            }
        ],
    }
    conversation = SimpleNamespace(id="conversation-test")
    stored_messages = []
    user_row = SimpleNamespace(role="user", content="find biryani")
    calls = {"count": 0}

    class FakeProvider:
        def generate(self, messages, tools=None, context=None):
            calls["count"] += 1
            if calls["count"] == 1:
                return LLMResponse(
                    tool_calls=[ToolCall(id="call-test", name="search_restaurants", arguments={"query": "biryani"})],
                    model="gemini-3.5-flash-lite",
                    provider_content=provider_content,
                )
            assistant = next(message for message in messages if message.get("role") == "assistant")
            assert assistant["provider_content"] == provider_content
            assert assistant["tool_calls"][0]["name"] == "search_restaurants"
            tool_message = next(message for message in messages if message.get("role") == "tool")
            assert tool_message["name"] == "search_restaurants"
            assert '"count":19' in tool_message["content"]
            return LLMResponse(content="Found 19 restaurants.", model="gemini-3.5-flash-lite")

    monkeypatch.setattr(genie_agent, "get_or_create_conversation", lambda *_args: conversation)
    monkeypatch.setattr(genie_agent, "add_message", lambda _db, _conversation, **kwargs: stored_messages.append(kwargs))
    monkeypatch.setattr(genie_agent, "load_history", lambda *_args: [user_row])
    monkeypatch.setattr(genie_agent, "build_system_prompt", lambda _user: "system prompt")
    monkeypatch.setattr(genie_agent, "profile_context", lambda _user: {})
    monkeypatch.setattr(genie_agent, "get_provider", FakeProvider)
    monkeypatch.setattr(
        genie_agent,
        "execute_tool",
        lambda *_args: {"restaurants": [{"id": "r1"}], "count": 19},
    )

    class FakeDB:
        @staticmethod
        def commit():
            return None

    output = {}
    events = list(
        genie_agent.iter_turn(
            FakeDB(),
            SimpleNamespace(id="user-test"),
            "find biryani",
            None,
            output,
        )
    )

    persisted_call_message = next(row for row in stored_messages if row.get("tool_calls"))
    assert persisted_call_message["tool_calls"][0]["_gemini_provider_content"] == provider_content
    assert calls["count"] == 2
    assert output["content"] == "Found 19 restaurants."
    assert any(event.get("type") == "done" for event in events)
