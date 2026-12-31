"""One look at folds 2020-2022 for the best club candidate of the v3 search
(v2 features + pace/spin match-up + knockout slopes, strong shrinkage).
Refuses to run twice."""

from __future__ import annotations

import json

from ml.experiments.common import EXP_DIR
from ml.experiments.match_v2 import CONF, VAL, fold_preds, paired, per_fold
from ml.experiments.match_v3_club_search import V2, Search, club_frame, club_spec

EXTRA = ["matchup", "spinshare", "rv_ko", "mg_ko"]


def main():
    out = EXP_DIR / "results" / "match_v3_club.json"
    if out.exists():
        raise SystemExit(f"refusing: {out} exists; the confirmation folds were already used")
    F = club_frame()
    res: dict = {}
    for label, years in (("validation_2023_2025", VAL), ("confirmation_2020_2022", CONF)):
        S = Search(F, years)
        for moment in ("pre_toss", "post_toss"):
            old = V2[moment]["club"]
            a = fold_preds(old, F, years)
            new = club_spec([*old["features"], *EXTRA], 0.001)
            b = S.add(f"final/{moment}/{label}", new, base=a)
            res.setdefault(moment, {})[label] = {
                "v2": per_fold(a),
                "v3_candidate": per_fold(b),
                "paired": paired(a, b),
            }
    out.write_text(json.dumps(res, indent=2))
    print(json.dumps(res))


if __name__ == "__main__":
    main()
