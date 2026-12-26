"""One real server on a random port with a throwaway database, shared by all tests.

Uses SQLite unless TEST_DATABASE_URL points at an empty Postgres database.
"""

import os
import socket
import tempfile
import threading
import time

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["LANGFUSE_PUBLIC_KEY"] = os.environ["LANGFUSE_SECRET_KEY"] = ""
os.environ["OPENROUTER_API_KEY"] = ""  # tests must never use a real key
os.environ["READ_REQUESTS"] = "false"  # the scripted model answers one call at a time; test_genie.py turns it on
os.environ["EVAL_TOKENS_PER_MINUTE"] = "10000"

import httpx
import pytest
import uvicorn

from app.config import settings
from app.main import app
from tests.fake_model import FakeModel


def serve(asgi_app) -> str:
    """Run an app in a background thread and return its URL."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(asgi_app, port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return f"http://127.0.0.1:{port}"


@pytest.fixture(scope="session")
def base_url():
    return serve(app)


@pytest.fixture(scope="session")
def fake_model_server():
    model = FakeModel()
    settings.llm_base_url, settings.llm_api_key = serve(model.app), "test"
    return model


@pytest.fixture
def model(fake_model_server):
    fake_model_server.reset()
    return fake_model_server


@pytest.fixture
def new_user(base_url):
    """new_user(diet=..., allergens=..., city=..., budget=...) -> an HTTP client logged in as that user."""
    clients = []

    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=None) -> httpx.Client:
        profile = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        token = httpx.post(f"{base_url}/api/eval/token", json=profile).json()["token"]
        clients.append(httpx.Client(base_url=base_url, headers={"Authorization": f"Bearer {token}"}))
        return clients[-1]

    yield make
    for c in clients:
        c.close()
