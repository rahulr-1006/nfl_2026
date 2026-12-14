"""A2/A4 screen: which same-game families are correlated enough to be worth pricing?

No prices exist for same-game parlays (A1 is out of scope), so this is the
backlog's pre-price screen: the largest edge a family can offer against a book
that multiplies vigged legs is lift / (1 + vig)^2 - 1, so a family whose lift
P(A and B) / (P(A) P(B)) never reaches min_lift = 1.13 (at the measured 6.29%
prop vig) cannot pay anywhere and should not get a paid price pull.

Method (backlog A2): every leg is put on a uniform rank so that "over at a
market line with probability p" is just "U > 1 - p". Player stats are first
standardized within player-season (leave-one-out), which strips the player
level the market already prices; game legs are residuals against the closing
line. Ranks are taken within each half (2010-2017 fit, 2018-2024 test) so each
half's marginals are exact and the transport gate compares dependence only.

Rule frozen in REPORT.md's ledger (A2/A4) before this ran.

    .venv/bin/python -m scripts.strategy_tests.a2_dependence_screen
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from scripts.strategy_tests._common import STATIC, load_schedules, record

MIN_LIFT = 1.13  # (1 + 0.0629)^2, measured prop vig
FIT, TEST = range(2010, 2018), range(2018, 2025)
SPREAD_BINS, SPREAD_LABELS = [0, 3, 7, np.inf], ["spr<3", "spr3-6.5", "spr>=7"]
TOTAL_BINS, TOTAL_LABELS = [0, 41, 47.5, np.inf], ["tot<41", "tot41-47", "tot>47"]
GRID = (0.3, 0.5, 0.7)
N_BOOT = 2000
RNG = np.random.default_rng(20261214)


# ---------------------------------------------------------------- data
def loo_z(df: pd.DataFrame, col: str) -> pd.Series:
    """Leave-one-out z of `col` within player-season; NaN with < 4 other games or zero spread."""
    g = df.groupby(["player_id", "season"])[col]
    n, s, q = g.transform("count"), g.transform("sum"), g.transform(lambda x: (x ** 2).sum())
    x = df[col]
    m = (s - x) / (n - 1)
    var = ((q - x ** 2) - (n - 1) * m ** 2) / (n - 2)
    z = (x - m) / np.sqrt(var)
    return z.where((n - 1 >= 4) & (var > 0))


def players() -> pd.DataFrame:
    ps = pd.read_parquet(STATIC / "player_stats_full_2010_2024.parquet")
    ps = ps[(ps["season_type"] == "REG") & ps["season"].between(2010, 2024)].copy()
    for c in ["attempts", "carries", "targets", "passing_yards", "passing_tds", "rushing_yards",
              "receiving_yards", "rushing_tds", "receiving_tds"]:
        ps[c] = ps[c].fillna(0)
    for c in ["passing_yards", "passing_tds", "attempts", "rushing_yards", "receiving_yards"]:
        ps[f"z_{c}"] = loo_z(ps, c)
    ps["anytime_td"] = ((ps["rushing_tds"] + ps["receiving_tds"]) > 0).astype(float)
    return ps


def roles(ps: pd.DataFrame) -> pd.DataFrame:
    """Team-game role table: QB, RB1, WR1, WR2 by leave-one-out season usage share."""
    usage = {"QB": "attempts", "RB": "carries", "WR": "targets"}
    out = []
    for pos, col in usage.items():
        p = ps[ps["position"] == pos].copy()
        season_tot = p.groupby(["player_id", "season", "team"])[col].transform("sum")
        p["loo_use"] = season_tot - p[col]
        p = p.sort_values("loo_use", ascending=False)
        p["rank"] = p.groupby(["game_id", "team"]).cumcount() + 1
        keep = {"QB": [1], "RB": [1], "WR": [1, 2]}[pos]
        p = p[p["rank"].isin(keep)]
        p["role"] = p["rank"].map(lambda r, pos=pos: f"{pos}{r}" if pos != "QB" else "QB")
        out.append(p)
    return pd.concat(out)


def games() -> pd.DataFrame:
    s = load_schedules(2010, 2024)
    s = s[(s["game_type"] == "REG")].dropna(subset=["result", "spread_line", "total_line"]).copy()
    s["home_fav"] = s["spread_line"] >= 0
    s["fav_team"] = np.where(s["home_fav"], s["home_team"], s["away_team"])
    s["dog_team"] = np.where(s["home_fav"], s["away_team"], s["home_team"])
    fav_margin = np.where(s["home_fav"], s["result"], -s["result"])
    s["cover_resid"] = fav_margin - s["spread_line"].abs()
    s["total_resid"] = s["home_score"] + s["away_score"] - s["total_line"]
    s["home_tt_resid"] = s["home_score"] - (s["total_line"] + s["spread_line"]) / 2
    s["away_tt_resid"] = s["away_score"] - (s["total_line"] - s["spread_line"]) / 2
    s["spr_bin"] = pd.cut(s["spread_line"].abs(), SPREAD_BINS, labels=SPREAD_LABELS, right=False)
    s["tot_bin"] = pd.cut(s["total_line"], TOTAL_BINS, labels=TOTAL_LABELS, right=False)
    s["half"] = np.where(s["season"].isin(FIT), "fit", "test")
    return s


# ---------------------------------------------------------------- family frames
def team_games(s: pd.DataFrame) -> pd.DataFrame:
    home = s.assign(team=s["home_team"], tt_resid=s["home_tt_resid"])
    away = s.assign(team=s["away_team"], tt_resid=s["away_tt_resid"])
    cols = ["game_id", "season", "half", "spr_bin", "tot_bin", "team", "tt_resid"]
    return pd.concat([home[cols], away[cols]], ignore_index=True)


def role_stat(r: pd.DataFrame, role: str, col: str, name: str) -> pd.DataFrame:
    return r[r["role"] == role][["game_id", "team", col]].rename(columns={col: name})


def build_families(s: pd.DataFrame, r: pd.DataFrame) -> dict[str, tuple[pd.DataFrame, str, str]]:
    """name -> (frame with columns a, b, game_id, half, strata; direction A; direction B).
    `b_binary` families carry a 0/1 leg that is not re-thresholded."""
    tg = team_games(s)
    qb_py = role_stat(r, "QB", "z_passing_yards", "qb_py")
    qb_td = role_stat(r, "QB", "z_passing_tds", "qb_td")
    qb_att = role_stat(r, "QB", "z_attempts", "qb_att")
    rb_ry = role_stat(r, "RB1", "z_rushing_yards", "rb_ry")
    rb_td = role_stat(r, "RB1", "anytime_td", "rb_td")
    wr1 = role_stat(r, "WR1", "z_receiving_yards", "wr1")
    wr2 = role_stat(r, "WR2", "z_receiving_yards", "wr2")
    base = ["game_id", "season", "half", "spr_bin", "tot_bin"]
    g = s[[*base, "fav_team", "dog_team", "cover_resid", "total_resid"]]
    g = g[(g["cover_resid"] != 0)]  # pushes are not a corner of either leg

    fam = {}
    f1 = g.merge(rb_ry, left_on=["game_id", "fav_team"], right_on=["game_id", "team"])
    fam["F1 fav cover x fav RB1 rush over"] = (f1.rename(columns={"cover_resid": "a", "rb_ry": "b"}), "over", "over")
    f2 = g.merge(qb_att, left_on=["game_id", "dog_team"], right_on=["game_id", "team"])
    fam["F2 fav cover x dog QB att over"] = (f2.rename(columns={"cover_resid": "a", "qb_att": "b"}), "over", "over")
    f3 = tg[tg["tt_resid"] != 0].merge(qb_td, on=["game_id", "team"])
    fam["F3 team pts over x own QB pass TD over"] = (f3.rename(columns={"tt_resid": "a", "qb_td": "b"}), "over", "over")
    gh = s[[*base, "home_team", "away_team"]]
    f4 = (gh.merge(qb_py, left_on=["game_id", "home_team"], right_on=["game_id", "team"])
          .merge(qb_py.rename(columns={"qb_py": "qb_py_away", "team": "team_away"}),
                 left_on=["game_id", "away_team"], right_on=["game_id", "team_away"]))
    fam["F4 both QB pass yds over"] = (f4.rename(columns={"qb_py": "a", "qb_py_away": "b"}), "over", "over")
    f5 = tg.merge(rb_ry, on=["game_id", "team"]).merge(qb_py, on=["game_id", "team"])
    fam["F5 RB1 rush over x own QB pass yds under"] = (f5.rename(columns={"rb_ry": "a", "qb_py": "b"}), "over", "under")
    f6 = tg.merge(wr1, on=["game_id", "team"]).merge(wr2, on=["game_id", "team"])
    fam["F6 WR1 x WR2 rec yds over"] = (f6.rename(columns={"wr1": "a", "wr2": "b"}), "over", "over")
    f7 = tg[tg["tt_resid"] != 0].merge(rb_td, on=["game_id", "team"])
    fam["F7 team pts over x RB1 anytime TD"] = (f7.rename(columns={"tt_resid": "a", "rb_td": "b"}), "over", "binary")
    ca = tg.merge(qb_py, on=["game_id", "team"]).merge(rb_ry, on=["game_id", "team"])
    fam["C-a QB pass yds x RB1 rush yds (ctrl ~1)"] = (ca.rename(columns={"qb_py": "a", "rb_ry": "b"}), "over", "over")
    cb = g[g["total_resid"] != 0]
    fam["C-b fav cover x game over (ctrl ~1)"] = (cb.rename(columns={"cover_resid": "a", "total_resid": "b"}), "over", "over")
    cp = tg.merge(qb_py, on=["game_id", "team"]).merge(wr1, on=["game_id", "team"])
    fam["C+ QB pass yds x WR1 rec yds (ctrl +)"] = (cp.rename(columns={"qb_py": "a", "wr1": "b"}), "over", "over")
    return fam


def to_uniform(df: pd.DataFrame, b_binary: bool) -> pd.DataFrame:
    """Rank a (and b unless binary) to (0, 1) within each half; ties broken by a seeded shuffle."""
    df = df.dropna(subset=["a", "b"]).copy()
    for col in (["a"] if b_binary else ["a", "b"]):
        jitter = RNG.random(len(df)) * 1e-9
        df[f"u_{col}"] = (df[col] + jitter).groupby(df["half"]).rank(pct=True, method="first")
    if b_binary:
        df["u_b"] = np.nan
    return df


def corner(u: np.ndarray, p: float, direction: str) -> np.ndarray:
    return u > 1 - p if direction == "over" else u < p


# ---------------------------------------------------------------- statistics
def cluster_sums(df: pd.DataFrame, ia: np.ndarray, ib: np.ndarray) -> tuple[np.ndarray, ...]:
    codes, _ = pd.factorize(df["game_id"])
    k = codes.max() + 1
    return (np.bincount(codes, weights=ia, minlength=k), np.bincount(codes, weights=ib, minlength=k),
            np.bincount(codes, weights=ia & ib, minlength=k), np.bincount(codes, minlength=k).astype(float))


def boot_lift(df: pd.DataFrame, ia: np.ndarray, ib: np.ndarray) -> dict:
    sa, sb, sab, n = cluster_sums(df, ia, ib)
    g = n.size
    draws = RNG.multinomial(g, np.full(g, 1 / g), size=N_BOOT)
    N, A, B, AB = draws @ n, draws @ sa, draws @ sb, draws @ sab
    lifts = (AB / N) / ((A / N) * (B / N))
    obs = (ia & ib).mean() / (ia.mean() * ib.mean())
    return {"n": len(df), "games": int(g), "lift": float(obs),
            "ci": (float(np.percentile(lifts, 2.5)), float(np.percentile(lifts, 97.5))),
            "p_le_min": float((lifts <= MIN_LIFT).mean()), "joint": float((ia & ib).mean()),
            "joint_boot": (AB / N)}


def legs(df: pd.DataFrame, p_a: float, p_b: float, d_a: str, d_b: str) -> tuple[np.ndarray, np.ndarray]:
    ia = corner(df["u_a"].to_numpy(), p_a, d_a)
    ib = df["b"].to_numpy() > 0.5 if d_b == "binary" else corner(df["u_b"].to_numpy(), p_b, d_b)
    return ia, ib


def transport(df: pd.DataFrame, d_b_binary: bool) -> dict:
    """Share of grid points where the fit-minus-test joint difference excludes 0."""
    fit, test = df[df["half"] == "fit"], df[df["half"] == "test"]
    dirs = [("over", "binary")] if d_b_binary else list(itertools.product(["over", "under"], repeat=2))
    pts = [(pa, pb, da, db) for pa in GRID for pb in (GRID if not d_b_binary else (None,)) for da, db in dirs]
    fails = 0
    for pa, pb, da, db in pts:
        jf = boot_lift(fit, *legs(fit, pa, pb, da, db))["joint_boot"]
        jt = boot_lift(test, *legs(test, pa, pb, da, db))["joint_boot"]
        diff = jf - jt
        lo, hi = np.percentile(diff, [2.5, 97.5])
        fails += int(lo > 0 or hi < 0)
    return {"points": len(pts), "fails": fails, "fail_share": fails / len(pts),
            "passes": fails / len(pts) <= 0.20}


def planted_recovery(template: pd.DataFrame, lifts=(1.0, 1.13, 1.18, 1.37), reps: int = 100) -> pd.DataFrame:
    """Plant a known lift at pA = pB = 0.5 and check this file's own rank +
    bootstrap pipeline recovers it at a real family's n and game clustering.

    synthetic_market.py simulates CLV price paths, not joint legs, so it cannot
    host this check. For a bivariate normal, P(both > median) = 1/4 +
    arcsin(rho) / (2 pi), so lift = 1 + 2 arcsin(rho) / pi; invert for rho.
    """
    rows = []
    base = template[["game_id", "half"]].copy()
    for target in lifts:
        rho = np.sin((target - 1) * np.pi / 2)
        got, covered, screened = [], 0, 0
        for _ in range(reps):
            z1 = RNG.standard_normal(len(base))
            z2 = rho * z1 + np.sqrt(1 - rho ** 2) * RNG.standard_normal(len(base))
            sim = to_uniform(base.assign(a=z1, b=z2), b_binary=False)
            res = boot_lift(sim, *legs(sim, 0.5, 0.5, "over", "over"))
            got.append(res["lift"])
            covered += int(res["ci"][0] <= target <= res["ci"][1])
            screened += int(res["lift"] >= MIN_LIFT and res["ci"][0] >= 1.0)
        rows.append({"planted_lift": target, "n": len(base), "mean_recovered": float(np.mean(got)),
                     "ci_coverage": covered / reps, "share_clearing_screen": screened / reps})
    return pd.DataFrame(rows)


def main() -> None:
    import sys
    if "--planted" in sys.argv:
        s, ps = games(), players()
        fams = build_families(s, roles(ps))
        for name in ("F1 fav cover x fav RB1 rush over", "F3 team pts over x own QB pass TD over"):
            df = to_uniform(fams[name][0], b_binary=False)
            test = df[df["half"] == "test"]
            print(f"\nPlanted-lift recovery at {name} test n / clustering:")
            out = planted_recovery(test)
            print(out.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
            record(f"A2_planted_{name.split()[0]}", {"rows": out.to_dict(orient="records")})
        return
    s, ps = games(), players()
    r = roles(ps)
    fams = build_families(s, r)
    rows, summary = [], {}
    for name, (df, d_a, d_b) in fams.items():
        binary = d_b == "binary"
        df = to_uniform(df, binary)
        test = df[df["half"] == "test"]
        pooled_fit = boot_lift(df[df["half"] == "fit"], *legs(df[df["half"] == "fit"], 0.5, 0.5, d_a, d_b))
        pooled_test = boot_lift(test, *legs(test, 0.5, 0.5, d_a, d_b))
        strata = []
        for (sb, tb), grp in test.groupby(["spr_bin", "tot_bin"], observed=True):
            if grp["game_id"].nunique() < 30:
                continue
            res = boot_lift(grp, *legs(grp, 0.5, 0.5, d_a, d_b))
            res.pop("joint_boot")
            strata.append({"stratum": f"{sb}/{tb}", **res})
            rows.append({"family": name, "stratum": f"{sb}/{tb}", "n": res["n"], "games": res["games"],
                         "lift": res["lift"], "ci_lo": res["ci"][0], "ci_hi": res["ci"][1]})
        tr = transport(df, binary)
        best = max(strata, key=lambda x: x["lift"]) if strata else None
        survives_stratum = any(x["lift"] >= MIN_LIFT and x["ci"][0] >= 1.0 for x in strata)
        p_family = min(1.0, min(x["p_le_min"] for x in strata) * 9) if strata else 1.0
        summary[name] = {"pooled_fit_lift": pooled_fit["lift"], "pooled_test_lift": pooled_test["lift"],
                         "pooled_test_ci": pooled_test["ci"], "n_test": pooled_test["n"],
                         "best_stratum": best["stratum"] if best else None,
                         "best_lift": best["lift"] if best else None, "best_ci": best["ci"] if best else None,
                         "transport": tr, "screen_pass": bool(survives_stratum and tr["passes"]),
                         "bh_p": p_family, "is_control": name.startswith("C")}
        print(f"\n{name}: pooled lift fit {pooled_fit['lift']:.3f} | test {pooled_test['lift']:.3f} "
              f"[{pooled_test['ci'][0]:.3f}, {pooled_test['ci'][1]:.3f}] n={pooled_test['n']}")
        if best:
            print(f"   best test stratum {best['stratum']}: {best['lift']:.3f} [{best['ci'][0]:.3f}, {best['ci'][1]:.3f}] "
                  f"(n={best['n']}); strata >= {MIN_LIFT} with lo>=1: {survives_stratum}")
        print(f"   transport: {tr['fails']}/{tr['points']} grid points differ -> {'PASS' if tr['passes'] else 'FAIL'}; "
              f"SCREEN {'PASS' if summary[name]['screen_pass'] else 'fail'}; family p={p_family:.3f}")
    pd.DataFrame(rows).to_csv(STATIC.parent.parent / "analysis" / "a2_screen_strata_2026-12-14.csv", index=False)
    record("A2_screen", summary)


if __name__ == "__main__":
    main()
