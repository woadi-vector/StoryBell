"""Task 1.2: the skeleton imports and serves the health check."""
import importlib

from starlette.testclient import TestClient

from server.app import create_app

MODULES = [
    "server.auth", "server.sessions", "server.tokens", "server.twiml", "server.relay",
    "server.ui_channel", "server.turn", "server.redact", "server.guardian.lane1",
    "server.guardian.lane2", "server.guardian.lane3", "server.model", "server.clips",
    "server.notes", "server.limiter", "server.persona", "server.providers",
]


def test_all_skeleton_modules_import():
    for name in MODULES:
        importlib.import_module(name)


def test_healthz():
    with TestClient(create_app()) as client:
        r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}
