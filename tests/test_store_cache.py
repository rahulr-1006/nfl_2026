"""On-disk store cache (`src/store/store_cache.py`) + incremental dedupe.

The one property everything here pins: a store read through the cache --
loaded from disk, extended with new files, rebuilt, or self-healed -- is
IDENTICAL to an uncached from-scratch read of the same files. Identical means
rows, order, index labels, dtypes, and None-vs-NaN in object columns.
"""

import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

import src.store.pit_store as pit_store
from src.store.pit_store import PointInTimeStore
from src.store.schema import Market, OddsSnapshot, Side
from src.store.store_cache import StoreCache, frames_identical

BASE = datetime(2026, 9, 4, 0, 0, tzinfo=UTC)
KICKOFF = datetime(2026, 9, 7, 17, 0, tzinfo=UTC)


def _snap(hours: float, price: int = -110, book: str = "pinnacle", player: str | None = None) -> OddsSnapshot:
    return OddsSnapshot.from_american(
        capture_time=BASE + timedelta(hours=hours),
        event_id="2026_01_KC_LAC",
        season=2026,
        week=1,
        home_team="LAC",
        away_team="KC",
        event_start_time=KICKOFF,
        book=book,
        market=Market.PLAYER_PROP if player else Market.SPREAD,
        side=Side.OVER if player else Side.HOME,
        price_american=price,
        line=-2.5 if not player else 55.5,
        player_name=player,
        prop_stat="passing_yards" if player else None,
    )


def _write_old_schema_file(root, hours: float) -> None:
    """A file from before `player_name`/`prop_stat` existed -- the source of the
    NaN (not None) missing values in the real store."""
    df = pd.DataFrame(
        {
            "capture_time": [pd.Timestamp(BASE + timedelta(hours=hours))],
            "event_id": ["2026_01_KC_LAC"], "season": [2026], "week": [1],
            "home_team": ["LAC"], "away_team": ["KC"],
            "event_start_time": [pd.Timestamp(KICKOFF)],
            "book": ["draftkings"], "market": ["moneyline"], "side": ["home"],
            "line": [np.nan], "price_american": [120], "price_decimal": [2.2], "implied_prob_raw": [1 / 2.2],
        }
    )
    part = root / f"capture_date={(BASE + timedelta(hours=hours)).date().isoformat()}"
    part.mkdir(parents=True, exist_ok=True)
    # Name sorts before the store's own timestamped files in the same partition.
    df.to_parquet(part / "00000000T000000000000_oldschem.parquet", index=False)


def _uncached(root) -> pd.DataFrame:
    return PointInTimeStore(root=root)._deduped_all()


def _cached(root, cache_dir) -> pd.DataFrame:
    return PointInTimeStore(root=root, cache_dir=cache_dir)._deduped_all()


@pytest.fixture
def seeded(tmp_path):
    root, cache = tmp_path / "snapshots", tmp_path / "cache"
    store = PointInTimeStore(root=root)
    _write_old_schema_file(root, 0)
    store.write([_snap(0), _snap(0, book="draftkings", price=-115)])
    store.write([_snap(1, player="Patrick Mahomes"), _snap(1)])
    # A re-recorded contract with a DIFFERENT price at the same instant: the
    # keep-last tie-break must pick this one, in the cache path as well.
    store.write([_snap(1, price=-125)])
    return store, root, cache


def test_first_read_builds_and_saves_an_identical_frame(seeded):
    _, root, cache = seeded
    assert frames_identical(_cached(root, cache), _uncached(root))
    assert StoreCache(cache, root).status()["cached"]


def test_loaded_cache_is_identical_including_none_vs_nan(seeded):
    _, root, cache = seeded
    _cached(root, cache)
    loaded = _cached(root, cache)  # fresh instance -> comes from disk
    expected = _uncached(root)
    assert frames_identical(loaded, expected)
    # The precondition that makes this test meaningful: both kinds of missing.
    kinds = {type(v).__name__ for v in expected["player_name"] if not isinstance(v, str)}
    assert kinds == {"NoneType", "float"}


def test_frames_identical_catches_none_vs_nan():
    a = pd.DataFrame({"x": pd.Series([None, "a"], dtype=object)})
    b = pd.DataFrame({"x": pd.Series([np.nan, "a"], dtype=object)})
    assert not frames_identical(a, b)


def test_new_files_extend_the_cache_without_a_rebuild(seeded, caplog):
    store, root, cache = seeded
    _cached(root, cache)
    store.write([_snap(1, price=-130)])  # supersedes an already-cached row
    store.write([_snap(2), _snap(2, player="Travis Kelce")])
    with caplog.at_level(logging.INFO, logger="src.store.pit_store"):
        got = _cached(root, cache)
    assert "rebuilt" not in caplog.text and "+ 2 new file(s)" in caplog.text
    assert frames_identical(got, _uncached(root))
    assert (got["price_american"] == -130).sum() == 1 and (got["price_american"] == -125).sum() == 0


def test_in_memory_listing_growth_extends_instead_of_rereading(seeded, monkeypatch):
    store, root, _ = seeded
    reader = PointInTimeStore(root=root)
    reader._deduped_all()
    store.write([_snap(1, price=-140), _snap(3)])

    read_sizes = []
    original = PointInTimeStore._read_files
    monkeypatch.setattr(PointInTimeStore, "_read_files",
                        staticmethod(lambda files: read_sizes.append(len(files)) or original(files)))
    got = reader._deduped_all()
    assert read_sizes == [1]  # only the new file, not the whole store
    monkeypatch.undo()
    assert frames_identical(got, _uncached(root))


def test_file_inserted_mid_listing_forces_a_rebuild(seeded, caplog):
    store, root, cache = seeded
    _cached(root, cache)
    # Captured a day EARLIER -> earlier partition -> sorts before cached files.
    store.write([_snap(-24, price=-101)])
    with caplog.at_level(logging.INFO, logger="src.store.pit_store"):
        got = _cached(root, cache)
    assert "other than by appending" in caplog.text
    assert frames_identical(got, _uncached(root))


def test_rewritten_file_forces_a_rebuild(seeded, caplog):
    store, root, cache = seeded
    _cached(root, cache)
    victim = sorted(root.glob("**/*.parquet"))[-1]
    df = pd.read_parquet(victim)
    df["price_american"] = 999
    df.to_parquet(victim, index=False)
    os.utime(victim, ns=(time.time_ns(), time.time_ns() + 10**9))  # mtime surely differs
    with caplog.at_level(logging.INFO, logger="src.store.pit_store"):
        got = _cached(root, cache)
    assert "other than by appending" in caplog.text
    assert frames_identical(got, _uncached(root))
    assert (got["price_american"] == 999).any()


@pytest.mark.parametrize("damage", ["manifest", "base"])
def test_corrupt_cache_self_heals(seeded, damage):
    _, root, cache = seeded
    _cached(root, cache)
    manifest = json.loads((cache / "manifest.json").read_text())
    target = cache / ("manifest.json" if damage == "manifest" else manifest["base"])
    target.write_bytes(b"not a valid file")
    assert frames_identical(_cached(root, cache), _uncached(root))
    # ...and the rebuilt cache is usable again.
    assert frames_identical(_cached(root, cache), _uncached(root))


def test_version_mismatch_rebuilds(seeded, caplog):
    _, root, cache = seeded
    _cached(root, cache)
    manifest = json.loads((cache / "manifest.json").read_text())
    manifest["pandas"] = "0.0.0"
    (cache / "manifest.json").write_text(json.dumps(manifest))
    with caplog.at_level(logging.INFO):
        got = _cached(root, cache)
    assert "rebuilt" in caplog.text
    assert frames_identical(got, _uncached(root))


def test_scheduled_full_rebuild_detects_a_poisoned_cache(seeded, monkeypatch, caplog):
    """The daily self-check: if the cache somehow disagrees with the raw files
    without any of the cheap checks noticing, the full rebuild must both log it
    and serve the correct frame."""
    _, root, cache = seeded
    _cached(root, cache)
    # Poison the base in a way size/mtime checks cannot see (the raw files are
    # untouched), via a legitimate save of a wrong frame.
    sc = StoreCache(cache, root)
    loaded = sc.load()
    wrong = loaded.frame.copy()
    wrong["price_american"] = 1
    sc.save(type(loaded)(wrong, loaded.entries, loaded.raw_rows,
                         full_rebuild_at=datetime.now(UTC) - timedelta(days=2)))

    with caplog.at_level(logging.INFO):
        got = _cached(root, cache)
    assert "DIFFERED" in caplog.text
    assert frames_identical(got, _uncached(root))
    assert datetime.fromisoformat(sc.status()["full_rebuild_at"]) > datetime.now(UTC) - timedelta(minutes=1)


def test_cache_is_rewritten_after_enough_new_files(seeded, monkeypatch):
    store, root, cache = seeded
    monkeypatch.setattr(pit_store, "REWRITE_AFTER_NEW_FILES", 2)
    _cached(root, cache)
    covered = StoreCache(cache, root).status()["files_covered"]
    store.write([_snap(5)])
    _cached(root, cache)
    assert StoreCache(cache, root).status()["files_covered"] == covered  # 1 new: not yet
    store.write([_snap(6)])
    _cached(root, cache)
    assert StoreCache(cache, root).status()["files_covered"] == covered + 2


def test_rewrite_removes_the_replaced_base(seeded, monkeypatch):
    store, root, cache = seeded
    monkeypatch.setattr(pit_store, "REWRITE_AFTER_NEW_FILES", 1)
    _cached(root, cache)
    store.write([_snap(5)])
    _cached(root, cache)
    assert len(list(cache.glob("base-*.parquet"))) == 1


def test_clean_removes_only_old_leftovers(seeded):
    _, root, cache = seeded
    _cached(root, cache)
    old_tmp, fresh_tmp, orphan = cache / "x.parquet.tmp", cache / "y.parquet.tmp", cache / "base-dead.parquet"
    for p in (old_tmp, fresh_tmp, orphan):
        p.write_bytes(b"")
    long_ago = time.time() - 3600
    os.utime(old_tmp, (long_ago, long_ago))
    os.utime(orphan, (long_ago, long_ago))

    removed = StoreCache(cache, root).clean()
    assert set(removed) == {old_tmp, orphan}
    assert fresh_tmp.exists()  # may be another process's in-progress save
    assert frames_identical(_cached(root, cache), _uncached(root))  # live base untouched


def test_clear_then_read_rebuilds(seeded):
    _, root, cache = seeded
    _cached(root, cache)
    assert StoreCache(cache, root).clear() >= 2
    assert not StoreCache(cache, root).status()["cached"]
    assert frames_identical(_cached(root, cache), _uncached(root))


def test_read_as_of_through_cache_matches_uncached(seeded):
    store, root, cache = seeded
    _cached(root, cache)
    store.write([_snap(1, price=-130), _snap(4)])
    for hours in (0, 1, 2, 10):
        t = BASE + timedelta(hours=hours)
        a = PointInTimeStore(root=root, cache_dir=cache).read_as_of(t)
        b = PointInTimeStore(root=root).read_as_of(t)
        assert frames_identical(a, b)


def test_default_store_never_writes_a_cache(tmp_path):
    store = PointInTimeStore(root=tmp_path / "s")
    store.write([_snap(0)])
    store.read_as_of(BASE + timedelta(days=1))
    assert {p.name for p in tmp_path.iterdir()} == {"s"}
