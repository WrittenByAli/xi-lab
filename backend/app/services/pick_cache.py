"""Remember recommended XIs, so the same match is picked once.

A pick takes several seconds of simulation, and the same request always gives the same
XI: the search runs on fixed random draws. The key holds the whole request, the search
settings and the trained files' timestamps, so new artifacts are never answered from an
old pick. Two visitors who ask for the same match at once wait for one search, not two.
In memory and per process, like the rest of this API's caches.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

log = logging.getLogger("xilab.picks")

MODELS = Path(__file__).resolve().parents[3] / "data" / "processed" / "models"
MAX_PICKS = 256
# Warming beside a first page load needs about 450 MB, and the hosts with less have little
# CPU too, where it would slow the visitors it is meant to help.
WARM_NEEDS = 768 * 1024 * 1024
CGROUP_LIMITS = (
    Path("/sys/fs/cgroup/memory.max"),
    Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
)


def artifacts_stamp(root: Path = MODELS) -> int:
    """The newest change to any trained file. The latest-rows files (artifacts.py) are left
    out: the API writes them itself on first use, from the trained files."""
    files = (p for p in root.rglob("*") if p.is_file() and ".latest-" not in p.name)
    return max((p.stat().st_mtime_ns for p in files), default=0)


def memory_limit() -> int | None:
    """The container's memory limit in bytes, or None when there is none."""
    for path in CGROUP_LIMITS:
        try:
            value = int(path.read_text().strip())
        except (OSError, ValueError):  # no such file, or "max"
            continue
        if value < 1 << 50:  # cgroup v1 writes a huge number for "no limit"
            return value
    return None


class PickCache:
    def __init__(self, size: int = MAX_PICKS) -> None:
        self.size = size
        self._picks: OrderedDict[Any, Any] = OrderedDict()
        self._running: dict[Any, threading.Lock] = {}
        self._lock = threading.Lock()

    def get(self, key: Any, pick: Callable[[], Any]) -> Any:
        with self._lock:
            if key in self._picks:
                self._picks.move_to_end(key)
                return self._picks[key]
            running = self._running.setdefault(key, threading.Lock())
        with running:
            with self._lock:
                if key in self._picks:
                    return self._picks[key]
            try:
                value = pick()  # an error is raised to the caller and never kept
                with self._lock:
                    self._picks[key] = value
                    while len(self._picks) > self.size:
                        self._picks.popitem(last=False)
                return value
            finally:
                with self._lock:
                    self._running.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._picks.clear()


def warm(jobs: Iterable[Callable[[], Any]], delay: float = 5.0) -> threading.Thread:
    """Run some picks in the background after startup, one at a time. A pick that fails is
    skipped: it is only a head start."""

    def run() -> None:
        time.sleep(delay)
        for job in jobs:
            try:
                job()
            except Exception as exc:
                log.warning("could not warm a pick", extra={"error": type(exc).__name__})

    thread = threading.Thread(target=run, name="warm-picks", daemon=True)
    thread.start()
    return thread
