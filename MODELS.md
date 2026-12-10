# Model versions: data and accuracy

Every start/sit model that has been trained, what data it learned from, and how it did on weeks it had never seen.
This file is written automatically from the `model_runs` table after each test (`local/retrain.py`); don't edit it by hand.

**How to read it.** Each test uses held-out weeks: weeks no model in that test was trained on. Every model starts
its top 12 QB/TE and top 24 RB/WR per week; *accuracy* is the share of those start/sit calls that were right, and
*AUC* is how well it orders players (0.5 is a coin flip, 1.0 is perfect). Compare models **within the same test**:
different tests use different weeks and players, so numbers across tests aren't comparable. With a few hundred
players per test, gaps under about 3 points of accuracy are within noise.

## Versions and their data

| Version | Learns from | Training cards | Trained through | Card |
|---|---|---|---|---|
| v1 | nflverse (stats, snaps, schedules and Vegas lines, injuries, rosters) | 19,357 | 2025 season | v1: form, usage, matchup, Vegas, injuries |
| v2 | nflverse (v1 inputs + expected points and red-zone work) | 20,571 | 2026 week 8 | v2: v1 + opportunity line |
| v3 | nflverse, ESPN, Sleeper, FantasyPros, Fantasy Footballers rankings | 20,727 | 2026 week 9 | v3: v2 + projections and expert consensus |

## Tests, newest first

### 2026 weeks 10-13: 573 players (tested 2026-12-10)

| Model | Accuracy | AUC | In use after this test | Note |
|---|---|---|---|---|
| v3 | 70.2% | 0.789 | yes | Same weeks 10-13 test: v2 (v2 cards) 67.0%/0.746, baseline 63.9%/0.687. vs v2: AUC +0.043 (95% CI +0.021 to +0.066); accuracy +3.1 pts (95% CI -0.2 to +6.5, McNemar p=0.069). v2 slightly ahead at QB. |

### 2026 weeks 9-12: 596 players (tested 2026-12-07)

| Model | Accuracy | AUC | In use after this test | Note |
|---|---|---|---|---|
| v2 | 67.6% | 0.754 |  |  |
| v1 | 65.3% | 0.702 |  | first run; measured on the v2 card (with an opportunity line it was not trained on), so slightly unfair to v1 |
| baseline | 63.3% |  |  | start the top 12/24 by last-4-game average |
