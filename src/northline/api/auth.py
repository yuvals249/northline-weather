"""Demo sign-in: bearer tokens mapped to user IDs, from NORTHLINE_TOKENS (FR-028).

Format: "user1:token1,user2:token2". Tokens are never logged.
"""

from __future__ import annotations

import hmac
import os

from fastapi import Header, HTTPException, Request, status


def parse_tokens(value: str | None) -> dict[str, str]:
    """token -> user ID."""
    tokens: dict[str, str] = {}
    for pair in (value or "").split(","):
        pair = pair.strip()
        if not pair:
            continue
        user, sep, token = pair.partition(":")
        if not sep or not user.strip() or not token.strip():
            raise ValueError("NORTHLINE_TOKENS must look like 'user1:token1,user2:token2'")
        tokens[token.strip()] = user.strip()
    return tokens


def load_tokens() -> dict[str, str]:
    return parse_tokens(os.environ.get("NORTHLINE_TOKENS"))


def current_user(request: Request, authorization: str | None = Header(default=None)) -> str:
    """FastAPI dependency: the signed-in user ID, or 401."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and token:
        for known, user in request.app.state.tokens.items():
            if hmac.compare_digest(known, token.strip()):
                return user
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error": "sign in with a valid bearer token"},
        headers={"WWW-Authenticate": "Bearer"},
    )
