#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot from /input/<id>.in and writes a ranked list of at most
10 eligible game ids (visits < 25,000) to /output/<id>.out.

Method (pure standard library, deterministic, no network):
  * Platform drift: the median log-linear growth slope across established
    games (released >= 14 days ago). Viral weeks drift up (~+0.03/day),
    normal weeks are flat (~0), quiet weeks drift down (~-0.006), dead
    weeks fall faster (~-0.02). The drift both classifies the week type
    (which sets how many games to list, and gates dead weeks to an empty
    list) and shifts every game's projected growth.
  * Per game: despike the 14 daily counts (winsorize at 3x the median of
    the positive days) and take the recent level as the median of the
    last 5 despiked days; estimate the log-linear growth slope with a
    Theil-Sen estimator on the RAW log counts (robust to spikes and
    noise on its own, so despiking first would only truncate real
    explosive breakouts). One-day spikes are discounted by the
    winsorizing of the level.
  * Staying power: the favorites/visits share and the average session
    length, each normalized and averaged, shrink the projected growth
    toward flat when they are weak (games that spike and fade have weak
    staying-power signals).
  * Projection: project the daily series 30 days forward at the shrunk
    growth rate and compare the projected 30-day visits with the visits
    still needed to reach 100,000. Rank by projected / needed.
  * List length adapts to the inferred week type (quiet ~3, normal ~7,
    viral 10) and only games whose projected total reaches at least 65%
    of what they need are listed. Games with fewer than 5 active days of
    history rank below games with a measured track record, because a
    growth slope estimated from 3-4 points is mostly noise; they are
    still listed, by projected ratio, when slots remain.
"""

import json
import math
import os
import statistics

INPUT_DIR = "/input"
OUTPUT_DIR = "/output"

ELIGIBLE_VISITS = 25000
TARGET_VISITS = 100000
FORECAST_DAYS = 30
MAX_PICKS = 10

# Tuned on the 12 public practice snapshots (few parameters, by design).
WINSOR = 3.0          # cap each daily count at this multiple of the median
LEVEL_WINDOW = 5      # recent level = median of the last N despiked days
SLOPE_CAP = 0.25      # cap the estimated log slope (per day)
GROWTH_SCALE = 0.75   # measured slope overstates future growth; shrink it
GROWTH_BASE = -0.015  # baseline drag on the future growth rate
DRIFT_WEIGHT = 1.0    # platform drift added to the growth rate
STAY_SHRINK = 0.6     # how much weak staying power pulls growth to flat
FAV_NORM = 0.06       # favorites share at which staying power is "full"
SESS_NORM = 15.0      # session minutes at which staying power is "full"
MIN_RATIO = 0.65      # only list games projected to reach this share of need
MIN_HISTORY_DAYS = 5  # active days below this make a game's slope unreliable
DEAD_DRIFT = -0.014   # platform drift below this means a dead week: empty
QUIET_DRIFT = -0.001  # drift below this means a quiet week
VIRAL_DRIFT = 0.015   # drift above this means a viral week
MAX_QUIET = 4
MAX_NORMAL = 7


def _median(values):
    return statistics.median(values)


def _theil_sen(xs, ys):
    """Median of pairwise slopes: a robust log-linear growth estimate."""
    slopes = []
    n = len(xs)
    for i in range(n):
        xi = xs[i]
        yi = ys[i]
        for j in range(i + 1, n):
            dx = xs[j] - xi
            if dx:
                slopes.append((ys[j] - yi) / dx)
    if not slopes:
        return 0.0
    return _median(slopes)


def _log_slope(daily):
    """Theil-Sen slope of log daily visits over the days with visits > 0."""
    xs = []
    ys = []
    for i, v in enumerate(daily):
        if v > 0:
            xs.append(i)
            ys.append(math.log(v))
    if len(xs) < 4:
        return 0.0
    return _theil_sen(xs, ys)


def _despike(daily):
    """Winsorize daily counts at WINSOR times the median positive count."""
    positive = [v for v in daily if v > 0]
    if not positive:
        return list(daily)
    cap = WINSOR * _median(positive)
    return [v if v <= cap else cap for v in daily]


def _projected_total(level, rate):
    """Sum of level * exp(rate * t) for t = 1..FORECAST_DAYS."""
    if level <= 0:
        return 0.0
    if abs(rate) < 1e-9:
        return level * FORECAST_DAYS
    if rate > 0:
        return level * math.exp(rate) * (math.exp(FORECAST_DAYS * rate) - 1.0) / (math.exp(rate) - 1.0)
    return level * math.exp(rate) * (1.0 - math.exp(FORECAST_DAYS * rate)) / (1.0 - math.exp(rate))


def forecast(snapshot):
    games = snapshot["games"]

    # Platform drift: median log slope across established games.
    drifts = []
    for game in games:
        if game["days_since_release"] >= 14:
            daily = game["daily_visits"]
            active = sum(1 for v in daily if v > 0)
            if active >= 4:
                drifts.append(_log_slope(daily))
    drift = _median(drifts) if drifts else 0.0

    if drift < DEAD_DRIFT:
        return []

    if drift < QUIET_DRIFT:
        max_picks = MAX_QUIET
    elif drift < VIRAL_DRIFT:
        max_picks = MAX_NORMAL
    else:
        max_picks = MAX_PICKS

    candidates = []
    for game in games:
        visits = game["visits"]
        if visits >= ELIGIBLE_VISITS:
            continue
        raw = game["daily_visits"]
        daily = _despike(raw)
        if not daily:
            continue
        level = _median(daily[-LEVEL_WINDOW:])
        if level <= 0:
            continue
        slope = _log_slope(raw)
        if slope > SLOPE_CAP:
            slope = SLOPE_CAP
        elif slope < -SLOPE_CAP:
            slope = -SLOPE_CAP

        favorites = game["favorites"] / visits if visits > 0 else 0.0
        session = game["avg_session_min"]
        stay = 0.5 * (min(favorites / FAV_NORM, 1.5) + min(session / SESS_NORM, 1.5)) / 1.5

        rate = GROWTH_SCALE * slope + GROWTH_BASE + DRIFT_WEIGHT * drift
        rate *= 1.0 - STAY_SHRINK + STAY_SHRINK * stay

        total = _projected_total(level, rate)
        need = TARGET_VISITS - visits
        if need <= 0:
            continue
        ratio = total / need
        # How many days of real history the slope rests on: a slope from
        # fewer than MIN_HISTORY_DAYS active days is mostly noise, so those
        # games rank below games with a measured track record (they are
        # still listed, by ratio, when slots remain).
        active_days = sum(1 for v in game["daily_visits"] if v > 0)
        candidates.append((ratio, game["id"], active_days))

    candidates.sort(key=lambda item: (0 if item[2] >= MIN_HISTORY_DAYS else 1,
                                      -item[0], item[1]))
    picks = []
    for ratio, gid, _active_days in candidates:
        if ratio < MIN_RATIO:
            continue
        if len(picks) >= max_picks:
            break
        picks.append(gid)
    return picks


def main():
    names = sorted(name for name in os.listdir(INPUT_DIR) if name.endswith(".in"))
    if not names:
        return
    name = names[0]
    case_id = name[:-3]
    with open(os.path.join(INPUT_DIR, name), "r", encoding="utf-8") as handle:
        snapshot = json.load(handle)
    picks = forecast(snapshot)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, case_id + ".out")
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"ranked": picks}) + "\n")
    os.chmod(out_path, 0o644)


if __name__ == "__main__":
    main()
