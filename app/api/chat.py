import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import genie
from app.core.config import settings
from app.core.db import Db, transaction
from app.core.errors import TwiggyError
from app.core.security import RateLimit, current_user_id
from app.models import Chat, User
from app.schemas.commerce import CartOut
from app.schemas.text import ShortText, Text
from app.services import cart_service, order_service

router = APIRouter(prefix="/api")
MyId = Annotated[str, Depends(current_user_id)]


class Filters(BaseModel):
    """What is set in "Browse and filter". It counts in the chat too, until the customer clears it."""

    min_rating: float = Field(0, ge=0, le=5)
    min_restaurant_rating: float = Field(0, ge=0, le=5)
    max_price: int = Field(0, ge=0, le=1_000_000)
    price_level: Literal["", "cheap", "expensive"] = ""
    sort_by: Literal["best", "rating", "restaurant_rating", "price", "eta"] = "best"


class ChatIn(BaseModel):
    message: Text = Field(min_length=1, max_length=1000)
    chat_id: ShortText | None = None  # "new" starts a chat. Empty continues the latest one.
    filters: Filters = Filters()


async def _sse(events: AsyncIterator[dict]) -> AsyncIterator[str]:
    """Server-sent events: one line of JSON for each thing that happens."""
    async for event in events:
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def stream(events: AsyncIterator[dict]) -> StreamingResponse:
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(_sse(events), media_type="text/event-stream", headers=headers)


@router.post("/chat", dependencies=[Depends(RateLimit(60))])
async def chat(data: ChatIn, user_id: MyId, request: Request) -> StreamingResponse:
    if not settings.ai_key:
        raise TwiggyError("NO_AI_KEY", f"{settings.ai_provider.upper()}_API_KEY is not set on the server.", 503)
    text = data.message
    chat_id = await run_in_threadpool(genie.open_chat, user_id, data.chat_id, text)
    return stream(genie.chat(user_id, chat_id, text, request.state.arrived, data.filters.model_dump()))


def _my_chat(db: Session, user_id: str, chat_id: str) -> Chat:
    chat = db.get(Chat, chat_id)
    if chat is None or chat.user_id != user_id:
        raise TwiggyError("CHAT_NOT_FOUND", "No such chat.", 404)
    return chat


@router.get("/chats")
def chats(db: Db, user_id: MyId) -> list[dict]:
    rows = db.execute(
        select(Chat.id, Chat.title, Chat.updated_at)
        .where(Chat.user_id == user_id).order_by(Chat.updated_at.desc()).limit(50)
    )
    return [{"chat_id": r.id, "title": r.title, "updated_at": r.updated_at.isoformat()} for r in rows]


@router.post("/chats/{chat_id}/open")
def open_chat(chat_id: ShortText, db: Db, user_id: MyId) -> CartOut:
    """The website shows this chat, or a "new" one. From now on, the menu avoids what this chat avoids."""
    if chat_id != "new":
        _my_chat(db, user_id, chat_id)
    user = db.get(User, user_id)
    genie.block_for_chat(db, user, chat_id)
    return cart_service.cart_out(cart_service.lock_cart(db, user), user)


@router.get("/chats/{chat_id}")
def read_chat(chat_id: ShortText, db: Db, user_id: MyId) -> list[dict]:
    return [
        {"role": m["role"], "text": m["content"]}
        for m in _my_chat(db, user_id, chat_id).messages
        if m["role"] in ("user", "assistant") and m["content"]
    ]


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: ShortText, db: Db, user_id: MyId) -> dict[str, bool]:
    db.delete(_my_chat(db, user_id, chat_id))
    return {"ok": True}


def _order_now(user_id: str, order_id: str) -> dict:
    with transaction() as db:
        order = order_service.get_order(db, db.get(User, user_id), order_id)
        return order_service.order_out(order).model_dump()


@router.get("/orders/{order_id}/events")
async def order_events(order_id: ShortText, user_id: MyId) -> StreamingResponse:
    """Pushes the order each time its status changes, until it ends."""
    first = await run_in_threadpool(_order_now, user_id, order_id)

    async def watch() -> AsyncIterator[dict]:
        order = first
        yield order
        while order["status"] not in ("DELIVERED", "CANCELLED"):
            await asyncio.sleep(5)
            newer = await run_in_threadpool(_order_now, user_id, order_id)
            if newer["status"] != order["status"]:
                yield newer
            order = newer

    return stream(watch())
