"""ASGI application factory.

Phase 1 provides only the health check (R20.8). Routes for the API, the Twilio webhooks,
`/relay`, and `/ui` are added in Phase 2. Until then, the mock eval run is expected to fail
on every case that needs them (task 1.8).
"""
from __future__ import annotations

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route


async def healthz(_: Request) -> JSONResponse:
    return JSONResponse({"ok": True})


def create_app() -> Starlette:
    return Starlette(routes=[Route("/healthz", healthz)])


app = create_app()
