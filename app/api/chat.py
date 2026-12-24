import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent import genie
from app.core.config import settings
from app.core.db import get_db, transaction
from app.core.errors import TwiggyError
from app.core.security import RateLimit, current_user_id
from app.models import Conversation, User
from app.services import order_service

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db)]
MyId = Annotated[str, Depends(current_user_id)]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


async def _sse(events: AsyncIterator[dict]) -> AsyncIterator[str]:
    """Server-sent events: one line of JSON for each thing that happens."""
    async for event in events:
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def stream(events: AsyncIterator[dict]) -> StreamingResponse:
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(_sse(events), media_type="text/event-stream", headers=headers)


@router.post("/chat", dependencies=[Depends(RateLimit(60))])
async def chat(data: ChatIn, user_id: MyId) -> StreamingResponse:
    if not settings.ai_key:
        raise TwiggyError("NO_AI_KEY", f"{settings.ai_provider.upper()}_API_KEY is not set on the server.", 503)
    return stream(genie.chat(user_id, data.message.strip()))


@router.get("/chat")
def history(db: Db, user_id: MyId) -> list[dict]:
    chat = db.get(Conversation, user_id)
    return [
        {"role": m["role"], "text": m["content"]}
        for m in (chat.messages if chat else [])
        if m["role"] in ("user", "assistant") and m["content"]
    ]


@router.delete("/chat")
def forget(db: Db, user_id: MyId) -> dict[str, bool]:
    if chat := db.get(Conversation, user_id):
        db.delete(chat)
    return {"ok": True}


def _order_now(user_id: str, order_id: str) -> dict:
    with transaction() as db:
        order = order_service.get_order(db, db.get(User, user_id), order_id)
        return order_service.order_out(order).model_dump()


@router.get("/orders/{order_id}/events")
async def order_events(order_id: str, user_id: MyId) -> StreamingResponse:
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
