import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import account, chat, commerce, health
from app.core.errors import TwiggyError
from app.mcp_server import mcp, mcp_app
from app.seed import seed

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed()
    # The MCP server needs its session manager running while the app is up.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)


@app.exception_handler(TwiggyError)
async def twiggy_error(_: Request, error: TwiggyError) -> JSONResponse:
    return JSONResponse(error.as_dict(), status_code=error.status)


@app.exception_handler(RequestValidationError)
async def bad_input(_: Request, error: RequestValidationError) -> JSONResponse:
    # Without the input itself: a NaN or half an emoji in it can't be sent back, and crashed here.
    detail = [{k: e[k] for k in ("type", "loc", "msg")} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    request.state.arrived = time.time()  # to tell a second yes from a double tap
    response = await call_next(request)
    # Only our own script may run, so injected HTML can't steal a login.
    if not request.url.path.startswith("/docs"):
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    # The browser asks each time if a file has changed. Without this, it kept running an old app.js for hours.
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/", include_in_schema=False)
def website() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.include_router(health.router)
app.include_router(account.router)
app.include_router(chat.router)
app.include_router(commerce.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
# Mounted last: anything not matched above goes to the MCP app, which serves /mcp.
app.mount("/", mcp_app)
