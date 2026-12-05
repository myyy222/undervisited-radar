# Undervisited Radar

An offline Roblox breakout forecaster in pure-stdlib Python. It reads one
snapshot of game records and writes a ranked list of the under-25,000-visit
games it expects to pass 100,000 visits within the next 30 days.

## How it works

- **Platform drift.** The median log-linear growth slope across established
  games (released at least 14 days ago) reveals the week type: viral weeks
  drift up (~+0.03/day), normal weeks are flat (~0), quiet weeks drift
  down (~-0.006), dead weeks fall faster (~-0.02). The drift classifies
  the week — which sets how many games to list and gates dead weeks to an
  empty list — and shifts every game's projected growth.
- **Per-game forecast.** Daily counts are despiked (winsorized at 3x the
  median positive day) for the recent level, the median of the last 5
  despiked days; growth is a robust Theil-Sen slope of the raw log
  counts (despiking first would truncate real explosive breakouts). Projected 30-day visits are compared with the visits still
  needed to reach 100,000; games rank by projected / needed.
- **Staying power.** The favorites/visits share and average session
  length shrink projected growth toward flat when they are weak, so
  one-day spikes that fade are discounted.
- **Short history.** A growth slope estimated from fewer than 5 active
  days is mostly noise, so those games rank below games with a measured
  track record; they are still listed, by projected ratio, when slots
  remain.
- **List length** adapts to the inferred week type (quiet 4, normal 7,
  viral 10) and only games projected to reach at least 65% of what they
  need are listed, because extra picks dilute the score.

## Run locally

```sh
mkdir -p /input /output
cp <snapshot>.in /input/<id>.in
python3 -P -s main.py
cat /output/<id>.out
```

The program takes no arguments, reads the single `*.in` file in `/input`,
writes `/output/<id>.out` (mode 0644), uses no network, and is
deterministic: two runs produce identical bytes. It runs in about 0.1 s
per snapshot (cap: 2 s).

## Practice results

Scored with the competition kit's checker on the 12 public practice
snapshots plus the worked example: 13/13 pass at bar 0.4 (example 1.0;
practice scores 0.51–1.0, dead weeks correctly answered with empty
lists).
