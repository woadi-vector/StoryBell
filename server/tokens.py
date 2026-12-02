"""Twilio Voice access tokens via a private _mint (task 2.1; R1.1, R1.9).

Adapted in shape from the author's earlier project (deadline/worker/tokens.py): one private
_mint, and public mint functions that take no grant arguments, so no caller can widen a grant.

The only public minter, mint_voice_token(identity), issues a Voice grant that:
  - allows outgoing calls to our TwiML App only (outgoing_application_sid), and
  - disables incoming calls (incoming_allow=False).
The TTL comes from config (app.voice_token_ttl_s). Credentials are read from the environment
here and nowhere else; no value is logged, returned to a client, or put in an error message.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping

from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant

from server import config as cfg

# Opaque, unique per session, free of PII: a letter, then lowercase hex. Twilio client
# identities allow letters, digits, and underscores only.
IDENTITY_RE = re.compile(r"^c[a-f0-9]{22}$")

_REQUIRED_ENV = ("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY_SID", "TWILIO_API_KEY_SECRET", "TWILIO_TWIML_APP_SID")


class TokenError(ValueError):
    """A token could not be minted. The message names a variable or rule, never a value."""


def _mint(account_sid: str, api_key_sid: str, api_key_secret: str, identity: str, ttl_s: int, grant: VoiceGrant) -> str:
    """The only place a token is signed. Private: callers cannot choose grants."""
    token = AccessToken(account_sid, api_key_sid, api_key_secret, identity=identity, ttl=ttl_s)
    token.add_grant(grant)
    jwt = token.to_jwt()
    return jwt.decode("ascii") if isinstance(jwt, bytes) else jwt


def mint_voice_token(identity: str, *, env: Mapping[str, str] | None = None) -> str:
    """Mint a just-in-time Voice token for one session identity. Takes no grant arguments."""
    if not isinstance(identity, str) or not IDENTITY_RE.fullmatch(identity):
        raise TokenError("identity must be an opaque session identity")
    source = os.environ if env is None else env
    missing = [name for name in _REQUIRED_ENV if not source.get(name)]
    if missing:
        raise TokenError("missing environment variables: " + ", ".join(missing))
    ttl_s = int(cfg.load().timing.app["voice_token_ttl_s"])
    grant = VoiceGrant(outgoing_application_sid=source["TWILIO_TWIML_APP_SID"], incoming_allow=False)
    return _mint(source["TWILIO_ACCOUNT_SID"], source["TWILIO_API_KEY_SID"], source["TWILIO_API_KEY_SECRET"],
                 identity, ttl_s, grant)
