"""Starts everything: tables and data, the REST API at /api and the MCP server at /mcp."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import router
from .chat import router as chat_router
from .config import settings
from .mcp_server import mcp, mcp_app
from .rules import Refused
from .seed import seed
from .tracing import langfuse


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed()
    async with mcp.session_manager.run():
        yield
    langfuse.flush()  # send the last traces before stopping


app = FastAPI(title="Chakh", lifespan=lifespan)
# No allow_credentials: other origins must log in with a bearer token and never get the cookie.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.app_origins,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(Refused)
def refused(_: Request, e: Refused) -> JSONResponse:
    return JSONResponse({"status": "refused", "code": e.code, "message": e.message}, e.http_status)


@app.get("/healthz")
def healthz() -> dict:
    """For uptime pings. Must not touch the database, or the pings would keep Neon awake."""
    return {"ok": True}


app.include_router(router)
app.include_router(chat_router)

website = StaticFiles(directory=settings.web_dir, html=True, check_dir=False)


async def mcp_or_website(scope, receive, send) -> None:
    await (mcp_app if scope["path"].rstrip("/") == "/mcp" else website)(scope, receive, send)


app.mount("/", mcp_or_website)  # keep last, because it answers every path not matched above
