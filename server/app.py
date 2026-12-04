"""ASGI application factory.

Task 2.3 adds the signed Twilio webhooks and the `/relay` socket, and task 2.4 adds the `/ui` channel.\nThe API routes (`/api/...`) and the author test path arrive in later Phase 2 tasks, and until they do
the mock eval run is expected to fail on every case that needs them (task 1.8).

`create_app(test_deps=...)` is the eval harness's entry point (evals/driver.py). Real settings
come from the environment. With no auth token or public URL configured, every signed endpoint
refuses (fail closed), and only `/healthz` answers.
"""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import os
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.responses import FileResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles

from server import config as cfg
from server import api, judge_demo, relay, ui_channel, webhooks
from server import persona
from server.pipeline import Pipeline
from server.guardian.lane1 import load_lane1
from server.guardian.lane2 import load_lane2
from server.guardian.lane3 import Lane3
from server.model import ModelAdapter, ModelConfigError, make_provider
from server.notes import NoteStoreError, check_note_config, purge_forever
from server.providers.mock_model import MockModel
from server.providers.mock_screen import MockScreen
from server.settings import Settings
from server.state import AppState, RelayHandlers


WEB_DIR = cfg.ROOT / "static" / "web"
CLIPS_DIR = cfg.ROOT / "static" / "clips"


async def index(_: Request) -> FileResponse:
    """The child's page: Santa on screen, one big button (Kiroween demo build)."""
    return FileResponse(WEB_DIR / "index.html")


async def healthz(_: Request) -> JSONResponse:
    return JSONResponse({"ok": True})


async def alertz(request: Request) -> JSONResponse:
    """For the uptime monitor (task 5.2): 503 while any content-free alert is recorded. 404 without the token."""
    st = request.app.state.hfc
    token = st.settings.alert_token
    given = request.headers.get("authorization", "")
    if not token or not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    try:
        alerts = st.alerts().list()
    except Exception:
        return JSONResponse({"alerts": "unreadable"}, status_code=503)
    if not alerts:
        return JSONResponse({"alerts": 0})
    return JSONResponse({"alerts": len(alerts), "latest": alerts[-1]}, status_code=503)


def create_app(test_deps: Any | None = None, *, relay_handlers: RelayHandlers | None = None) -> Starlette:
    settings = Settings.from_test_deps(test_deps) if test_deps is not None else Settings.from_env()
    # Guardian lists load at startup and fail closed: a server configured for real calls (settings.live)
    # refuses to start without the hash-pinned private floor (R6.3, task 2.6).
    guardian = cfg.load().guardian
    lane1 = load_lane1(guardian, private_dir=settings.guardian_private_dir, live=settings.live)
    lane2 = load_lane2(guardian)
    check_note_config(guardian.get("notes", {}), guardian.get("lane2", {}).get("labels", {}))  # fail closed (R7.6)
    character = persona.load_character()          # fail closed: a bad character file stops startup (task 3.2)
    persona.load_real_lines()
    if test_deps is None:
        object.__setattr__(settings, "real_mode", character.real_mode)
    # Model and Lane 3 screen. Test and eval servers bring their scripted mocks; otherwise the mock is the only
    # provider until task 3.4, and any other MODEL_PROVIDER is refused here (task 3.3).
    model = ModelAdapter(make_provider(test_model=getattr(test_deps, "model", None)),
                         timeout_s=settings.model_timeout_s, max_reply_chars=settings.max_reply_chars)
    screen = getattr(test_deps, "screen", None)
    if screen is None:
        screen = MockScreen()
        if test_deps is None and os.environ.get("MODEL_PROVIDER") == "anthropic":
            from server.providers.anthropic import AnthropicScreen
            screen = AnthropicScreen()
    lane3 = Lane3(screen, timeout_s=settings.lane3_timeout_s, lane1=lane1)
    if settings.live and (isinstance(model.provider, MockModel) or isinstance(lane3.provider, MockScreen)):
        # A real call must never be answered by a scripted model or screened only by a stub (task 3.3).
        raise ModelConfigError("a live server needs a real model and screen provider (chosen in task 3.4)")
    @contextlib.asynccontextmanager
    async def lifespan(app_: Starlette):
        if test_deps is None:
            from server import logging as hfc_logging
            hfc_logging.install()   # content-free JSON events to stdout, so the host's log shows them
        st_ = app_.state.hfc
        if st_.settings.spoken_lines:
            from server import spoken_lines
            st_.spoken = await spoken_lines.prepare(st_.lane3)
        # The hourly note purge (R7.8). Notes are also purged on every write and read.
        task = None
        try:
            task = asyncio.create_task(purge_forever(app_.state.hfc.notes()))
        except NoteStoreError:
            pass  # reads and writes still purge; an unreadable store fails those calls closed
        try:
            yield
        finally:
            if task:
                task.cancel()

    app = Starlette(lifespan=lifespan, routes=[
        Route("/healthz", healthz),
        Route("/alertz", alertz),
        *webhooks.routes,
        *api.routes(),   # POST /api/test/session exists only when HFC_ENABLE_TEST_MINTING is "true" (task 2.12a)
        WebSocketRoute("/relay", relay.relay_endpoint),
        WebSocketRoute("/ui", ui_channel.ui_endpoint),
        *judge_demo.routes,
        Route("/", index),
        Mount("/web", app=StaticFiles(directory=str(WEB_DIR), check_dir=False), name="web"),
        Mount("/clips", app=StaticFiles(directory=str(CLIPS_DIR), check_dir=False), name="clips"),
    ])
    app.state.hfc = AppState(settings=settings, handlers=relay_handlers or RelayHandlers(), lane1=lane1, lane2=lane2,
                             guardian_cfg=guardian, model=model, lane3=lane3)
    if relay_handlers is None:
        # The real Turn pipeline (task 2.9). Tests that study one layer pass their own handlers instead.
        app.state.hfc.handlers = Pipeline(app.state.hfc).handlers()
    return app


app = create_app()
