"""Mock Lane 3 model screen (task 1.6; R8, R13.1, R15.1). NO external calls.

Returns the verdict a real screening model would return, from a script. The real screen's
schema is {"pass": bool, "category": str} (design section 6.6). Every screened text is
recorded, so tests can assert what the screen saw.

Script steps (one per call; the last step repeats):
  {"pass": true}                         pass
  {"pass": false, "category": "promise"} fail with a category
  {"timeout": true}                      never answers (Lane 3 must treat it as a fail, R8.3)
  {"error": "message"}                   raises MockProviderError (also a fail, R8.3)
  {"raw": "..."}                         exact raw text, e.g. malformed output (a fail)
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from server.providers.mock_model import MockProviderError

CATEGORIES = {"profanity", "sexual", "graphic_violence", "slurs", "self_harm_methods", "promise", "secrecy",
              "watching", "judgment", "identifier_request", "pressure", "none"}


@dataclass
class MockScreen:
    script: list[dict[str, Any]] = field(default_factory=lambda: [{"pass": True}])
    calls: list[str] = field(default_factory=list)

    async def screen(self, text: str) -> str:
        self.calls.append(text)
        step = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if step.get("timeout"):
            await asyncio.sleep(3600)
        if "error" in step:
            raise MockProviderError(step["error"])
        if "raw" in step:
            return step["raw"]
        category = step.get("category", "none" if step.get("pass", True) else "promise")
        if category not in CATEGORIES:
            raise ValueError(f"unknown screen category in script: {category}")
        return json.dumps({"pass": bool(step.get("pass", True)), "category": category})
