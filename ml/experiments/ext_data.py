"""
Extended T20 data set: the project's interim tables plus competitions they lack.

Reads Cricsheet zips from D:/xi-fresh/leagues (untrusted: JSON only, size-capped,
written under fixed names) and writes D:/xi-fresh/ext/interim/t20/<gender>/ with the
same layout as data/interim. data/ is only read.

    python ml/experiments/ext_data.py
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pandas as pd

from ml.experiments.common import ROOT
from ml.ingest.match_info import extract_info
from ml.ingest.parse import parse_match

SRC = Path("D:/xi-fresh/leagues")
EXT = Path("D:/xi-fresh/ext")
LEAGUES = ("sma", "ctc", "it20s", "mct", "ipt", "npl", "msl", "etpl", "pro20",
           "cec", "wtb", "wsl", "frb", "blz", "wtc")  # fmt: skip


def unpack(code: str) -> list[Path]:
    out = EXT / "raw" / code
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    with zipfile.ZipFile(SRC / f"{code}.zip") as z:
        for i in z.infolist():
            if not re.fullmatch(r"(wi_)?\d+\.json", i.filename) or i.file_size > 5_000_000:
                continue
            p = out / i.filename
            if not p.exists():
                p.write_bytes(z.read(i))
            paths.append(p)
    return sorted(paths)


def _day_key(d: pd.DataFrame) -> list[str]:
    return [f"{x.date.date()}|{'|'.join(sorted((x.team1, x.team2)))}" for x in d.itertuples()]


# A regional club side that shares its name with a side already in the data.
RENAME = {("blz", "Barbados"): "Barbados (T20 Blaze)"}


def _renamed(rows: list[dict], code: str) -> list[dict]:
    keys = ("team", "team1", "team2", "toss_winner", "winner", "eliminator", "batting_team", "bowling_team")  # fmt: skip
    for r in rows:
        for k in keys:
            if r.get(k) is not None:
                r[k] = RENAME.get((code, r[k]), r[k])
    return rows


def build() -> None:
    new: dict = {g: {k: [] for k in ("matches", "innings", "balls", "lineups", "match_info", "playing_xi")}
                 for g in ("male", "female")}  # fmt: skip
    base = {g: pd.read_parquet(ROOT / f"data/interim/t20/{g}/match_info.parquet") for g in new}
    files = {g: set(b["cricsheet_file"]) for g, b in base.items()}
    dup_file = bad = 0
    for code in LEAGUES:
        for p in unpack(code):
            row, xi = extract_info(p)
            g = row.pop("gender")
            if p.name in files[g]:
                dup_file += 1
                continue
            files[g].add(p.name)
            try:
                r = parse_match(p)
            except ValueError as e:
                bad += 1
                print("skip", p.name, e)
                continue
            assert r is not None
            m = r["match"][0]
            m["format"] = "t20"
            m["is_international"] = row["team_type"] == "international"
            row["ext"] = m["ext"] = code
            for rows in ([row, m], xi, r["innings"], r["lineup"]):
                _renamed(rows, code)
            t = new[g]
            t["matches"].append(m)
            t["match_info"].append(row)
            t["playing_xi"].extend(xi)
            t["innings"].extend(r["innings"])
            t["balls"].extend(r["balls"])
            t["lineups"].extend(r["lineup"])
    print("already present (same Cricsheet file):", dup_file, "unparsed:", bad)
    for g, t in new.items():
        src = ROOT / f"data/interim/t20/{g}"
        old_i, new_i = base[g], pd.DataFrame(t["match_info"])
        ko, kn = pd.Series(_day_key(old_i)), pd.Series(_day_key(new_i))
        dup = new_i[kn.isin(set(ko)).to_numpy()]
        print(f"\n[{g}] new {len(new_i)}; same teams and date as an existing match: {len(dup)}")
        if len(dup):
            print(dup[["ext", "date", "team1", "team2", "cricsheet_file"]].to_string())
        names_old = pd.concat([old_i["team1"], old_i["team2"]])
        names_new = pd.concat([new_i["team1"], new_i["team2"]])
        both = sorted(set(names_old) & set(names_new))
        club_old = set(names_old[pd.concat([old_i["team_type"]] * 2).to_numpy() == "club"])
        club_new = set(names_new[pd.concat([new_i["team_type"]] * 2).to_numpy() == "club"])
        print("club names in both:", sorted(set(both) & (club_old | club_new)))
        seen: dict = {}
        for x in new_i.itertuples():
            for n in (x.team1, x.team2):
                if x.team_type == "club":
                    seen.setdefault(n, set()).add(x.ext)
        print("club names shared by new leagues:", {k: v for k, v in seen.items() if len(v) > 1})
        if len(dup):
            drop = set(dup["match_id"])
            for k in t:
                t[k] = [r for r in t[k] if r["match_id"] not in drop]
        out = EXT / "interim" / "t20" / g
        out.mkdir(parents=True, exist_ok=True)
        for k, rows in t.items():
            old = pd.read_parquet(src / f"{k}.parquet")
            add = pd.DataFrame(rows)
            if k in ("matches", "match_info"):
                old["ext"] = ""
            add = add.reindex(columns=old.columns)
            for c in old.columns:
                if add[c].isna().all():
                    add[c] = add[c].astype(old[c].dtype) if old[c].dtype != bool else False
            pd.concat([old, add], ignore_index=True).to_parquet(out / f"{k}.parquet", index=False)
        d = pd.DataFrame(t["matches"])
        d["pre"] = d["date"] < "2026-01-01"
        print(d.groupby("ext")["pre"].agg(["size", "sum"]).T.to_string())
        reg = pd.DataFrame(t["playing_xi"])
        known = set(pd.read_parquet(src / "playing_xi.parquet")["registry_id"].dropna())
        print("registry ids missing:", int(reg["registry_id"].isna().sum()),
              "| new-match player slots already known to the old data:",
              round(float(reg["registry_id"].isin(known).mean()), 3))  # fmt: skip


if __name__ == "__main__":
    build()
