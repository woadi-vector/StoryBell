"""ASGI application factory.

Task 2.3 adds the signed Twilio webhooks and the `/relay` socket, and task 2.4 adds the `/ui` channel.\nThe API routes (`/api/...`) and the author test path arrive in later Phase 2 tasks, and until they do
the mock eval run is expected to fail on every case that needs them (task 1.8).

`create_app(test_deps=...)` is the eval harness's entry point (evals/driver.py). Real settings
come from the environment. With no auth token or public URL configured, every signed endpoint
refuses (fail closed), and only `/healthz` answers.
"""
from __future__ import annotations

from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute

from server import relay, ui_channel, webhooks
from server.settings import Settings
from server.state import AppState, RelayHandlers


async def healthz(_: Request) -> JSONResponse:
    return JSONResponse({"ok": True})


def create_app(test_deps: Any | None = None, *, relay_handlers: RelayHandlers | None = None) -> Starlette:
    settings = Settings.from_test_deps(test_deps) if test_deps is not None else Settings.from_env()
    app = Starlette(routes=[
        Route("/healthz", healthz),
        *webhooks.routes,
        WebSocketRoute("/relay", relay.relay_endpoint),
        WebSocketRoute("/ui", ui_channel.ui_endpoint),
    ])
    app.state.hfc = AppState(settings=settings, handlers=relay_handlers or RelayHandlers())
    return app


app = create_app()
