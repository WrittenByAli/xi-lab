"""/publish — a public, append-only log of announced XIs.

There is deliberately no update or delete route: once an XI is announced it
stays on the record with its timestamp and hash.

The endpoint has no authentication (the agentic site is browser-only, with
no user accounts), so it is hardened instead:

- strict input: unknown fields refused, enums for format/gender/pitch/toss,
  length caps, no control characters or angle brackets, and the team,
  opponent and all eleven names must exist in the line-up data (the XI's
  players must have played for that team), so made-up values get a 422;
- a per-IP limit on POST (PUBLISH_RATE_LIMIT_PER_MINUTE) and a global
  hourly cap on new entries (PUBLISH_MAX_PER_HOUR), on top of the optional
  app-wide limiter;
- a hard cap on entries (PUBLISH_MAX_ENTRIES): past it, POST answers 503
  and nothing is dropped from the record;
- republishing an identical XI returns the existing entry instead of adding
  a copy;
- writes go to a temp file that is fsynced and renamed over the log, under a
  lock, so a crash or concurrent request can't leave a torn line;
- the log path is fixed (no input reaches it), and a record holds only the
  validated fields plus a timestamp and hash: no IP, headers or other
  client data;
- PUBLISH_ENABLED=false turns POST off (503); GET keeps working.

The lock is per process: run one worker (WEB_CONCURRENCY=1) or the in-memory
limits and the lock stop being global.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from backend.app import config
from backend.app.middleware import SlidingWindowLimiter
from backend.app.routers.teams import _clean_str, with_scorecard_name
from backend.app.schemas.models import Format, Gender, PitchCondition, TossDecision
from backend.app.services import artifacts

router = APIRouter()

# Fixed location. Tests monkeypatch LOG_DIR; nothing from a request is ever
# joined onto it.
LOG_DIR = artifacts.DATA / "published"
LOG_NAME = "xi_log.jsonl"

_RECORD_KEYS = (
    "team",
    "opponent",
    "format",
    "gender",
    "pitch_condition",
    "toss_decision",
    "xi",
    "published_at",
    "sha256",
)

_lock = threading.Lock()
_cache: dict[str, Any] = {"stamp": None, "entries": []}


class _Policy:
    enabled = True
    max_entries = 5000
    per_ip = SlidingWindowLimiter(5, 60.0)
    global_hourly = SlidingWindowLimiter(120, 3600.0)


policy = _Policy()


def configure(settings: config.Settings) -> None:
    """Apply the PUBLISH_* settings (called once from main.py)."""
    policy.enabled = settings.publish_enabled
    policy.max_entries = settings.publish_max_entries
    policy.per_ip = SlidingWindowLimiter(settings.publish_rate_limit_per_minute, 60.0)
    policy.global_hourly = SlidingWindowLimiter(settings.publish_max_per_hour, 3600.0)


def log_path() -> Path:
    path = (LOG_DIR / LOG_NAME).resolve()
    if path.parent != Path(LOG_DIR).resolve():  # defence in depth; LOG_NAME is constant
        raise RuntimeError("publish log path escaped its directory")
    return path


# ── input ────────────────────────────────────────────────────────────────────


def _plain_text(value: str) -> str:
    if value != value.strip():
        raise ValueError("must not start or end with whitespace")
    for ch in value:
        if ch in "<>" or unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn"):
            raise ValueError(
                "contains characters that are not allowed (control characters, < or >)"
            )
    return value


Name = Annotated[str, Field(min_length=1, max_length=100), AfterValidator(_plain_text)]


class PublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team: Name
    opponent: Name
    format: Format = "t20"
    gender: Gender = "male"
    pitch_condition: PitchCondition = "auto"
    toss_decision: TossDecision | None = None
    xi: list[Name] = Field(..., min_length=11, max_length=11)

    @model_validator(mode="after")
    def _shape(self) -> PublishRequest:
        if self.team == self.opponent:
            raise ValueError("team and opponent must be different")
        if len(set(self.xi)) != 11:
            raise ValueError("an XI needs eleven different players")
        return self


def _roster(fmt: str, gender: str) -> dict[str, frozenset[str]]:
    """team -> names of everyone who has played for it, named as
    /teams/{team}/squad names them (player_meta name, else the player id; with the
    player id added for two who share a name).
    Raises ArtifactUnavailableError (-> 503) without line-up data: an XI
    that can't be checked is not published."""

    def build(path: Path) -> dict[str, frozenset[str]]:
        lineups = artifacts.lineups(fmt, gender)
        out: dict[str, dict[str, list[str]]] = {}
        for team, pid in lineups[["team", "player_id"]].drop_duplicates().itertuples(index=False):
            pid = str(pid)
            name = _clean_str(artifacts.player_info(pid, gender).get("name"), pid)
            out.setdefault(str(team), {}).setdefault(name, []).append(pid)
        return {
            team: frozenset(names)
            | {
                with_scorecard_name(n, p)
                for n, pids in names.items()
                if len(pids) > 1
                for p in pids
            }
            for team, names in out.items()
        }

    return artifacts.cached_file(
        ("publish_roster", fmt, gender),
        artifacts.lineups_path(fmt, gender),
        build,
        f"Line-up data ({fmt}/{gender})",
    )


def _short(names: Sequence[str]) -> str:
    shown = ", ".join(n[:40] for n in list(names)[:5])
    return shown + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _check_real(req: PublishRequest) -> None:
    roster = _roster(req.format, req.gender)
    for field in ("team", "opponent"):
        if getattr(req, field) not in roster:
            raise HTTPException(
                422, f"Unknown {field}: not a {req.gender} {req.format} team in the match data"
            )
    unknown = [n for n in req.xi if n not in roster[req.team]]
    if unknown:
        raise HTTPException(422, f"Not {req.team} players in the match data: {_short(unknown)}")


# ── storage ──────────────────────────────────────────────────────────────────


def _valid_record(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and all(k in obj for k in _RECORD_KEYS)
        and isinstance(obj["xi"], list)
        and isinstance(obj["sha256"], str)
        and isinstance(obj["published_at"], str)
    )


def _entries() -> list[dict]:
    """Every well-formed record, oldest first. Cached on (mtime, size).
    Lines that don't parse or lack fields are skipped, and only known keys
    are returned, so nothing written to the file by hand leaks out."""
    path = log_path()
    try:
        st = path.stat()
    except FileNotFoundError:
        return []
    stamp = (st.st_mtime_ns, st.st_size)
    if _cache["stamp"] == stamp:
        return _cache["entries"]
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if _valid_record(obj):
            entries.append({k: obj[k] for k in _RECORD_KEYS})
    _cache.update(stamp=stamp, entries=entries)
    return entries


def _write_atomic(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".xi_log.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(lines)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _content_key(body: dict) -> str:
    return json.dumps(
        {k: body[k] for k in _RECORD_KEYS if k not in ("published_at", "sha256")},
        sort_keys=True,
        ensure_ascii=False,
    )


# ── routes ───────────────────────────────────────────────────────────────────


def _guard(request: Request) -> None:
    """Runs before the body is parsed, so junk requests count too."""
    if not policy.enabled:
        raise HTTPException(503, "Publishing is turned off on this server")
    client = request.client
    retry = policy.per_ip.hit(client.host if client else "unknown")
    if retry is not None:
        raise HTTPException(
            429, "Too many publish requests; slow down.", headers={"Retry-After": str(retry)}
        )


@router.post("", dependencies=[Depends(_guard)])
def publish(req: PublishRequest, response: Response):
    _check_real(req)
    body = req.model_dump()
    key = _content_key(body)
    with _lock:
        entries = _entries()
        for existing in entries:
            if _content_key(existing) == key:
                response.headers["X-Publish-Result"] = "existing"
                return existing
        if len(entries) >= policy.max_entries:
            raise HTTPException(503, "The public log is full")
        retry = policy.global_hourly.hit("all")
        if retry is not None:
            raise HTTPException(
                503,
                "The public log is taking no more entries this hour",
                headers={"Retry-After": str(retry)},
            )
        body["published_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        canonical = json.dumps(body, sort_keys=True, ensure_ascii=False)
        body["sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        lines = [json.dumps(e, ensure_ascii=False) + "\n" for e in entries]
        lines.append(json.dumps(body, ensure_ascii=False) + "\n")
        _write_atomic(log_path(), lines)
    response.headers["X-Publish-Result"] = "new"
    return body


@router.get("")
def list_published(
    response: Response,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1_000_000),
):
    """Newest first. `offset` skips that many of the newest entries;
    X-Total-Count gives the total."""
    entries = _entries()
    response.headers["X-Total-Count"] = str(len(entries))
    newest_first = entries[::-1]
    return newest_first[offset : offset + limit]
