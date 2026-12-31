"""The cache in front of GET /match/recommend (backend/app/services/pick_cache.py)."""

from __future__ import annotations

import os
import threading
import time

import pytest

from backend.app.routers import match
from backend.app.services import pick_cache
from backend.app.services.pick_cache import PickCache, artifacts_stamp, memory_limit, warm


def test_the_same_request_is_picked_once():
    cache, calls = PickCache(), []
    for _ in range(3):
        assert cache.get("a", lambda: calls.append(1) or "xi") == "xi"
    cache.get("b", lambda: calls.append(2) or "other")
    assert calls == [1, 2]


def test_requests_at_the_same_time_share_one_search():
    cache, calls, answers = PickCache(), [], []

    def slow():
        calls.append(1)
        time.sleep(0.1)
        return "xi"

    threads = [
        threading.Thread(target=lambda: answers.append(cache.get("a", slow))) for _ in "1234"
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == [1]
    assert answers == ["xi"] * 4


def test_a_failed_pick_is_not_kept():
    cache = PickCache()
    with pytest.raises(ValueError):
        cache.get("a", lambda: (_ for _ in ()).throw(ValueError("no")))
    assert cache.get("a", lambda: "xi") == "xi"


def test_the_oldest_pick_goes_first():
    cache = PickCache(size=2)
    for key in "abc":
        cache.get(key, lambda: 1)
    assert cache.get("c", lambda: 2) == 1
    assert cache.get("a", lambda: 2) == 2


def test_new_artifacts_change_the_stamp(tmp_path):
    assert artifacts_stamp(tmp_path) == 0
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "weights.json").write_text("{}")
    assert artifacts_stamp(tmp_path) > 0


def test_warming_goes_on_after_a_pick_that_fails():
    done = []
    warm([lambda: 1 / 0, lambda: done.append(1)], delay=0).join(5)
    assert done == [1]


def test_files_the_api_writes_itself_do_not_drop_the_picks(tmp_path):
    (tmp_path / "ratings.parquet").write_text("trained")
    before = artifacts_stamp(tmp_path)
    cached = tmp_path / "ratings.latest-t20.parquet"
    cached.write_text("written on first use")
    os.utime(cached, ns=(before + 10**10, before + 10**10))
    assert artifacts_stamp(tmp_path) == before


@pytest.mark.parametrize(
    "text,limit", [("536870912\n", 536870912), ("max\n", None), (str(2**63), None)]
)
def test_memory_limit_reads_the_container_limit(monkeypatch, tmp_path, text, limit):
    path = tmp_path / "memory.max"
    path.write_text(text)
    monkeypatch.setattr(pick_cache, "CGROUP_LIMITS", (tmp_path / "absent", path))
    assert memory_limit() == limit


@pytest.mark.parametrize("limit,warmed", [(512 * 1024**2, 0), (1024**3, 1), (None, 1)])
def test_a_small_container_does_not_warm_picks(monkeypatch, limit, warmed):
    calls = []
    monkeypatch.setattr(match, "memory_limit", lambda: limit)
    monkeypatch.setattr(match, "warm", calls.append)
    match.warm_suggested()
    assert len(calls) == warmed
