"""The API must start and serve without scikit-learn.

The API images do not install it (backend/requirements.txt): when it is
installed, lightgbm imports it, which cost about 60 MB on a 512 MB host. This
runs the app in a fresh interpreter where importing scikit-learn fails.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import sys
class _NoSklearn:
    def find_spec(self, name, path=None, target=None):
        if name == "sklearn" or name.startswith("sklearn."):
            raise ImportError("scikit-learn is not installed in the API image")
sys.meta_path.insert(0, _NoSklearn())

from starlette.testclient import TestClient
from backend.app.space import app
import ml.models.ball.train  # the API reads its feature lists
import ml.simulate.cards

client = TestClient(app)
assert client.get("/api/health").status_code == 200
assert "sklearn" not in sys.modules
print("ok")
"""


def test_the_api_imports_and_serves_without_scikit_learn():
    done = subprocess.run(
        [sys.executable, "-c", _SCRIPT],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    assert done.stdout.strip().endswith("ok")


def test_the_api_requirements_leave_out_scikit_learn():
    reqs = (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    lines = [ln.split("#")[0].strip().lower() for ln in reqs.splitlines()]
    assert not any(ln.startswith(("scikit-learn", "sklearn")) for ln in lines)
