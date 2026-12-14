"""Headless smoke test: every notebook in notebooks/ must execute top to bottom.

**Why:** notebooks had no test, so two broke silently in October when signatures
changed under them. This runs each one end to end against the real local data.

Opt-in (`-m notebooks`, or `make test-notebooks`): one run takes minutes and
needs the cached data, so the default `pytest` run deselects it (pyproject addopts).

Safety, all enforced here rather than trusted:
- Executes a temp COPY; outputs are never written back into notebooks/*.ipynb.
- The temp copy sits one level below this repo's root, because every notebook
  sets `ROOT = Path("..").resolve()` -- so ROOT is this checkout, not another one.
- PYTHONPATH is this checkout, and a guard cell proves `src.__file__` resolves
  inside it before anything else runs. The nfl-clv kernel's python belongs to the
  main repo's venv, whose editable install would otherwise import MAIN's `src`.
- The guard cell also replaces `src.notify.sms.send_message` with a function that
  raises, and drops any Odds API key from the environment.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
NOTEBOOKS = sorted((REPO / "notebooks").glob("*.ipynb"))
KERNEL = os.environ.get("NB_KERNEL", "nfl-clv")
CELL_TIMEOUT = int(os.environ.get("NB_CELL_TIMEOUT", "900"))

GUARD_CELL = f'''
import os, pathlib, src
_root = pathlib.Path({str(REPO)!r}).resolve()
_src = pathlib.Path(src.__file__).resolve()
print("src.__file__ =", _src)
assert _src.is_relative_to(_root), f"src imported from {{_src}}, not this checkout {{_root}}"
for _k in [k for k in os.environ if k.startswith("ODDS_API")]:
    del os.environ[_k]
import src.notify.sms as _sms
def _blocked(*a, **k):
    raise RuntimeError("SMS is blocked in the notebook smoke test")
_sms.send_message = _blocked
'''


@pytest.mark.notebooks
@pytest.mark.parametrize("path", NOTEBOOKS, ids=[p.stem for p in NOTEBOOKS])
def test_notebook_executes(path: Path, monkeypatch) -> None:
    nbformat = pytest.importorskip("nbformat")
    nbclient = pytest.importorskip("nbclient")

    monkeypatch.setenv("PYTHONPATH", str(REPO))
    monkeypatch.setenv("MPLBACKEND", "Agg")
    for key in [k for k in os.environ if k.startswith("ODDS_API") or k == "ALERT_PHONE_NUMBER"]:
        monkeypatch.delenv(key)

    workdir = Path(tempfile.mkdtemp(prefix=".nbsmoke-", dir=REPO))
    try:
        copy = workdir / path.name
        shutil.copyfile(path, copy)
        nb = nbformat.read(copy, as_version=4)
        nb.cells.insert(0, nbformat.v4.new_code_cell(GUARD_CELL))
        client = nbclient.NotebookClient(
            nb, kernel_name=KERNEL, timeout=CELL_TIMEOUT,
            resources={"metadata": {"path": str(workdir)}},
        )
        try:
            client.execute()
        except nbclient.exceptions.CellExecutionError as exc:
            first = str(exc).strip().splitlines()
            pytest.fail(f"{path.name}: first error: {first[-1] if first else exc}", pytrace=False)
        assert str(REPO) in "".join(o.get("text", "") for o in nb.cells[0].outputs)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
