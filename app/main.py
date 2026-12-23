from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health
from app.mcp_server import mcp, mcp_app


@asynccontextmanager
async def lifespan(_: FastAPI):
    # The MCP server needs its session manager running while the app is up.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.include_router(health.router)
# Mounted last: anything not matched above goes to the MCP app, which serves /mcp.
app.mount("/", mcp_app)
