"""Append-only, point-in-time odds store.

This is the leakage guard for the whole project: the backtester must never
see a price that did not exist yet at decision time. `read_as_of` is the
only read path, it always filters on `capture_time <= decision_time`, and
it re-checks its own output before returning (belt and suspenders — if this
invariant ever breaks, tests must fail loudly rather than silently leak
future data into a backtest).

Writes never overwrite: each batch lands in a new file named with a
timestamp + uuid, inside a directory partitioned by the UTC date of the
batch's capture time.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pandas as pd

from src.store.schema import OddsSnapshot
from src.store.store_cache import (
    FULL_REBUILD_EVERY,
    REWRITE_AFTER_NEW_FILES,
    CachedFrame,
    StoreCache,
    file_entries,
    frames_identical,
)

log = logging.getLogger(__name__)

_COLUMNS = [
    "capture_time",
    "event_id",
    "season",
    "week",
    "home_team",
    "away_team",
    "event_start_time",
    "book",
    "market",
    "side",
    "line",
    "player_name",
    "prop_stat",
    "price_american",
    "price_decimal",
    "implied_prob_raw",
]


def _to_dataframe(snapshots: Sequence[OddsSnapshot]) -> pd.DataFrame:
    rows = [
        {
            "capture_time": s.capture_time,
            "event_id": s.event_id,
            "season": s.season,
            "week": s.week,
            "home_team": s.home_team,
            "away_team": s.away_team,
            "event_start_time": s.event_start_time,
            "book": s.book,
            "market": s.market.value,
            "side": s.side.value,
            "line": s.line,
            "player_name": s.player_name,
            "prop_stat": s.prop_stat,
            "price_american": s.price_american,
            "price_decimal": s.price_decimal,
            "implied_prob_raw": s.implied_prob_raw,
        }
        for s in snapshots
    ]
    df = pd.DataFrame(rows, columns=_COLUMNS)
    df["capture_time"] = pd.to_datetime(df["capture_time"], utc=True)
    df["event_start_time"] = pd.to_datetime(df["event_start_time"], utc=True)
    return df


class LeakageError(RuntimeError):
    """Raised if a query would return (or returned) data from after decision_time."""


# One price observation is identified by WHEN it was seen plus WHICH contract it
# is. `prop_stat` is load-bearing and easy to omit: a single player can carry
# `passing_tds` and `rushing_yards` at the same `line` value (2.5) from the same
# book at the same instant -- leaving it out makes two unrelated contracts look
# like one contract with two prices. (That mistake produced a false "2,752
# conflicting prices" reading on 2026-08-23; the real count is 1.)
CONTRACT_KEY = [
    "capture_time", "event_id", "book", "market", "side",
    "player_name", "prop_stat", "line",
]


def extend_deduped(deduped: pd.DataFrame, new_raw: pd.DataFrame) -> pd.DataFrame:
    """`deduped` (the deduped frame of some file prefix) extended by the raw
    rows of the files after it -- identical, rows, order and index labels, to
    deduping the concatenation of all of those files from scratch.

    `new_raw` must be indexed by raw position, continuing where the prefix's
    raw rows ended, which is the label a from-scratch `drop_duplicates` would
    keep for each row.

    **Why it is exact:** a duplicate shares every CONTRACT_KEY column,
    `capture_time` included, so an old row can only be superseded by a new row
    with the same `capture_time`. Only those old rows are re-deduped against the
    new ones (keep="last", old before new = file order). Superseded rows are
    removed in place and survivors appended in order, which is exactly the
    position a from-scratch dedupe leaves them in.
    """
    if new_raw.empty:
        return deduped
    if deduped.empty:
        return new_raw.drop_duplicates(subset=CONTRACT_KEY, keep="last")
    overlap = deduped["capture_time"].isin(new_raw["capture_time"].unique())
    candidates = pd.concat([deduped[overlap], new_raw])
    superseded = candidates.index[candidates.duplicated(subset=CONTRACT_KEY, keep="last").to_numpy()]
    if len(superseded):
        deduped = deduped[~deduped.index.isin(superseded)]
        new_raw = new_raw[~new_raw.index.isin(superseded)]
    return pd.concat([deduped, new_raw])


class PointInTimeStore:
    def __init__(self, root: Path | str = Path("data/snapshots"), cache_dir: Path | str | None = None):
        """`cache_dir` opts into keeping the deduped frame on disk between
        processes (`src/store/store_cache.py`). Off by default: only the
        every-5-minutes monitor needs it, and tests building throwaway stores
        must never write a cache anywhere."""
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        # The deduped full store, keyed by the exact file listing it was read
        # from -- see `_deduped_all` for why this is safe.
        self._cache_files: tuple[Path, ...] | None = None
        self._cache_frame: pd.DataFrame | None = None
        self._cache_raw_rows = 0
        self._disk_cache = StoreCache(cache_dir, self.root) if cache_dir is not None else None

    def write(self, snapshots: Sequence[OddsSnapshot]) -> Path:
        """Append one immutable batch. Never overwrites an existing file."""
        if not snapshots:
            raise ValueError("no snapshots to write")

        df = _to_dataframe(snapshots)
        capture_date = df["capture_time"].iloc[0].date()
        partition_dir = self.root / f"capture_date={capture_date.isoformat()}"
        partition_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%f')}_{uuid4().hex[:8]}.parquet"
        path = partition_dir / filename
        if path.exists():
            raise FileExistsError(f"refusing to overwrite existing snapshot file {path}")

        df.to_parquet(path, index=False)
        return path

    def read_as_of(
        self, decision_time: datetime, event_id: str | None = None, dedupe: bool = True
    ) -> pd.DataFrame:
        """The only read path. Returns rows visible at `decision_time`, and nothing later.

        **`dedupe` collapses repeat observations of the same contract at the same
        instant, so reads are deterministic.** The store is append-only by design
        and a re-run of a historical pull can legitimately re-record rows it
        already holds; measured on the real store, 6,300 such groups are
        byte-identical (pure re-writes) and exactly **one** carries two different
        prices (Khalil Herbert receptions 1.5, betonlineag, 2023-09-24: -119 and
        -125). Selectors like `engine.latest_fair_prob` pick via `idxmax` on
        `capture_time`, which is *ambiguous* across tied rows -- so without this
        the chosen price could differ between runs.

        The tie-break is last-in-sorted-file-order: stable across runs, and
        deliberately **neutral**. Picking the better price would flatter every EV
        and CLV number computed downstream, which is the one direction a betting
        system must never round toward.

        Nothing is mutated -- the store still holds every row. Pass
        `dedupe=False` to audit the raw record.
        """
        if decision_time.tzinfo is None:
            raise ValueError("decision_time must be tz-aware (use UTC)")

        if dedupe:
            df = self._deduped_all()
            if df.empty:
                return df.copy()  # never hand out the cached object itself
            result = self._filter(df, decision_time, event_id)
        else:
            df = self._read_all()
            if df.empty:
                return df
            result = self._filter(df, decision_time, event_id)

        if not result.empty and result["capture_time"].max() > decision_time:
            raise LeakageError(
                f"read_as_of({decision_time}) returned a row captured at "
                f"{result['capture_time'].max()} — this must never happen"
            )
        return result

    @staticmethod
    def _filter(df: pd.DataFrame, decision_time: datetime, event_id: str | None) -> pd.DataFrame:
        mask = df["capture_time"] <= decision_time
        if event_id is not None:
            mask &= df["event_id"] == event_id
        return df.loc[mask].reset_index(drop=True)

    def _files(self) -> list[Path]:
        return sorted(self.root.glob("**/*.parquet"))

    def _deduped_all(self) -> pd.DataFrame:
        """The whole store, deduped, read from disk only when the file listing
        has changed since the last call on this instance.

        **Why (2026-10-13):** every scanner in a monitor tick calls `read_as_of`,
        and each call re-read all ~7,400 files (10s interactively, ~80s under
        launchd's background priority) and re-deduped 7.2M rows. The tick had
        grown to a ~17-min median against a 5-min schedule, and survival of
        `prop_arb` alerts depends directly on that latency.

        **Why the result is identical to an uncached read:** files are
        immutable and only ever added (`write` refuses to overwrite), so an
        unchanged listing means unchanged contents, and a capture landing
        mid-tick changes the listing and forces a re-read. Deduping before
        filtering instead of after gives the same rows: duplicates share every
        CONTRACT_KEY column, `capture_time` and `event_id` included, so a
        time/event filter always keeps or drops a duplicate group whole, and
        both operations preserve file order for the `keep="last"` tie-break.
        Callers never receive the cached frame itself -- `_filter` returns a copy.

        **Incremental since 2026-11-15:** a listing that only GREW (the old one
        is a prefix of the new one) is extended with just the new files via
        `extend_deduped` instead of re-reading everything -- previously a capture
        landing mid-tick cost a full re-read. Anything other than pure growth
        (a file removed, or one sorting before existing files, e.g. a backfill
        into an old partition) falls back to a from-scratch read.
        """
        files = tuple(self._files())
        cached = self._cache_files
        if self._cache_frame is not None and cached is not None:
            if files == cached:
                return self._cache_frame
            if files[: len(cached)] == cached:
                self._extend(files[len(cached):])
                self._cache_files = files
                return self._cache_frame

        if self._disk_cache is not None:
            self._load_via_disk_cache(files)
        else:
            self._cache_frame, self._cache_raw_rows = self._build(files)
            self._cache_files = files
        return self._cache_frame

    def _build(self, files: Sequence[Path]) -> tuple[pd.DataFrame, int]:
        """From scratch: (deduped frame, raw row count)."""
        df = self._read_files(list(files))
        deduped = df.drop_duplicates(subset=CONTRACT_KEY, keep="last") if not df.empty else df
        return deduped, len(df)

    def _extend(self, new_files: Sequence[Path]) -> int:
        """Fold `new_files` into the in-memory frame. Returns raw rows added."""
        new_raw = self._read_files(list(new_files))
        new_raw.index = pd.RangeIndex(self._cache_raw_rows, self._cache_raw_rows + len(new_raw))
        self._cache_frame = extend_deduped(self._cache_frame, new_raw)
        self._cache_raw_rows += len(new_raw)
        return len(new_raw)

    def _load_via_disk_cache(self, files: tuple[Path, ...]) -> None:
        """Populate the in-memory cache from disk + whatever files are newer,
        maintaining the disk cache as a side effect. Policy, in order:

        1. No usable cache, or the store changed in any way other than files
           being appended (a file edited/removed/inserted mid-listing) ->
           rebuild from the raw files and save.
        2. Otherwise extend the cached frame with the newer files; re-save once
           `REWRITE_AFTER_NEW_FILES` have accumulated.
        3. Once `FULL_REBUILD_EVERY`, rebuild from scratch anyway and COMPARE it
           with the incremental frame, logging an ERROR on any difference -- the
           "files are immutable and only appended" premise gets re-checked
           against reality daily rather than trusted forever.
        """
        disk = self._disk_cache
        assert disk is not None
        start = time.monotonic()
        disk.clean()
        entries = file_entries(self.root, files)
        loaded = disk.load()
        now = datetime.now(UTC)

        incremental: pd.DataFrame | None = None
        if loaded is None:
            reason = "no usable cache"
        elif entries[: len(loaded.entries)] != loaded.entries:
            reason = "store changed other than by appending files"
        else:
            self._cache_frame, self._cache_raw_rows = loaded.frame, loaded.raw_rows
            n_new = len(files) - len(loaded.entries)
            self._extend(files[len(loaded.entries):])
            self._cache_files = files
            if now - loaded.full_rebuild_at < FULL_REBUILD_EVERY:
                if n_new >= REWRITE_AFTER_NEW_FILES:
                    disk.save(CachedFrame(self._cache_frame, entries, self._cache_raw_rows, loaded.full_rebuild_at))
                log.info("store cache: %d cached + %d new file(s) in %.1fs",
                         len(loaded.entries), n_new, time.monotonic() - start)
                return
            reason = "scheduled full rebuild"
            incremental = self._cache_frame

        frame, raw_rows = self._build(files)
        if incremental is not None and not frames_identical(incremental, frame):
            log.error("store cache: incremental frame DIFFERED from a full rebuild -- "
                      "using the rebuild; the append-only assumption was violated somewhere")
        self._cache_frame, self._cache_raw_rows, self._cache_files = frame, raw_rows, files
        if not frame.empty:
            disk.save(CachedFrame(frame, entries, raw_rows, full_rebuild_at=now))
        log.info("store cache: rebuilt from %d file(s) (%s) in %.1fs", len(files), reason, time.monotonic() - start)

    def _read_all(self) -> pd.DataFrame:
        return self._read_files(self._files())

    @staticmethod
    def _read_files(files: list[Path]) -> pd.DataFrame:
        if not files:
            return pd.DataFrame(columns=_COLUMNS)
        frames = [pd.read_parquet(f) for f in files]
        # reindex to the current _COLUMNS, not just the union of whatever
        # columns happen to already be on disk -- a schema addition (e.g.
        # player_name/prop_stat) must be visible even before any file using
        # it has actually been written, or downstream code indexing that
        # column breaks until the first new-shaped snapshot lands.
        return pd.concat(frames, ignore_index=True).reindex(columns=_COLUMNS)


def kickoffs_from_store(store: PointInTimeStore, as_of: datetime | None = None) -> dict[str, datetime]:
    """event_id -> kickoff, from the store's own `event_start_time`.

    Lives here rather than in a consumer because it has no caller-specific
    logic -- it reads a column this module owns. It previously sat in
    `store/bet_log.py`, which forced the live alerting service to import the
    backtest engine and settlement machinery just to learn when games start.

    Preferred over joining a schedule file: the store already records the exact
    kickoff each quote was priced against, so this needs no column-name guessing
    and stays correct for any event the collector actually saw.
    """
    df = store.read_as_of(as_of or datetime.now(UTC))
    if df.empty:
        return {}
    return latest_kickoffs(df).to_dict()


def latest_kickoffs(df: pd.DataFrame) -> pd.Series:
    """event_id -> `event_start_time` as reported by that event's MOST RECENT capture.

    Neither the max nor the first row: a flexed game carries several kickoffs in
    the store, and only the newest one is true. Measured 2026-12-14: 2026_14_KC_CIN
    has rows saying 21:25 UTC (captured Aug-Sep, before the flex), 18:00 (Dec 3 ->
    kickoff) and 18:02:49 (in-game captures; the Odds API rewrites commence_time
    to the actual start). `max()` and the first row both said 21:25, so every
    consumer treated the game as upcoming for 3h25m after it started -- the live
    steam/middle scans alerted on in-game prices for 4 moved-earlier games. Same
    rule as `bet_log._kickoff_for`, which already had it right for CLV closes.

    Falls back to positional last row when there is no `capture_time` column.
    """
    if df.empty:
        return pd.Series(dtype="datetime64[ns, UTC]", name="event_start_time")
    ordered = df.sort_values("capture_time", kind="stable") if "capture_time" in df.columns else df
    return ordered.drop_duplicates("event_id", keep="last").set_index("event_id")["event_start_time"]


def drop_started_events(df: pd.DataFrame, as_of: datetime) -> pd.DataFrame:
    """Every row of each event whose latest-capture kickoff is after `as_of`.

    Narrows to candidate events with a cheap per-row compare first: an event
    with no row whose kickoff is after `as_of` cannot have a latest one that is.
    The monitor calls this on the full store every tick, so sorting all ~17M
    rows to find ~15 upcoming events would cost seconds per scan.
    """
    if df.empty:
        return df
    candidates = df.loc[df["event_start_time"] > as_of, "event_id"].unique()
    sub = df[df["event_id"].isin(candidates)]
    kickoff = latest_kickoffs(sub)
    return sub[sub["event_id"].isin(kickoff.index[kickoff > as_of])]
