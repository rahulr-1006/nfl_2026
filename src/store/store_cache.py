"""On-disk persistence for `PointInTimeStore`'s deduped full frame.

**Why this exists (2026-11-15):** the monitor runs as a fresh process every 5
minutes, so the store's per-instance cache never survived between ticks. Every
tick re-read all ~13.5K snapshot files (~17s interactively, ~3 min under
launchd's Background priority) to rebuild the same 13M-row frame it built five
minutes earlier. This module keeps that frame on disk between ticks so a tick
reads one ~100 MB parquet plus only the files added since.

This module only *stores* frames; the policy (when to extend, when to rebuild,
how to dedupe) lives in `PointInTimeStore._deduped_all`, so the leakage guard
stays readable in one place. Everything here fails *safe*: any load problem
returns `None` and the caller rebuilds from the raw files, which are always the
source of truth -- a cache can cost time, never correctness.

**Exact round-trip, not "close enough".** Two things parquet would silently
change are restored by hand:
  - object columns (`player_name`, `prop_stat`) come back as a string dtype;
  - their missing values are a MIX of `None` (live mainline rows) and `NaN`
    (rows from files written before the column existed). Parquet stores both
    as null. The difference is load-bearing -- `shadow_log.py` branches on
    `player_name is not None` -- so each object column gets a `_nan__<col>`
    flag column recording which nulls were NaN.

Layout (`cache_dir/`):
  - `manifest.json` -- which raw files (path, size, mtime_ns), in store order,
    the base frame covers, plus versions and timestamps.
  - `base-<uuid>.parquet` -- the frame. The manifest names its base file, and is
    replaced atomically AFTER the base is fully written, so a crash mid-save can
    never pair a manifest with the wrong frame.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

log = logging.getLogger(__name__)

DEFAULT_CACHE_DIR = Path("data/cache/pit_store")

# Bump when the on-disk layout or the dedupe semantics change; an old cache is
# then simply rebuilt.
CACHE_FORMAT_VERSION = 1

# Rewrite the base once this many raw files have landed since it was saved.
# Between rewrites each tick reads the newer files directly (~0.1s for 100
# small files); rewriting every tick would push ~100 MB to the SSD every 5
# minutes (~28 GB/day) to save that 0.1s.
REWRITE_AFTER_NEW_FILES = 100

# Scheduled from-scratch rebuild, compared against the incremental frame. The
# append-only reasoning that makes incremental extension exact is checked
# here against reality once a day instead of being trusted forever.
FULL_REBUILD_EVERY = timedelta(hours=24)

# Leftovers younger than this are left alone: they may belong to a save that
# another process is in the middle of.
STALE_LEFTOVER_AGE = timedelta(minutes=30)

_MANIFEST = "manifest.json"
_NAN_PREFIX = "_nan__"


@dataclass(frozen=True)
class FileEntry:
    """Identity of one raw snapshot file. Size and mtime catch the "immutable"
    files being rewritten after all -- that forces a rebuild rather than serving
    a frame built from the old contents."""

    relpath: str
    size: int
    mtime_ns: int


def file_entries(root: Path, files: Sequence[Path]) -> list[FileEntry]:
    entries = []
    for f in files:
        st = f.stat()
        entries.append(FileEntry(str(f.relative_to(root)), st.st_size, st.st_mtime_ns))
    return entries


@dataclass(frozen=True)
class CachedFrame:
    frame: pd.DataFrame
    entries: list[FileEntry]
    raw_rows: int  # rows in the raw files BEFORE dedupe -- the next file's index offset
    full_rebuild_at: datetime


def _none_mask(values: np.ndarray) -> np.ndarray:
    return np.fromiter((v is None for v in values), dtype=bool, count=len(values))


def frames_identical(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    """Exact equality, including the `None`-vs-`NaN` distinction that
    `assert_frame_equal` treats as equal."""
    try:
        pd.testing.assert_frame_equal(a, b, check_exact=True)
    except AssertionError:
        return False
    for col in a.columns:
        if a[col].dtype == object and not np.array_equal(
            _none_mask(a[col].to_numpy()), _none_mask(b[col].to_numpy())
        ):
            return False
    return True


class StoreCache:
    def __init__(self, cache_dir: Path | str, store_root: Path) -> None:
        self.dir = Path(cache_dir)
        self.store_root = str(Path(store_root).resolve())

    # --- read ---------------------------------------------------------------

    def _read_manifest(self) -> dict | None:
        path = self.dir / _MANIFEST
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            log.warning("store cache: unreadable manifest, ignoring it")
            return None

    def load(self) -> CachedFrame | None:
        """The cached frame, or None if there is no usable cache. Never raises."""
        manifest = self._read_manifest()
        if manifest is None:
            return None
        expected = {
            "version": CACHE_FORMAT_VERSION,
            "store_root": self.store_root,
            "pandas": pd.__version__,
            "pyarrow": pa.__version__,
        }
        for key, value in expected.items():
            if manifest.get(key) != value:
                log.info("store cache: %s changed (%r -> %r), rebuilding", key, manifest.get(key), value)
                return None
        try:
            df = pd.read_parquet(self.dir / manifest["base"])
            for col in manifest["object_columns"]:
                flag = df.pop(_NAN_PREFIX + col).to_numpy()
                values = df[col].to_numpy(dtype=object, na_value=None)
                values[flag] = np.nan
                df[col] = pd.Series(values, index=df.index, dtype=object)
            if list(df.columns) != manifest["columns"] or {c: str(t) for c, t in df.dtypes.items()} != manifest["dtypes"]:
                log.warning("store cache: schema/dtypes do not round-trip, rebuilding")
                return None
            return CachedFrame(
                frame=df,
                entries=[FileEntry(*e) for e in manifest["files"]],
                raw_rows=int(manifest["raw_rows"]),
                full_rebuild_at=datetime.fromisoformat(manifest["full_rebuild_at"]),
            )
        except Exception:
            log.warning("store cache: failed to load base, rebuilding", exc_info=True)
            return None

    # --- write --------------------------------------------------------------

    def save(self, cached: CachedFrame) -> None:
        """Persist `cached`. Never raises: a failed save only means the next
        tick does more reading."""
        try:
            self._save(cached)
        except Exception:
            log.warning("store cache: save failed (next tick rebuilds or extends)", exc_info=True)

    def _save(self, cached: CachedFrame) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        previous = (self._read_manifest() or {}).get("base")
        df = cached.frame

        # preserve_index keeps the raw-position labels the store's dedupe
        # produced, so a loaded frame is identical to a freshly built one.
        table = pa.Table.from_pandas(df, preserve_index=True)
        object_columns = [c for c in df.columns if df[c].dtype == object]
        for col in object_columns:
            values = df[col].to_numpy()
            table = table.append_column(_NAN_PREFIX + col, pa.array(pd.isna(values) & ~_none_mask(values)))

        base = f"base-{uuid4().hex}.parquet"
        tmp = self.dir / f"{base}.tmp"
        pq.write_table(table, tmp)
        os.replace(tmp, self.dir / base)

        manifest = {
            "version": CACHE_FORMAT_VERSION,
            "store_root": self.store_root,
            "pandas": pd.__version__,
            "pyarrow": pa.__version__,
            "base": base,
            "columns": list(df.columns),
            "dtypes": {c: str(t) for c, t in df.dtypes.items()},
            "object_columns": object_columns,
            "raw_rows": cached.raw_rows,
            "rows": len(df),
            "saved_at": datetime.now(UTC).isoformat(),
            "full_rebuild_at": cached.full_rebuild_at.isoformat(),
            "files": [[e.relpath, e.size, e.mtime_ns] for e in cached.entries],
        }
        tmp_manifest = self.dir / f"{_MANIFEST}.{uuid4().hex}.tmp"
        tmp_manifest.write_text(json.dumps(manifest, separators=(",", ":")))
        os.replace(tmp_manifest, self.dir / _MANIFEST)

        if previous and previous != base:
            (self.dir / previous).unlink(missing_ok=True)

    # --- housekeeping ---------------------------------------------------------

    def clean(self) -> list[Path]:
        """Delete crash leftovers: temp files and base files the manifest no
        longer points at, once they are old enough not to be another process's
        in-progress save. Returns what was removed. Never raises."""
        removed: list[Path] = []
        if not self.dir.exists():
            return removed
        current = (self._read_manifest() or {}).get("base")
        cutoff = datetime.now(UTC) - STALE_LEFTOVER_AGE
        for path in self.dir.iterdir():
            is_leftover = path.name.endswith(".tmp") or (
                path.name.startswith("base-") and path.name != current
            )
            if not is_leftover:
                continue
            try:
                if datetime.fromtimestamp(path.stat().st_mtime, UTC) < cutoff:
                    path.unlink()
                    removed.append(path)
            except OSError:
                pass
        if removed:
            log.info("store cache: removed %d stale leftover file(s)", len(removed))
        return removed

    def clear(self) -> int:
        """Remove the whole cache. The next read rebuilds it from the raw files."""
        if not self.dir.exists():
            return 0
        n = 0
        for path in self.dir.iterdir():
            if path.is_file():
                path.unlink()
                n += 1
        return n

    def status(self) -> dict:
        manifest = self._read_manifest()
        if manifest is None:
            return {"cached": False, "dir": str(self.dir)}
        base = self.dir / manifest["base"]
        return {
            "cached": True,
            "dir": str(self.dir),
            "files_covered": len(manifest["files"]),
            "rows": manifest["rows"],
            "raw_rows": manifest["raw_rows"],
            "base_mb": round(base.stat().st_size / 1e6, 1) if base.exists() else None,
            "saved_at": manifest["saved_at"],
            "full_rebuild_at": manifest["full_rebuild_at"],
            "store_root": manifest["store_root"],
        }


def main(argv: Sequence[str] | None = None) -> None:
    """`python -m src.store.store_cache status|clear [store_root]`"""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in {"status", "clear"}:
        raise SystemExit("usage: python -m src.store.store_cache status|clear [store_root]")
    root = Path(args[1] if len(args) > 1 else "data/snapshots")
    cache = StoreCache(DEFAULT_CACHE_DIR, root)
    if args[0] == "status":
        for key, value in cache.status().items():
            print(f"{key}: {value}")
    else:
        print(f"removed {cache.clear()} file(s) from {cache.dir}; next monitor tick rebuilds it")


if __name__ == "__main__":
    main()
