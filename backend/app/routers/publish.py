"""/publish — a public, append-only log of announced XIs.

There is deliberately no update or delete route: once an XI is announced it
stays on the record with its timestamp and hash.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()

LOG = Path(__file__).resolve().parents[3] / "data" / "published" / "xi_log.jsonl"
_MAX_ENTRIES = 5000  # keeps an unauthenticated public log from growing without limit
_lock = threading.Lock()


class PublishRequest(BaseModel):
    team: str = Field(..., min_length=1, max_length=80)
    opponent: str = Field(..., min_length=1, max_length=80)
    format: str = Field("t20", pattern="^(t20|odi|test)$")
    gender: str = Field("male", pattern="^(male|female)$")
    pitch_condition: str = Field("auto", max_length=30)
    toss_decision: str | None = Field(None, pattern="^(bat|bowl)$")
    xi: list[str] = Field(..., min_length=11, max_length=11)


def _entries() -> list[dict]:
    if not LOG.exists():
        return []
    return [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines() if line]


@router.post("")
def publish(req: PublishRequest):
    if len(set(req.xi)) != 11 or any(not 0 < len(name) <= 80 for name in req.xi):
        raise HTTPException(400, "An XI needs eleven different players")
    with _lock:
        entries = _entries()
        if len(entries) >= _MAX_ENTRIES:
            raise HTTPException(503, "The public log is full")
        body = req.model_dump()
        body["published_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        canonical = json.dumps(body, sort_keys=True, ensure_ascii=False)
        body["sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(body, ensure_ascii=False) + "\n")
    return body


@router.get("")
def list_published(limit: int = 20):
    return _entries()[-max(1, min(limit, 100)) :][::-1]
