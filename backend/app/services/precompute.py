"""Write the latest-rows files the API reads on a cold start.

    python -m backend.app.services.precompute

Run once when an image is built, after the data is in place. For every
ratings and feature-snapshot file present, it saves each player's latest row
beside the source (see ``artifacts.write_latest_rows``). The API then reads
those small files instead of cutting the 551k-row histories down itself,
which needed about 145 MB per file on a 512 MB host. Without the files, or
after a source file changes, the API still works: it cuts the source down as
before.
"""

from __future__ import annotations

import sys

from backend.app.services import artifacts

FORMATS = ("t20", "odi", "test")
GENDERS = ("male", "female")


def main() -> int:
    written = 0
    for gender in GENDERS:
        for fmt in FORMATS:
            # The same (path, fmt) pairs latest_ratings and latest_snapshots read.
            for path, row_fmt in (
                (artifacts.ratings_path(gender, fmt), fmt),
                (artifacts.snapshots_path(fmt, gender), None),
            ):
                if not path.exists():
                    continue
                out = artifacts.write_latest_rows(path, row_fmt)
                artifacts._release_arrow_memory()
                written += 1
                print(f"{gender}/{fmt}: {out.relative_to(artifacts.ROOT)}")
    print(f"{written} latest-rows files written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
