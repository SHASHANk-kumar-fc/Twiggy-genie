"""Checks how we talk to OpenAI, without calling it."""

import asyncio
from types import SimpleNamespace

import openai
import pytest

from app.agent import llm

CALL = {"id": "call_1", "function": {"name": "view_cart", "arguments": "{}"}}


def test_saved_messages_become_openai_items():
    messages = [
        {"role": "user", "content": "show my cart"},
        {"role": "assistant", "content": None, "tool_calls": [CALL]},
        {"role": "tool", "tool_call_id": "call_1", "content": "{}"},
        {"role": "assistant", "content": "It is empty."},
    ]
    assert llm.to_input(messages) == [
        {"role": "user", "content": "show my cart"},
        {"type": "function_call", "call_id": "call_1", "name": "view_cart", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "call_1", "output": "{}"},
        {"role": "assistant", "content": "It is empty."},
    ]


def test_raw_items_are_sent_back_unchanged():
    raw = [{"type": "reasoning", "id": "rs_1", "encrypted_content": "abc"}]
    message = llm.Reply(text="Hi", raw_items=raw).as_message()
    assert llm.to_input([message]) == raw


def test_a_failed_answer_is_an_error(monkeypatch):
    async def events():
        yield SimpleNamespace(type="response.failed")

    async def create(**_):
        return events()

    async def read():
        return [p async for p in llm.stream("", [], [], llm.Usage(), llm.Reply())]

    monkeypatch.setattr(llm, "client", SimpleNamespace(responses=SimpleNamespace(create=create)))
    with pytest.raises(openai.OpenAIError):
        asyncio.run(read())


def test_gemini_calls_in_pieces_are_joined_and_signed(monkeypatch):
    def chunk(calls=(), content=None, usage=None):
        delta = SimpleNamespace(content=content, tool_calls=[
            SimpleNamespace(
                id=id_, function=SimpleNamespace(name=name, arguments=args),
                model_extra={"extra_content": signature} if signature else {},
            )
            for id_, name, args, signature in calls
        ])
        return SimpleNamespace(choices=[SimpleNamespace(delta=delta)], usage=usage)

    used = SimpleNamespace(prompt_tokens=100, total_tokens=130, prompt_tokens_details=None)
    sent = {}

    async def chunks():
        yield chunk(content="Looking")
        yield chunk([("a", "get_menu", '{"restaurant', "sig")])
        yield chunk([(None, None, '_id":"R001"}', None)])
        yield chunk([("", "view_cart", "{}", None)], usage=used)

    async def create(**request):
        sent.update(request)
        return chunks()

    async def read():
        tool = {"type": "function", "name": "view_cart", "description": "", "parameters": {}}
        return [p async for p in llm.stream("Rules", messages, [tool], usage, reply)]

    messages, usage, reply = [{"role": "user", "content": "hi"}], llm.Usage(), llm.Reply()
    monkeypatch.setattr(llm.settings, "ai_provider", "gemini")
    chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(llm, "client", SimpleNamespace(chat=chat))
    assert asyncio.run(read()) == ["Looking"]

    menu, cart = reply.tool_calls
    assert menu["function"]["arguments"] == '{"restaurant_id":"R001"}'
    assert menu["extra_content"] == "sig" and cart["id"].startswith("call_")
    assert usage.output_tokens == 30
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    again = llm.to_chat([reply.as_message()])[0]["tool_calls"][0]
    assert again["type"] == "function" and again["extra_content"] == "sig"
