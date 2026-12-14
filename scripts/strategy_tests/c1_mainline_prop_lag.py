"""C1 (mainline move -> prop lag) and C3 (edge-decay curve), one store pass.

C1: books are said to build props from the team total the spread and total
imply. A big Pinnacle mainline move is then a timestamped proxy for news the
QB props should absorb. If they absorb it late, the next props capture still
offers the old number on the side the move implies. Structural: no forecast,
the trigger is the market's own move.

C3: descriptive only. How does the best soft price's closing EV vary with
hours to kickoff? It tells the user when prop prices are softest, without a bet.

Rules are frozen in REPORT.md's ledger (C1, C3) before this ran. Data notes:
kickoff = event_start_time on the event's LATEST capture; Week 12 has no valid
closes (services dark 11-26 -> 12-03) and is excluded.

    .venv/bin/python -m scripts.strategy_tests.c1_mainline_prop_lag
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.strategy_tests._common import (
    ANCHOR_BOOK,
    EXECUTION_BOOKS,
    NO_CLOSE_WEEKS_2026,
    STATIC,
    event_kickoffs,
    load_store,
    record,
)
from src.backtest.evaluation import random_bet_benchmark
from src.backtest.pinnacle_lag import pinnacle_fair_path
from src.clv.metrics import clustered_bootstrap
from src.store.prop_settlement import normalize_player_name

FIXED_BOOKS = (ANCHOR_BOOK, *EXECUTION_BOOKS)
C1_STATS = ("passing_yards", "passing_tds")
C3_STATS = ("passing_yards", "passing_tds", "receiving_yards", "receptions")  # rushing excluded: gate fail
MAX_MAINLINE_GAP = pd.Timedelta(minutes=75)
MAX_ENTRY_DELAY = pd.Timedelta(minutes=90)
MIN_TOTAL_MOVE = 1.5
MIN_SPREAD_MOVE = 1.5
KEY_NUMBERS = (3.0, 7.0)
MIN_TEAM_TOTAL_MOVE = 0.5
H1_CLOSE_EV = 0.0298
BAD_QUOTE_EV = 0.15  # project convention: entry EV > 15% is a bad quote, not an edge
CONTRACT = ["event_id", "player_name", "prop_stat", "line"]
HOUR_BINS = [0, 1, 3, 6, 12, 24, 48, 96, np.inf]


def weeks_ok(df: pd.DataFrame) -> pd.DataFrame:
    return df[(df["week"] <= 14) & ~df["week"].isin(NO_CLOSE_WEEKS_2026)]


def apply_kickoff(df: pd.DataFrame, kick: pd.Series) -> pd.DataFrame:
    """Overwrite event_start_time with the latest-capture kickoff, then keep pre-kickoff rows."""
    df = df.copy()
    df["event_start_time"] = df["event_id"].map(kick)
    return df[df["capture_time"] < df["event_start_time"]]


# ---------------------------------------------------------------- mainline triggers
def pinnacle_main_lines(main: pd.DataFrame) -> pd.DataFrame:
    """Per (event, capture): Pinnacle's main home spread line and main total line."""
    pin = main[main["book"] == ANCHOR_BOOK]
    sp = pin[pin["market"] == "spread"]
    home = sp[sp["side"] == "home"][["event_id", "capture_time", "line", "price_decimal"]]
    away = sp[sp["side"] == "away"][["event_id", "capture_time", "line", "price_decimal"]].copy()
    away["line"] = -away["line"]  # pair home L with away -L
    s = home.merge(away, on=["event_id", "capture_time", "line"], suffixes=("_h", "_a"))
    s["imb"] = (1 / s["price_decimal_h"] - 1 / s["price_decimal_a"]).abs()
    s = s.sort_values("imb").groupby(["event_id", "capture_time"]).head(1)
    s = s[["event_id", "capture_time", "line"]].rename(columns={"line": "home_line"})

    tt = pin[pin["market"] == "total"]
    t = tt.pivot_table(index=["event_id", "capture_time", "line"], columns="side",
                       values="price_decimal", aggfunc="last").reset_index().dropna(subset=["over", "under"])
    t["imb"] = (1 / t["over"] - 1 / t["under"]).abs()
    t = t.sort_values("imb").groupby(["event_id", "capture_time"]).head(1)
    t = t[["event_id", "capture_time", "line"]].rename(columns={"line": "total"})
    return s.merge(t, on=["event_id", "capture_time"]).sort_values(["event_id", "capture_time"])


def crosses_key(prev: pd.Series, new: pd.Series) -> pd.Series:
    out = pd.Series(False, index=prev.index)
    for k in KEY_NUMBERS:
        a, b = prev.abs() - k, new.abs() - k
        out |= (a * b < 0) | ((a == 0) != (b == 0))  # through the number, or on/off it
    return out


def detect_mainline_triggers(lines: pd.DataFrame) -> pd.DataFrame:
    g = lines.groupby("event_id")
    lines = lines.assign(prev_time=g["capture_time"].shift(), prev_home=g["home_line"].shift(),
                         prev_total=g["total"].shift())
    lines = lines.dropna(subset=["prev_time"])
    lines = lines[(lines["capture_time"] - lines["prev_time"]) <= MAX_MAINLINE_GAP].copy()
    lines["dT"] = lines["total"] - lines["prev_total"]
    lines["dHomeLine"] = lines["home_line"] - lines["prev_home"]
    trig = ((lines["dT"].abs() >= MIN_TOTAL_MOVE) | (lines["dHomeLine"].abs() >= MIN_SPREAD_MOVE)
            | crosses_key(lines["prev_home"], lines["home_line"]))
    t = lines[trig].copy()
    ds = -t["dHomeLine"]  # home projected margin = -home_line
    t["dtt_home"] = t["dT"] / 2 + ds / 2
    t["dtt_away"] = t["dT"] / 2 - ds / 2
    return t


# ---------------------------------------------------------------- props helpers
def qb_teams(props: pd.DataFrame) -> pd.DataFrame:
    """(event, player) -> team from the 2026 weekly roster: a pre-game input."""
    r = pd.read_parquet(STATIC / "rosters_weekly_2026_2026.parquet")[["week", "team", "full_name"]].dropna()
    r["norm"] = r["full_name"].map(normalize_player_name)
    r = r.drop_duplicates(["week", "norm", "team"])
    pl = props[["event_id", "week", "home_team", "away_team", "player_name"]].drop_duplicates()
    pl["norm"] = pl["player_name"].map(normalize_player_name)
    m = pl.merge(r, on=["week", "norm"], how="left")
    m = m[(m["team"] == m["home_team"]) | (m["team"] == m["away_team"])]
    m = m[~m.duplicated(["event_id", "player_name"], keep=False)]
    m["is_home"] = m["team"] == m["home_team"]
    return m[["event_id", "player_name", "team", "is_home"]]


def pinnacle_main_prop_line_at(props: pd.DataFrame) -> pd.DataFrame:
    """Per (event, player, stat, capture): Pinnacle's main line (sides closest to even)."""
    pin = props[props["book"] == ANCHOR_BOOK]
    w = pin.pivot_table(index=["event_id", "player_name", "prop_stat", "capture_time", "line"],
                        columns="side", values="price_decimal", aggfunc="last").reset_index()
    w = w.dropna(subset=["over", "under"])
    w["imb"] = (1 / w["over"] - 1 / w["under"]).abs()
    return w.sort_values("imb").groupby(["event_id", "player_name", "prop_stat", "capture_time"]).head(1)[
        ["event_id", "player_name", "prop_stat", "capture_time", "line"]]


def best_exec(props: pd.DataFrame) -> pd.DataFrame:
    """Best execution-book price per (contract, side, capture), both sides side by side."""
    ex = props[props["book"].isin(EXECUTION_BOOKS)]
    b = ex.groupby([*CONTRACT, "capture_time", "side"], observed=True)["price_decimal"].max().unstack("side")
    return b.reset_index()


def close_fair(path: pd.DataFrame) -> pd.DataFrame:
    return (path.sort_values("capture_time").groupby(CONTRACT, as_index=False).last()[[*CONTRACT, "fair_over"]]
            .rename(columns={"fair_over": "close_over"}))


def settle(bets: pd.DataFrame) -> pd.DataFrame:
    s = pd.read_parquet(STATIC / "player_stats_2026_2026.parquet")
    s = s.dropna(subset=["player_display_name"]).copy()
    s["norm"] = s["player_display_name"].map(normalize_player_name)
    long = s.melt(id_vars=["game_id", "norm"], value_vars=list(C1_STATS), var_name="prop_stat", value_name="actual")
    long = long.drop_duplicates(["game_id", "norm", "prop_stat"]).rename(columns={"game_id": "event_id"})
    bets = bets.assign(norm=bets["player_name"].map(normalize_player_name))
    out = bets.merge(long, on=["event_id", "norm", "prop_stat"], how="left")
    diff = np.where(out["side"] == "over", out["actual"] - out["line"], out["line"] - out["actual"])
    out["won"] = np.where(diff > 0, True, np.where(diff < 0, False, None))
    return out


def icc_deff(values: np.ndarray, clusters: np.ndarray) -> tuple[float, float, float]:
    """(rho, mean cluster size m, design effect) by one-way ANOVA ICC."""
    df = pd.DataFrame({"v": values, "g": clusters})
    k = df.groupby("g")["v"].agg(["mean", "size"])
    n, g = len(df), len(k)
    if g < 2 or n <= g:
        return float("nan"), float("nan"), float("nan")
    grand = df["v"].mean()
    msb = (k["size"] * (k["mean"] - grand) ** 2).sum() / (g - 1)
    msw = ((df["v"] - df["g"].map(k["mean"])) ** 2).sum() / (n - g)
    m0 = (n - (k["size"] ** 2).sum() / n) / (g - 1)
    rho = max(0.0, (msb - msw) / (msb + (m0 - 1) * msw)) if (msb + (m0 - 1) * msw) > 0 else 0.0
    m = n / g
    return float(rho), float(m), float(1 + (m - 1) * rho)


# ---------------------------------------------------------------- C1
def run_c1(props: pd.DataFrame, triggers: pd.DataFrame, path: pd.DataFrame) -> dict:
    p = props[props["prop_stat"].isin(C1_STATS)]
    teams = qb_teams(p)
    pin_main = pinnacle_main_prop_line_at(p)
    bx = best_exec(p)
    caps = p[["event_id", "capture_time"]].drop_duplicates().sort_values("capture_time")

    # Each trigger -> (team, direction) rows.
    tr = []
    for _, t in triggers.iterrows():
        for is_home, dtt in ((True, t["dtt_home"]), (False, t["dtt_away"])):
            if abs(dtt) >= MIN_TEAM_TOTAL_MOVE:
                tr.append({"event_id": t["event_id"], "trigger_time": t["capture_time"], "is_home": is_home,
                           "side": "over" if dtt > 0 else "under", "dtt": dtt, "kick": t["kick"]})
    tr = pd.DataFrame(tr)
    if tr.empty:
        return {"n": 0}
    # Next props capture strictly after the trigger, within MAX_ENTRY_DELAY.
    tr = tr.sort_values("trigger_time")
    tr = pd.merge_asof(tr, caps.rename(columns={"capture_time": "entry_time"}).sort_values("entry_time"),
                       left_on="trigger_time", right_on="entry_time", by="event_id",
                       direction="forward", allow_exact_matches=False)
    tr = tr[tr["entry_time"].notna() & ((tr["entry_time"] - tr["trigger_time"]) <= MAX_ENTRY_DELAY)]

    bets = tr.merge(teams, on=["event_id", "is_home"])
    bets = bets.merge(pin_main.rename(columns={"capture_time": "entry_time"}),
                      on=["event_id", "player_name", "entry_time"])
    bets = bets.merge(bx.rename(columns={"capture_time": "entry_time"}),
                      on=["event_id", "player_name", "prop_stat", "line", "entry_time"])
    bets["price_decimal"] = np.where(bets["side"] == "over", bets["over"], bets["under"])
    bets["opposite_price_decimal"] = np.where(bets["side"] == "over", bets["under"], bets["over"])
    bets = bets.dropna(subset=["price_decimal"])
    # V8: one bet per (event, player, stat) -- the first trigger.
    bets = bets.sort_values("entry_time").drop_duplicates(["event_id", "player_name", "prop_stat"])
    n_raw = len(bets)
    bets = bets.merge(close_fair(path), on=CONTRACT, how="left")
    n_no_close = int(bets["close_over"].isna().sum())
    bets = bets.dropna(subset=["close_over"])
    bets["fair_prob"] = np.where(bets["side"] == "over", bets["close_over"], 1 - bets["close_over"])
    bets["close_ev"] = bets["fair_prob"] * bets["price_decimal"] - 1
    n_bad = int((bets["close_ev"] > BAD_QUOTE_EV).sum())
    bets = bets[bets["close_ev"] <= BAD_QUOTE_EV]

    out = {"n_triggers": int(triggers["event_id"].size), "trigger_games": int(triggers["event_id"].nunique()),
           "n_bets_before_close_join": n_raw, "dropped_no_pinnacle_close_same_line": n_no_close,
           "dropped_bad_quote": n_bad, "n": len(bets), "games": int(bets["event_id"].nunique()),
           "by_stat": bets["prop_stat"].value_counts().to_dict(),
           "by_side": bets["side"].value_counts().to_dict()}
    if len(bets) < 2 or bets["event_id"].nunique() < 2:
        return out
    cb = clustered_bootstrap(bets["close_ev"].to_numpy(), bets["event_id"].to_numpy())
    rho, m, deff = icc_deff(bets["close_ev"].to_numpy(), bets["event_id"].to_numpy())
    out.update({"close_ev": cb["mean"], "close_ev_ci": (cb["ci_lo"], cb["ci_hi"]), "p": cb["p_one_sided"],
                "icc": rho, "mean_legs_per_game": m, "deff": deff, "n_eff": len(bets) / deff,
                "mde80_close_ev": 2.8 * (cb["ci_hi"] - cb["ci_lo"]) / 3.92,
                "larger_than_h1": bool(cb["mean"] > H1_CLOSE_EV),
                "median_entry_delay_min": float((bets["entry_time"] - bets["trigger_time"]).dt.total_seconds().median() / 60),
                "median_hours_to_kick": float((bets["kick"] - bets["entry_time"]).dt.total_seconds().median() / 3600)})

    st = settle(bets)
    graded = st[st["won"].notna()].copy()
    graded["won"] = graded["won"].astype(bool)
    out["settled"] = len(graded)
    if len(graded) >= 2 and graded["event_id"].nunique() >= 2:
        ret = np.where(graded["won"], graded["price_decimal"] - 1, -1.0)
        rb = clustered_bootstrap(ret, graded["event_id"].to_numpy())
        null = random_bet_benchmark(graded[["fair_prob", "price_decimal", "won", "opposite_price_decimal"]])
        out.update({"realized_roi": rb["mean"], "realized_ci": (rb["ci_lo"], rb["ci_hi"]),
                    "null_p": null["p_one_sided"], "null_mean": null["null_mean_roi"],
                    "opp_source": null["opposite_price_source"]})
    bets.to_csv(STATIC.parent.parent / "analysis" / "c1_bets_2026-12-14.csv", index=False)
    return out


# ---------------------------------------------------------------- C3
def run_c3(props: pd.DataFrame, path: pd.DataFrame) -> pd.DataFrame:
    bx = best_exec(props).melt(id_vars=[*CONTRACT, "capture_time"], value_vars=["over", "under"],
                               var_name="side", value_name="price_decimal").dropna(subset=["price_decimal"])
    kick = props.groupby("event_id")["event_start_time"].first()
    bx = bx.merge(close_fair(path), on=CONTRACT, how="inner")
    bx["fair"] = np.where(bx["side"] == "over", bx["close_over"], 1 - bx["close_over"])
    bx["close_ev"] = bx["fair"] * bx["price_decimal"] - 1
    bx = bx[bx["close_ev"] <= BAD_QUOTE_EV]
    bx["hours"] = (bx["event_id"].map(kick) - bx["capture_time"]).dt.total_seconds() / 3600
    bx["bin"] = pd.cut(bx["hours"], HOUR_BINS, right=False)
    per = (bx.groupby(["event_id", "player_name", "prop_stat", "line", "side", "bin"], observed=True)["close_ev"]
           .mean().reset_index())
    rows = []
    for (stat, b), grp in per.groupby(["prop_stat", "bin"], observed=True):
        if grp["event_id"].nunique() < 15:
            continue
        cb = clustered_bootstrap(grp["close_ev"].to_numpy(), grp["event_id"].to_numpy(), n_resamples=2000)
        rows.append({"stat": stat, "hours": str(b), "contract_sides": len(grp), "games": cb["n_clusters"],
                     "mean_close_ev": cb["mean"], "ci_lo": cb["ci_lo"], "ci_hi": cb["ci_hi"],
                     "share_positive": float((grp["close_ev"] > 0).mean())})
    return pd.DataFrame(rows)


def main() -> None:
    cols = ["capture_time", "event_id", "season", "week", "home_team", "away_team", "event_start_time",
            "book", "market", "side", "line", "player_name", "prop_stat", "price_decimal", "price_american"]
    props = weeks_ok(load_store([2026], ["player_prop"], columns=cols))
    props = props[props["prop_stat"].isin(C3_STATS) & props["book"].isin(FIXED_BOOKS)]
    main_rows = weeks_ok(load_store([2026], ["spread", "total"], columns=cols))
    main_rows = main_rows[main_rows["book"] == ANCHOR_BOOK]

    kick = event_kickoffs(pd.concat([props[["event_id", "capture_time", "event_start_time"]],
                                     main_rows[["event_id", "capture_time", "event_start_time"]]]))
    props, main_rows = apply_kickoff(props, kick), apply_kickoff(main_rows, kick)
    print(f"props rows {len(props):,} over {props['event_id'].nunique()} games; "
          f"Pinnacle mainline rows {len(main_rows):,}")

    lines = pinnacle_main_lines(main_rows)
    triggers = detect_mainline_triggers(lines)
    triggers = triggers.merge(kick.rename("kick"), left_on="event_id", right_index=True)
    print(f"C1 triggers: {len(triggers)} over {triggers['event_id'].nunique()} games "
          f"(total>=1.5: {(triggers['dT'].abs()>=MIN_TOTAL_MOVE).sum()}, "
          f"spread>=1.5: {(triggers['dHomeLine'].abs()>=MIN_SPREAD_MOVE).sum()})")

    path = pinnacle_fair_path(props)
    c1 = run_c1(props, triggers, path)
    print("\nC1 result:")
    for k, v in c1.items():
        print(f"  {k}: {v}")
    record("C1", {**c1, "bh_p": c1.get("p")})

    c3 = run_c3(props, path)
    print("\nC3 edge-decay (mean close EV of best execution price, by stat x hours to kickoff):")
    print(c3.to_string(index=False, float_format=lambda x: f"{x:+.4f}"))
    c3.to_csv(STATIC.parent.parent / "analysis" / "c3_edge_decay_2026-12-14.csv", index=False)
    record("C3", {"rows": c3.to_dict(orient="records")})


if __name__ == "__main__":
    main()
