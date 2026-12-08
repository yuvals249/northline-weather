"""Demo sign-in: bearer tokens mapped to user IDs, from NORTHLINE_TOKENS (FR-028, read by
`northline.env`).

Format: "user1:token1,user2:token2". Tokens are never logged.
"""

from __future__ import annotations

import hmac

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


def current_user(request: Request, authorization: str | None = Header(default=None)) -> str:
    """FastAPI dependency: the signed-in user ID, or 401."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and token:
        # Compare bytes: compare_digest raises on non-ASCII str, which turned a token typed with
        # an accented letter into a 500 instead of a 401 (T063).
        given = token.strip().encode()
        for known, user in request.app.state.tokens.items():
            if hmac.compare_digest(known.encode(), given):
                return user
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error": "sign in with a valid bearer token"},
        headers={"WWW-Authenticate": "Bearer"},
    )
