# Train results 2026-12-14: team_total_scan replay for the Weeks 15-18 prereg

Output of `make train-wk15-18`, run twice from scratch (identical apart from the timestamp line).

```
TRAIN RUN for Weeks 15-18  (team_total_scan replay)  as of 2026-12-14 07:10 UTC
games played Weeks 1-14: 207; with Pinnacle scanner rows: 207; priced observations: 83167
  passing_yards: 7 of 407 priced players absent from the box score (7 games) and so dropped from the summed line
  rushing_yards: 39 of 1200 priced players absent from the box score (38 games) and so dropped from the summed line

OVER BASE RATE: share of team-games clearing the summed latest pre-kickoff Pinnacle line (all buckets)
  rushing_yards  64.7% of 402  mean actual - line +21.0 yds  (scanner assumes 50%)
  passing_yards  57.0% of 400  mean actual - line +11.1 yds  (scanner assumes 50%)

AS QUOTED (p_over = 0.5): rule as coded (edge >= 3%, earliest firing per event/side/stat)
  ROI CI resamples games; null = evaluation.random_bet_benchmark with fair_prob = p_team x p_over (no-vig joint under independence)
  all                            n=352  games=191  model edge +5.8%  realized ROI +29.1% [-2.7%, +62.5%]  hit 23.3% vs model 19.5% / indep 16.4%  null p=0.000  surv 100% (n=368)  void 3
  passing_yards / underdog       n=178  games=178  model edge +7.0%  realized ROI +16.3% [-17.4%, +51.9%]  hit 20.8% vs model 20.0% / indep 16.5%  null p=0.034  surv 100% (n=191)  void 1
  rushing_yards / underdog       n=174  games=174  model edge +4.6%  realized ROI +42.3% [+4.8%, +81.0%]  hit 25.9% vs model 19.0% / indep 16.3%  null p=0.000  surv 99% (n=177)  void 2
  all | Weeks 1-9                n=239  games=128  model edge +5.8%  realized ROI +27.9% [-10.8%, +70.2%]  hit 22.6% vs model 19.9% / indep 16.7%  null p=0.001  surv 100% (n=251)  void 3
  all | Weeks 10-14              n=113  games=63   model edge +5.8%  realized ROI +31.7% [-21.8%, +91.4%]  hit 24.8% vs model 18.7% / indep 15.7%  null p=0.013  surv 99% (n=117)  void 0

CORRECTED (p_over = measured base rate; isolates the lift): rule as coded (edge >= 3%, earliest firing per event/side/stat)
  ROI CI resamples games; null = evaluation.random_bet_benchmark with fair_prob = p_team x p_over (no-vig joint under independence)
  all                            n=352  games=191  model edge +5.8%  realized ROI +6.0% [-20.3%, +33.3%]  hit 23.3% vs model 23.7% / indep 19.9%  null p=0.065  surv 100% (n=368)  void 3
  passing_yards / underdog       n=178  games=178  model edge +7.0%  realized ROI +2.0% [-27.5%, +33.2%]  hit 20.8% vs model 22.8% / indep 18.8%  null p=0.228  surv 100% (n=191)  void 1
  rushing_yards / underdog       n=174  games=174  model edge +4.6%  realized ROI +10.0% [-19.0%, +39.9%]  hit 25.9% vs model 24.6% / indep 21.1%  null p=0.075  surv 99% (n=177)  void 2
  all | Weeks 1-9                n=239  games=128  model edge +5.8%  realized ROI +5.0% [-27.0%, +39.9%]  hit 22.6% vs model 24.2% / indep 20.3%  null p=0.117  surv 100% (n=251)  void 3
  all | Weeks 10-14              n=113  games=63   model edge +5.8%  realized ROI +7.9% [-36.3%, +57.0%]  hit 24.8% vs model 22.7% / indep 19.1%  null p=0.162  surv 99% (n=117)  void 0

THRESHOLD SWEEP, corrected price (each threshold re-replayed: earliest firing at >= threshold;
  evaluate_at_threshold's CI resamples bets, not games, so it is narrower than the clustered CI above)
  >=  0.0%  n=356  games=189  ROI +2.4% [-17.8%, +23.1%]  hit +23.3%
  >=  1.0%  n=356  games=189  ROI +2.4% [-17.8%, +23.1%]  hit +23.3%
  >=  2.0%  n=355  games=189  ROI +2.7% [-17.6%, +23.2%]  hit +23.4%
  >=  3.0%  n=352  games=191  ROI +6.0% [-14.6%, +27.9%]  hit +23.3%
  >=  4.0%  n=349  games=190  ROI +6.1% [-14.9%, +27.8%]  hit +23.2%
  >=  5.0%  n=315  games=185  ROI +9.8% [-13.3%, +33.8%]  hit +23.5%
  >=  7.5%  n=160  games=159  ROI +0.9% [-30.7%, +33.8%]  hit +20.0%
  >= 10.0%  n=95   games=95   ROI +37.9% [-9.2%, +87.6%]  hit +26.3%
  monotonic (rows with n >= 30): False

LIFT REPLICATION at Pinnacle's close, 2026 Weeks 1-14 (team wins AND clears summed line)
  passing_yards  underdog        n=178  lift 1.153 [0.950, 1.358]  priced-with (2024) 1.216
  passing_yards  narrow          n=42   lift 1.000 [0.698, 1.313]  priced-with (2024) 0.943
  passing_yards  favorite        n=107  lift 0.986 [0.865, 1.107]  priced-with (2024) gated
  passing_yards  heavy_favorite  n=71   lift 1.051 [0.951, 1.166]  priced-with (2024) gated
  rushing_yards  underdog        n=179  lift 1.297 [1.135, 1.478]  priced-with (2024) 1.167
  rushing_yards  narrow          n=43   lift 1.244 [0.956, 1.610]  priced-with (2024) 1.045
  rushing_yards  favorite        n=108  lift 1.131 [1.041, 1.237]  priced-with (2024) gated
  rushing_yards  heavy_favorite  n=71   lift 1.123 [1.021, 1.255]  priced-with (2024) gated

POWER for Weeks 15-18
  firing rate 1.70 settled bets per game (352 over 207 games replayed) -> projected n = 109 over 64 games
  per-bet return SD 2.04  ->  SE of mean ROI at n=109: 19.6%
  observed ROI needed: CI lower bound > 0 needs >= +38.4%; beating the random-side null (95th pct) needs >= +15.9%
  P(pass) if the scanner's quoted edge (+5.8%) is exactly true: 2.9%
  P(pass) if there is no correlation (lift = 1, EV -11.2%): 0.2%  (false-positive rate)

WIND TILT (exploratory, not gated)
  82 of 352 settled bets have a wind reading (45 of 207 played games; max 13 mph)
  wind 0-10 mph: n=59 hit 20.3% over 62.7% ROI -13.6%
  wind 10-99 mph: n=23 hit 39.1% over 56.5% ROI +90.7%

LOOK-AHEAD AUDIT (violations; expected 0)
  firing at/after the schedule kickoff: 0 of 371
  firing time not a Pinnacle capture of that game: 0
  settled on a stats row other than that game's own: 0
  in-game Pinnacle rows a row-wise capture < event_start_time filter would admit: 196 in 36 games (all cutoffs here use the schedule kickoff instead)
  Week 12 (services dark 11-26 18:02 to 12-03 14:46 UTC): 11 of 16 games have no Pinnacle capture in their last 48h; 13 firings, latest-state lines stale
  (not a violation) firings with no summed line for the bet's own team: 16, left unsettled: the scanner prices a side even when only the opponent has lines
```

## D1 counts and power (prices only, no 2026 outcomes)

```
player-games with a Pinnacle rushing line: 1205 in 203 games
  ... with >=1 execution book under at Pinnacle's line (latest pre-kickoff quotes): 1025 in 203 games
  per game: 5.05
  books quoting: {'fanduel': 838, 'draftkings': 472, 'betmgm': 312, 'betrivers': 309, 'williamhill_us': 83}
  by week: {1: 81, 2: 82, 3: 84, 4: 87, 5: 84, 6: 76, 7: 68, 8: 71, 9: 66, 10: 64, 11: 67, 12: 54, 13: 67, 14: 74}
  Weeks 10-14 per game: 4.87
2023-24 Pinnacle rushing unders (fit set): n=2772 in 564 games, m=4.91/game, within-game ICC=-0.026 95% CI [-0.05 -0.  ]
D1 rule, 2026 Wk1-14 (prices only): 1001 contracts / 203 games = 4.93/game; best price median 1.885 mean 1.887; Pinnacle fair under mean 0.503; entry EV vs fair median -5.37%; books {'fanduel': 490, 'draftkings': 292, 'betrivers': 106, 'betmgm': 96, 'williamhill_us': 17}
Weeks 10-14 rate 4.73/game -> Weeks 15-18 projected n = 303
  lead: under 3.1pp above fair (53.1%): ROI +0.09%  n=303: SE 5.40%  P(CI lo>0) 2.6%
  lead: under 3.1pp above fair (53.1%): ROI +0.09%  n=1100: SE 2.84%  P(CI lo>0) 2.7%
  lead: under 3.1pp above fair (53.1%): ROI +0.09%  n=2200: SE 2.01%  P(CI lo>0) 2.8%
    n for 50% / 80% power: 4091328 / 8349648
  counter-evidence: no edge (50%): ROI -5.75%  n=303: SE 5.41%  P(CI lo>0) 0.1%
  counter-evidence: no edge (50%): ROI -5.75%  n=1100: SE 2.84%  P(CI lo>0) 0.0%
  counter-evidence: no edge (50%): ROI -5.75%  n=2200: SE 2.01%  P(CI lo>0) 0.0%
  same 3.1pp edge at a vig-free 2.00: ROI +6.20%, n for 50%/80% power 996/2032
```
