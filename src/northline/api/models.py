"""API response models (contracts/api.md). Figures and rankings reuse the engine models."""

from __future__ import annotations

from pydantic import BaseModel


class Health(BaseModel):
    status: str
    snapshot_id: str
    data_as_of: str
    config_version: str


class ErrorBody(BaseModel):
    error: str
    valid: list[str] | None = None
