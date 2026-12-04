"""Synthesize Santa's fixed lines into static/clips/<kind>__<n>.mp3 (task 3.7, first pass, 2026-12-04).

Runs at deploy time (Render build) with ELEVENLABS_API_KEY and HFC_VOICE (the ConversationRelay voice string,
e.g. "<voice_id>-v4"; only the voice ID is used here). Existing files are kept, so a rebuild costs nothing.
Lines come from characters/santa/clips.yaml, which tests/unit/test_clip_lines.py screens with Lane 3.
Never prints a key or line text; prints file names and counts only.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "static" / "clips"
MODEL = os.environ.get("ELEVENLABS_CLIP_MODEL", "eleven_multilingual_v2")


def main() -> int:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    voice = os.environ.get("HFC_VOICE", "").strip().split("-")[0]
    if not key or not voice:
        print("make_clips: ELEVENLABS_API_KEY and HFC_VOICE are required", file=sys.stderr)
        return 1
    lines = yaml.safe_load((ROOT / "characters" / "santa" / "clips.yaml").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    made = kept = 0
    with httpx.Client(timeout=60.0) as http:
        for kind, texts in lines.items():
            for n, text in enumerate(texts, 1):
                path = OUT / f"{kind}__{n}.mp3"
                if path.exists() and path.stat().st_size > 0:
                    kept += 1
                    continue
                r = http.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128",
                              headers={"xi-api-key": key, "content-type": "application/json"},
                              json={"text": text, "model_id": MODEL,
                                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.8}})
                if r.status_code != 200:
                    print(f"make_clips: {path.name} failed with HTTP {r.status_code}", file=sys.stderr)
                    return 1
                path.write_bytes(r.content)
                made += 1
                print(f"make_clips: wrote {path.name}")
    print(f"make_clips: {made} made, {kept} kept")
    return 0


if __name__ == "__main__":
    sys.exit(main())
