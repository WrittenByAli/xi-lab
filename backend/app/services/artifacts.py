"""Artifact loading for the API: cached, mtime-invalidated, failure-explicit.

Every model/data file the API reads goes through here so that

- each file is parsed once per process, not once per request;
- a file that is replaced on disk (a retrain, a DVC pull) is picked up on
  the next request without restarting the server: cache entries are keyed
  on the file's (mtime_ns, size);
- a missing or unreadable artifact becomes an ``ArtifactUnavailableError``
  error that main.py turns into a clean 503, instead of a 500 traceback;
- callers get per-player "latest row" lookups as dicts, so building a
  player's features is an O(1) lookup rather than a scan and sort of a
  550k-row frame per player per request.

Paths are never put into error messages or API responses.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
PROCESSED = DATA / "processed"

log = logging.getLogger("xilab.artifacts")


class ArtifactUnavailableError(RuntimeError):
    """A model or data artifact the request needs is missing or unreadable.

    ``public_message`` is safe to return to clients (no paths, no internals).
    """

    def __init__(self, public_message: str):
        super().__init__(public_message)
        self.public_message = public_message


class ArtifactMissingError(ArtifactUnavailableError):
    """The artifact file does not exist (e.g. a combination never trained)."""


class ArtifactCorruptError(ArtifactUnavailableError):
    """The artifact exists but could not be parsed."""


# ── paths ────────────────────────────────────────────────────────────────────
# Functions, not constants, so tests can monkeypatch ROOT/PROCESSED.


def ratings_path(gender: str, fmt: str = "t20") -> Path:
    base = PROCESSED / "models" / "ability" / gender
    per_format = base / f"ratings_{fmt}.parquet"
    return per_format if per_format.exists() else base / "ratings.parquet"


def snapshots_path(fmt: str, gender: str) -> Path:
    return PROCESSED / "snapshots" / fmt / gender / "snapshots.parquet"


def player_meta_path() -> Path:
    return DATA / "reference" / "player_meta.csv"


def lineups_path(fmt: str, gender: str) -> Path:
    return DATA / "interim" / fmt / gender / "lineups.parquet"


def matches_path(fmt: str, gender: str) -> Path:
    return DATA / "interim" / fmt / gender / "matches.parquet"


def venue_map_path() -> Path:
    return DATA / "reference" / "venue_map.csv"


def ball_model_path(fmt: str, gender: str) -> Path:
    return PROCESSED / "models" / "ball" / f"model_{fmt}_{gender}.lgb"


def ball_meta_path(fmt: str, gender: str) -> Path:
    return PROCESSED / "metrics" / f"ball_{fmt}_{gender}.json"


# ── mtime-keyed cache ────────────────────────────────────────────────────────

_cache: dict[tuple, tuple[tuple[int, int], Any]] = {}
_lock = threading.RLock()


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def cached_file(key: tuple, path: Path, loader: Callable[[Path], Any], what: str) -> Any:
    """Return loader(path), cached until the file's mtime/size changes.

    Raises ArtifactUnavailableError(what ...) when the file is missing or the
    loader fails (corrupt file, wrong schema).
    """
    stamp = _stamp(path)
    if stamp is None:
        raise ArtifactMissingError(f"{what} is not available on this server.")
    with _lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
    try:
        value = loader(path)
    except ArtifactUnavailableError:
        raise
    except Exception as exc:  # corrupt/truncated/wrong-format artifact
        log.error("failed to load artifact", extra={"artifact": what, "error": type(exc).__name__})
        raise ArtifactCorruptError(f"{what} could not be loaded (the file is unreadable).") from exc
    _release_arrow_memory()
    with _lock:
        _cache[key] = (stamp, value)
    return value


def _release_arrow_memory() -> None:
    """Hand Arrow's freed buffers back to the system. Its allocator keeps
    them for reuse, so after a parquet load the process holds 100-200 MB it
    no longer needs: harmless on a big machine, fatal on a 512 MB host."""
    try:
        import pyarrow as pa

        pa.default_memory_pool().release_unused()
    except Exception:  # an allocator without release_unused: nothing to free
        pass


def optional(fn: Callable[..., Any], *args: Any) -> Any:
    """fn(*args), or None when the artifact file does not exist. A file that
    exists but is corrupt still raises (-> 503): silently serving results
    without it would hide a broken deployment."""
    try:
        return fn(*args)
    except ArtifactMissingError:
        return None


def clear_cache() -> None:
    with _lock:
        _cache.clear()


# ── loaders ──────────────────────────────────────────────────────────────────


def _latest_by_player(df: pd.DataFrame) -> dict[str, dict]:
    """player_id -> that player's most recent row (by snapshot_month)."""
    if df.empty:
        return {}
    # idxmax per player picks row labels without sorting/copying the whole
    # frame (the sort+dedupe version roughly doubled peak memory on load).
    df = df.reset_index(drop=True)
    idx = df.groupby("player_id", sort=False)["snapshot_month"].idxmax()
    latest = df.loc[idx.to_numpy()]
    return {str(r["player_id"]): r for r in latest.to_dict(orient="records")}


# Columns read at once by _latest_by_player_file. A 551k-row float column is
# about 4 MB, so a slice of 8 stays near 35 MB while it is cut down.
_LATEST_COLUMN_SLICE = 8


def _latest_by_player_file(path: Path, fmt: str | None = None) -> dict[str, dict]:
    """_latest_by_player(pd.read_parquet(path)), optionally after keeping only
    rows whose ``format`` is `fmt`, without holding the whole table in memory.

    Reads the latest-rows file written at image build (``write_latest_rows``)
    when it matches `path`; otherwise cuts the full table down here.
    """
    table = _read_latest_rows(path, fmt)
    if table is None:
        table = _latest_table(path, fmt)
    if table is None or table.num_rows == 0:
        return {}
    latest = table.to_pandas().reset_index(drop=True)
    del table
    result = {str(r["player_id"]): r for r in latest.to_dict(orient="records")}
    del latest
    return result


def _latest_table(path: Path, fmt: str | None = None):
    """Each player's latest row of `path` as an Arrow table (None if no rows),
    optionally after keeping only rows whose ``format`` is `fmt`.

    Reading the full snapshot table into pandas to keep one row per player
    peaked near 500 MB, which a small host (512 MB) cannot afford. This reads
    only the key columns to find each player's latest row (the first one, on
    a tie, as idxmax does), then reads the other columns a few at a time and
    keeps only those rows. The result is the same rows, in the same order,
    with the same pandas types.
    """
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    schema = pq.read_schema(path)
    names = [n for n in schema.names if not n.startswith("__index_level_")]
    filter_on_format = fmt is not None and "format" in names
    keys = pq.read_table(
        path, columns=["player_id", "snapshot_month"] + (["format"] if filter_on_format else [])
    )
    positions = np.arange(keys.num_rows, dtype=np.int64)
    if filter_on_format:
        keep = pc.equal(pc.utf8_lower(pc.cast(keys.column("format"), pa.large_string())), fmt)
        keep = pc.fill_null(keep, False).to_numpy(zero_copy_only=False)
        keys = keys.filter(pa.array(keep))
        positions = positions[keep]
    if keys.num_rows == 0:
        return None
    month = keys.column("snapshot_month")
    if month.null_count or not pa.types.is_timestamp(month.type):
        # Not the shape this path is written for: do what idxmax does on a frame.
        frame = keys.select(["player_id", "snapshot_month"]).to_pandas()
        frame.index = positions
        rows = frame.groupby("player_id", sort=False)["snapshot_month"].idxmax().to_numpy()
    else:
        # Codes number the players in order of first appearance, as groupby(sort=False)
        # orders its groups. Sorting by (code, latest month first, file position)
        # puts each player's chosen row first in its run: the first row with the
        # latest month, as idxmax picks.
        # Combined first, so every row is coded against one dictionary.
        ids = keys.column("player_id").combine_chunks()
        codes = pc.dictionary_encode(ids).indices.to_numpy(zero_copy_only=False)
        stamps = pc.cast(month, pa.int64()).to_numpy()
        order = np.lexsort((positions, -stamps, codes))
        firsts = np.ones(order.size, dtype=bool)
        firsts[1:] = codes[order][1:] != codes[order][:-1]
        rows = positions[order[firsts]]
    del keys
    take = pa.array(np.asarray(rows, dtype=np.int64))

    columns: dict[str, pa.ChunkedArray] = {}
    for start in range(0, len(names), _LATEST_COLUMN_SLICE):
        part = pq.read_table(path, columns=names[start : start + _LATEST_COLUMN_SLICE])
        part = part.take(take)
        for name in part.column_names:
            columns[name] = part.column(name)
        del part
        _release_arrow_memory()  # between slices, so they don't pile up
    return pa.table(
        {name: columns[name] for name in names},
        schema=pa.schema([schema.field(n) for n in names]).with_metadata(schema.metadata),
    )


# ── latest-rows files ────────────────────────────────────────────────────────
# Cutting a 551k-row history down to one row per player briefly needs about
# 145 MB, more than a third of a 512 MB host, on a cold start. The images do
# it once at build time (backend/app/services/precompute.py) and save the
# result beside the source. The file records the source's size and mtime, and
# is used only while they still match, so a retrained file is never served
# from a stale cut-down.

_LATEST_SOURCE_KEY = b"xilab_latest_source"


def latest_rows_path(path: Path, fmt: str | None) -> Path:
    return path.with_name(f"{path.stem}.latest-{fmt or 'all'}.parquet")


def _source_stamp(path: Path) -> bytes:
    st = path.stat()
    return json.dumps({"size": st.st_size, "mtime_ns": st.st_mtime_ns}).encode()


def write_latest_rows(path: Path, fmt: str | None = None) -> Path:
    """Save each player's latest row of `path` beside it, and return the new
    file. With no matching rows it saves an empty table, so the API does not
    read the source again to find that out."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = _latest_table(path, fmt)
    if table is None:
        schema = pq.read_schema(path)
        keep = [f for f in schema if not f.name.startswith("__index_level_")]
        table = pa.schema(keep).with_metadata(schema.metadata).empty_table()
    meta = dict(table.schema.metadata or {})
    meta[_LATEST_SOURCE_KEY] = _source_stamp(path)
    out = latest_rows_path(path, fmt)
    tmp = out.with_name(out.name + ".tmp")
    pq.write_table(table.replace_schema_metadata(meta), tmp)
    tmp.replace(out)
    return out


def _read_latest_rows(path: Path, fmt: str | None):
    """The saved latest rows for `path`, or None when there is no file, it is
    unreadable, or it was cut from a different version of `path`."""
    side = latest_rows_path(path, fmt)
    if not side.exists():
        return None
    try:
        import pyarrow.parquet as pq

        table = pq.read_table(side)
        meta = dict(table.schema.metadata or {})
        if meta.pop(_LATEST_SOURCE_KEY, None) != _source_stamp(path):
            log.warning("latest-rows file is stale; cutting the source down instead")
            return None
    except Exception as exc:  # corrupt file: the full source is still there
        log.warning("latest-rows file unreadable", extra={"error": type(exc).__name__})
        return None
    return table.replace_schema_metadata(meta)


def latest_ratings(fmt: str, gender: str) -> dict[str, dict]:
    """player_id -> latest ability-model rating row for (fmt, gender).

    Ratings come from ``ratings_{fmt}.parquet`` when present, otherwise the
    combined ``ratings.parquet`` filtered on its ``format`` column, so a
    T20 rating is never presented as an ODI or Test rating.
    """
    path = ratings_path(gender, fmt)

    def load(p: Path) -> dict[str, dict]:
        return _latest_by_player_file(p, fmt)

    return cached_file(
        ("latest_ratings", fmt, gender, str(path)), path, load, f"Player ratings ({fmt}/{gender})"
    )


def latest_snapshots(fmt: str, gender: str) -> dict[str, dict]:
    """player_id -> latest feature snapshot row. Only the reduced per-player
    dict is cached (not the 500k-row frame), and the frame is never loaded
    whole (see _latest_by_player_file), which keeps memory down."""
    return cached_file(
        ("latest_snapshots", fmt, gender),
        snapshots_path(fmt, gender),
        _latest_by_player_file,
        f"Player feature snapshots ({fmt}/{gender})",
    )


def player_meta() -> pd.DataFrame:
    return cached_file(
        ("player_meta",),
        player_meta_path(),
        lambda p: pd.read_csv(p, comment="#"),
        "Player reference data",
    )


def player_meta_by_id() -> dict[str, dict]:
    def build(_p: Path) -> dict[str, dict]:
        meta = player_meta()
        return {
            str(r["player_id"]): r
            for r in meta.drop_duplicates("player_id").to_dict(orient="records")
        }

    return cached_file(("player_meta_by_id",), player_meta_path(), build, "Player reference data")


def player_info(player_id: str, gender: str) -> dict:
    """A player's reference data, or {} when there is none.

    A few scorecard names stand for a man and for a woman ("SR Taylor"). The table's `gender`
    says whose row it is, and the other player goes by the scorecard name."""
    info = (optional(player_meta_by_id) or {}).get(player_id) or {}
    return {} if info.get("gender") in {"male", "female"} - {gender} else info


def lineups(fmt: str, gender: str) -> pd.DataFrame:
    return cached_file(
        ("lineups", fmt, gender),
        lineups_path(fmt, gender),
        pd.read_parquet,
        f"Line-up data ({fmt}/{gender})",
    )


def matches(fmt: str, gender: str) -> pd.DataFrame:
    def load(p: Path) -> pd.DataFrame:
        df = pd.read_parquet(p)
        df["date"] = pd.to_datetime(df["date"])
        return df

    return cached_file(
        ("matches", fmt, gender), matches_path(fmt, gender), load, f"Match data ({fmt}/{gender})"
    )


def venue_map() -> pd.DataFrame:
    path = venue_map_path()
    if _stamp(path) is None:
        return pd.DataFrame(columns=["venue_id", "canonical_name", "city", "country"])
    return cached_file(("venue_map",), path, pd.read_csv, "Venue reference data")


# ── ball model ───────────────────────────────────────────────────────────────

_ball_stamps: dict[tuple[str, str], tuple] = {}


def ball_model(fmt: str, gender: str):
    """The trained ball-outcome model bundle for (fmt, gender).

    Raises ArtifactUnavailableError when no model was trained for this
    combination or the file is unreadable. ``ml.simulate.cards`` caches the
    loaded model with an unbounded-lifetime lru_cache; this clears that
    cache when the model or its metadata changes on disk, so a retrained
    model is served without a restart.
    """
    from ml.simulate import cards  # local import: pulls in LightGBM

    model_p, meta_p = ball_model_path(fmt, gender), ball_meta_path(fmt, gender)
    stamp = (_stamp(model_p), _stamp(meta_p))
    if stamp[0] is None or stamp[1] is None:
        raise ArtifactMissingError(
            f"No trained match model for {fmt.upper()} {gender}. "
            f"Simulation is currently available for: {', '.join(trained_combinations()) or 'none'}."
        )
    with _lock:
        if _ball_stamps.get((fmt, gender)) != stamp:
            cards.load_ball_model.cache_clear()
            _ball_stamps[(fmt, gender)] = stamp
    try:
        bundle = cards.load_ball_model(fmt, gender)
    except Exception as exc:
        log.error("failed to load ball model", extra={"artifact": f"ball/{fmt}/{gender}"})
        raise ArtifactCorruptError(
            f"The {fmt.upper()} {gender} match model could not be loaded (the file is unreadable)."
        ) from exc
    if bundle is None:
        raise ArtifactMissingError(f"No trained match model for {fmt.upper()} {gender}.")
    return bundle


FORMATS = ("t20", "odi", "test")
GENDERS = ("male", "female")


def trained_combinations() -> list[str]:
    return [
        f"{f}/{g}"
        for f in FORMATS
        for g in GENDERS
        if _stamp(ball_model_path(f, g)) and _stamp(ball_meta_path(f, g))
    ]


def _file_version(path: Path) -> dict | None:
    stamp = _stamp(path)
    if stamp is None:
        return None

    def digest(p: Path) -> dict:
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return {
            "sha256_12": h.hexdigest()[:12],
            "updated_at": datetime.fromtimestamp(stamp[0] / 1e9, tz=UTC).isoformat(
                timespec="seconds"
            ),
        }

    try:
        return cached_file(("version", str(path)), path, digest, "artifact")
    except ArtifactUnavailableError:  # missing or unreadable: report as absent
        return None


def _model_state(fmt: str, gender: str) -> str:
    try:
        ball_model(fmt, gender)
    except ArtifactMissingError:
        return "missing"
    except ArtifactUnavailableError:
        return "unreadable"
    return "ok"


def _has_ratings(fmt: str, gender: str) -> bool:
    """True only if ratings exist *for this format* (the combined file may
    hold T20 rows only)."""
    try:
        return bool(latest_ratings(fmt, gender))
    except ArtifactUnavailableError:
        return False


def _outcome_model(fmt: str, gender: str) -> tuple[str, str | None]:
    """State and version of the calibrated match-outcome model (ml/models/match)."""
    from ml.models.match.predict import ModelUnavailableError, artifact_dir, load_bundle

    if not (artifact_dir(fmt, gender) / "metadata.json").exists():
        return "missing", None
    try:
        return "ok", str(load_bundle(fmt, gender)["meta"]["version"])
    except ModelUnavailableError:
        return "unreadable", None


def readiness() -> dict:
    """Artifact availability per (format, gender), without file paths.

    The match model is actually loaded (cached afterwards), so a corrupt
    file shows up here as "unreadable" rather than as a 503 on first use.
    """
    combos: dict[str, dict] = {}
    usable = []
    predictable = []
    for f in FORMATS:
        for g in GENDERS:
            state = _model_state(f, g)
            outcome_state, outcome_version = _outcome_model(f, g)
            entry = {
                # The per-ball simulator model (score distributions).
                "ball_model": state,
                "model_version": _file_version(ball_model_path(f, g)) if state == "ok" else None,
                # The calibrated match-outcome model (headline win probability).
                "outcome_model": outcome_state,
                "outcome_model_version": outcome_version,
                "ratings": _has_ratings(f, g),
                "snapshots": _stamp(snapshots_path(f, g)) is not None,
                "match_data": _stamp(matches_path(f, g)) is not None
                and _stamp(lineups_path(f, g)) is not None,
            }
            if state == "ok":
                usable.append(f"{f}/{g}")
            if outcome_state == "ok":
                predictable.append(f"{f}/{g}")
            if (
                state != "missing"
                or outcome_state != "missing"
                or any(entry[k] for k in ("ratings", "snapshots", "match_data"))
            ):
                combos[f"{f}/{g}"] = entry
    return {
        "player_reference": _stamp(player_meta_path()) is not None,
        "combinations": combos,
        "simulation_available_for": usable,
        "prediction_available_for": predictable,
    }
