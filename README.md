# Start/Sit — Product Requirements Document

Weekly lineup, start/sit and free-agent recommendations for Sleeper fantasy football leagues. Anyone types a
Sleeper username into the website and gets the highest projected lineup for each of their leagues, the moves
needed to get there, and free agents worth picking up. A fine-tuned model that runs on the owner's MacBook adds
a second opinion on every QB, RB, WR and TE.

- **Live site:** https://startsit-beta.vercel.app
- **Repo:** `ashishkondaka/startsit` (public)
- **Model versions, data and accuracy:** [MODELS.md](MODELS.md) (updates itself after every model test)
- **Status:** v1 in production for the 2026 season (week 14). Owner: Ashish Kondaka.
- **Model in production:** fine-tuned **v3** since 2026-12-09 (replaced v2); see §10.5.

---

## 1. Problem

Every week a fantasy manager has to decide who starts, who sits and whether anyone on waivers beats a starter.
The information is spread across projections, injury reports, snap counts, matchups and Vegas lines, and
Sleeper's own projections are scored in generic PPR, not in each league's custom scoring. Checking the free-agent
pool against every lineup slot by hand is slow, so most managers skip it and leave points on the bench.

## 2. Users

| User | Need |
|---|---|
| The owner (primary) | Fast, trustworthy weekly calls for his own teams, and a place to run his own model |
| League mates | The same recommendations for their teams with nothing to install and no sign-in |

No accounts. Sleeper's public API is read-only, so a username is enough and the site can never change a roster.

## 3. Goals and non-goals

**Goals**
1. Show the best projected lineup for any Sleeper league, scored with that league's own scoring settings.
2. List the start/sit moves that turn the current lineup into the best one.
3. Recommend a free-agent pickup only when it raises this week's best projected lineup, with a sensible drop.
4. Attach the fine-tuned model's confidence (P(START)) to each skill player as a check on the projection.
5. Host the whole product for free; keep the GPU-heavy model on the owner's laptop.
6. Keep running when the laptop is asleep: projections and lineups never depend on the model being online.

**Non-goals (v1)**
- Making roster moves, trades or waiver claims (read-only by design).
- ESPN, Yahoo or other platforms.
- Trade analysis, rest-of-season rankings, dynasty values, DFS.
- Accounts, notifications, push alerts.
- Kicker and defense modeling beyond Sleeper projections.

## 4. Success metrics

| Metric | Target | Current |
|---|---|---|
| Lineup projection matches Sleeper's | within 0.5 pts on average | 0.1 pts mean, 1.09 max |
| Model ranked accuracy on held-out weeks | beat the "best recent average" baseline | v3: 70.2% vs 63.9% (p = 0.001), 2026 weeks 10–13 |
| Model AUC on held-out weeks | ≥ 0.72 | v3: 0.789 |
| Cards scored before kickoff | 100% | 293 / 293 for week 14 |
| Hosting cost | $0 | $0 (free tiers) |

## 5. Features

### 5.1 Username → leagues → board
1. **Home:** one field, "Sleeper username". Invalid or unknown names get a plain error.
2. **League list:** every NFL league for the current season. With a single league, the site goes straight to it.
3. **League board** (`/u/<username>/<leagueId>`):
   - **Scoreboard:** current projected points vs best possible, and the gain.
   - **Moves:** "Start X over Y" lines, each with the point difference.
   - **Lineup table:** every slot (QB, RB, WR, TE, FLEX, SUPER_FLEX, K, DEF…), player, opponent, injury tag,
     league-scored projection and the model's chance of a starter-level week ("Unlikely 33%", "Toss-up 47%",
     "Likely 54%"). Locked players (game started) are marked.
   - **Pickups:** up to 6 free agents whose addition raises the best lineup by at least 0.5 pts, with the drop
     suggestion, the gain, and a model note ("Model agrees" ≥ 0.50, "Model is skeptical" < 0.35).
   - **Bench / IR** list and **model status** (online if the laptop reported in the last 150 minutes).
   - **Injury safeguards:** players ruled Out (or on IR, PUP and similar lists) or Doubtful are never suggested
     as a starter or a pickup. A Questionable starter gets a highlighted tag ("Questionable, final report due
     Friday", or "Questionable on final report" once the club's last report is out) and a line in the moves
     summary, so the call is checked again before kickoff.

### 5.1b Matchup tab
`/u/<username>/<leagueId>/matchup` shows your head-to-head game for last week, this week and next week
(`web/lib/matchup.ts`), with the rest of the league's pairings underneath.
- **Last week:** Sleeper's final score and each side's starters with their points.
- **This week:** projected totals for the lineups as set in Sleeper, with points already scored counted once
  games start, plus a simulation.
- **Next week:** each side's best lineup from today's rosters, using Sleeper's projections for that week, plus a
  simulation. If the pairing hangs on a game still to be played, the page says who is waiting on each result.
- **Moves that help:** bench swaps and up to five free-agent adds (two per position at most) that raise your
  projection, each with the projected gain and what it does to your win chance.
- **Playoffs:** Sleeper leaves the weekly pairing empty until a round is under way and updates its bracket a day
  or two after a round is played. The tab reads the bracket (`web/lib/bracket.ts`), maps rounds to weeks from the
  league's playoff settings, and settles last round's games from that week's points; a pairing found that way is
  marked as pending Sleeper's official scores. Two-week rounds carry the first week's points in.

**Simulation** (`web/lib/simulate.ts`): the week is played 20,000 times. Each starter scores around his
projection with a spread fitted on 27,110 player-weeks (2021 to 2026 week 15) of Sleeper projections against
actual PPR points; the page reports the win chance and each team's bad, typical and good week (10th, 50th and
90th percentile). Quarterbacks land under their projection on average, the others close to it. Limits: players
are treated as independent, kicker and defense spreads are assumed (4.5 and 6.5 points), and the win chances
have not been checked against real matchup results.

### 5.2 Weekly data refresh (cloud)
GitHub Actions rebuilds projections, player names and model cards daily, every evening Monday to Saturday after
that day's injury and practice reports, before every game window, and whenever the card-building code changes;
see §8.

### 5.3 Laptop scoring (local)
A macOS LaunchAgent runs a light check every 15 minutes (`worker/check.sh`: one request to Supabase, one to
localhost). When new or changed cards are waiting and Unsloth is serving, it starts the worker, which scores them
through Unsloth Studio's Decision API and writes predictions to Supabase. It also runs the worker at least every
~2 hours to keep the site's status fresh. Nothing needs to be run by hand.

### 5.4 Weekly accuracy check
Once a week's results are final, the cloud job compares the model's calls with what happened and stores the
result. The league page shows the latest one: the model's share of correct start/sit calls next to Sleeper's
projections alone, on the same players.

### 5.5 Automatic retraining (local)
A nightly check on the Mac (`local/retrain.sh install`) refreshes the labeled data and gradient boosting after
every finished week, and fine-tunes a new model every 4 weeks. A new model replaces the current one only if it
tests at least as well on weeks neither has seen; see §10.6.

### 5.6 Local toolkit (owner only)
`local/startsit.sh` runs the same ideas entirely on the Mac: command-line START/SIT calls, a local website, model
evaluation, gradient-boosting retraining and comparison. See §11.

## 6. Architecture

```
                    ┌──────────────── GitHub Actions (daily + before each game window) ──────────────┐
 Sleeper API ──────►│ pipeline/weekly_job.py                                                           │
 nflverse ─────────►│  projections ─ players ─ model cards (form, usage, opportunity, matchup, Vegas,  │
                    │  injuries)                                                                      │
                    └───────────────────────────────┬────────────────────────────────────────────────┘
                                                    ▼ upsert (secret key)
                                         ┌────────────────────┐
     Browser ──► Vercel (Next.js) ──────►│      Supabase      │◄────── worker/worker.py (MacBook, every 2 h)
       │      server components,         │  Postgres + REST   │  pending_cards ▲   │ predictions
       │      publishable key, read-only │  RLS: public read  │                │   ▼
       └──► Sleeper API (league, roster, └────────────────────┘     Unsloth Studio Decision API (localhost:8888)
            free agents, live state)                                  Qwen3.5-9B + LoRA "startsit-v3"
```

**Why this split:** the model needs a GPU-class machine the owner already has, while everything users touch
needs to be up 24/7. Supabase is the hand-off point: the cloud writes cards, the laptop writes scores, the site
reads both. If the laptop is off, the site still works; the model column just goes stale or blank.

### 6.1 Components and tools

| Layer | Tool | Role |
|---|---|---|
| Website | Next.js 16.5 (App Router, server components), React 19.3, TypeScript | Pages, lineup/pickup math |
| Hosting | Vercel (Hobby), root directory `web` | Builds on every push to `main` |
| Database | Supabase (Postgres + PostgREST), project `ggmftxlpjlyjpswutnhp`, us-east-2, free org | Shared state |
| Scheduler | GitHub Actions cron + manual dispatch | Weekly data job |
| Data job | Python 3.12, nflreadpy, pandas, polars, pyarrow | Projections and cards |
| Model host | Unsloth Studio (Decision API) on MacBook Pro | Serves the fine-tuned model |
| Model | Qwen3.5-9B + LoRA (r=64), Decision mode | P(START) and tier score |
| Worker | Python standard library, launchd, macOS Keychain | Scores pending cards |
| Local extras | scikit-learn (gradient boosting), certifi | Baseline/blend ranker, evaluation |
| Data sources | Sleeper public API, nflverse | Projections, rosters, stats, injuries, schedules |

## 7. Data

### 7.1 Sources
| Source | Used for |
|---|---|
| Sleeper `api.sleeper.app/v1` | NFL state (season/week), users, leagues, rosters, league users, player directory |
| Sleeper `api.sleeper.com/projections/nfl/{season}/{week}` | Per-player projected stat lines |
| nflverse (nflreadpy) | Player stats, snap counts, ff_opportunity (expected points), play-by-play (red-zone work), weekly rosters, injuries, schedules and Vegas lines |

Added for model v3 (training: `local/pull_sources.py`; live cards: `pipeline/market.py`):

| Source | Used for | History |
|---|---|---|
| Sleeper projections (same API as above) | Projected PPR and positional rank on the card | 2019 on |
| ESPN fantasy API (`lm-api-reads.fantasy.espn.com`, unofficial) | Projected PPR and positional rank on the card | per season, one call |
| FantasyPros expert consensus (DynastyProcess archive via nflverse) | Average expert rank, best and worst | one snapshot a week since Oct 2020 |
| The Fantasy Footballers | No archive of their own exists; they are one of the experts inside the FantasyPros consensus | via FantasyPros |

Final projections can reflect late scratches, so a past card may know slightly more than a card built early in
the week. FantasyPros snapshots arrive Thursday or Friday; a snapshot taken after a player's game is not used.

### 7.2 Supabase schema (`supabase/schema.sql`)
| Table / object | Key | Contents |
|---|---|---|
| `tracked_users` | username | Usernames entered on the site (drives which rosters get cards). Not publicly readable. |
| `projections` | season, week, sleeper_id | Name, position, team, opponent, injury, raw `stats` jsonb, pts_ppr / half / std |
| `players` | sleeper_id | Name, position, team, injury status, Sleeper `search_rank` |
| `cards` | season, week, sleeper_id | gsis_id, kickoff, injury, model-ready `state` text, `state_hash` |
| `predictions` | season, week, sleeper_id (FK → cards) | `state_hash` scored, model, `p_start` (0–1), `tier` |
| `cards.state_v3` | | The v3 card text (with outside opinions); the worker sends it when `CARD_FORMAT=3` |
| `cards.state_v4`, `injury_source`, `injury_final` | | The v4 card text (v3 plus each practice day so far); where the injury line came from (`nfl.com`, `nflverse`, `sleeper`, or `+sleeper` when Sleeper filled a player the report missed); whether the club's final report for the game is out. Only the v4 model would read `state_v4`; v3 ignores it |
| `practice_log` | season, week, gsis_id, day | Each player's practice level (`FULL`, `LIMITED`, `DIDNOT`) for each report day, saved by every evening rebuild, because NFL.com's page only shows the newest day. This is the daily history v4 will train on |
| `model_runs` | id | One row per model per held-out test: data, accuracy, AUC, whether it's in use |
| `job_runs`, `worker_status` | | Audit of cloud runs; laptop heartbeat and last message |
| `week_grades` | season, week | Players graded, real starters, correct calls by the model and by projections |
| `graded_calls` | season, week, sleeper_id | Per player: P(START) and projection at grading time, real points and finish, each method's call |
| view `pending_cards` | | Cards with no prediction for their current `state_hash`, or scored by a model other than the worker's current one (security_invoker) |
| fn `track_user(username, user_id)` | | SECURITY DEFINER upsert; the only write anon can make |

RLS is on for every table; anon/authenticated get `select` on everything except `tracked_users`.

### 7.3 Player card (model input)
One plain-text card per player-week, identical in training and production (`pipeline/cardtext.py` =
`local/cardtext.py`):

```
Player: <name> (WR, CLE) | 2026 Week 14 | Scoring: PPR, 12-team league
Matchup: vs ATL (home). Team favored by 3.5; implied team total 19.5 (game total 35.5).
Opponent defense: allows 33.8 PPR/g to WRs, 8th-most of 32 teams (season to date).
Recent form: 14.8 PPR/g last 4 games (last game 17.4); season 10.7 PPR/g over 12 games.
Usage (last 3): 84% snaps, 6.3 targets/g, target share 19%, air-yards share 30%.
Opportunity (last 3): 10.4 expected PPR/g from usage; 0.7 red-zone plays/g (0.7 inside the 10).
Injury report: not listed.
```
The v3 card adds, before the injury line and only when the source has the player:
```
Projections: Sleeper 14.2 PPR (WR12 this week); ESPN 13.1 PPR (WR15 this week).
Expert consensus (FantasyPros): average rank 13.6 among WRs (best 9, worst 22).
```
The v4 card (built, not yet trained or in use) replaces the injury line with the game status, whether the club's
final report is out, and every practice day so far:
```
Injury report (final): Questionable (hamstring); practice Thu DNP, Fri Limited, Sat Limited.
```
Four formats exist so every model is always tested and served on the card it was trained on: v1 (no
opportunity line), v2 (above), v3 (with outside opinions, in production), v4 (with daily practice).

Injury lines are merged club by club (`pipeline/cards.py`, `pipeline/nflcom.py`): the official report from
NFL.com's weekly page first (it updates the afternoon a club files), then nflverse's injury file for clubs the page
doesn't have, then Sleeper's live status for clubs that haven't filed yet, or for a player the report missed. One
club's late filing never blanks out everyone else. Players ruled Out or on a reserve list get no card, and key
teammates ruled Out/Doubtful are listed as team news. `pipeline/test_injuries.py` covers the merge and runs before
every cloud job.

## 8. Operations

### 8.1 Schedules
| What | When (ET) | Notes |
|---|---|---|
| Cloud job | daily 10:00; Mon–Sat 18:30 (after each day's practice report); Sun/Mon/Thu 19:00 (night-game inactives); Sun 11:45 and 15:15 (inactives) | `.github/workflows/weekly.yml`; also on every push that changes `pipeline/` or the workflow, and "Run workflow" by hand with an optional week |
| Laptop check | every 15 minutes while the Mac is awake | `~/Library/LaunchAgents/com.startsit.worker.plist` → `worker/check.sh` |
| Laptop worker | when cards are pending and Unsloth answers, or ~2 h since the last run | `worker/worker.py`, started by the check |
| Website | on demand | Reads Sleeper live; Supabase data as of the last job/worker run |

### 8.2 Cloud job steps (`pipeline/weekly_job.py`)
1. Target week from Sleeper `state/nfl` (or `SEASON`/`WEEK` env).
2. Pull projections for QB/RB/WR/TE/K/DEF → `projections`.
3. Pull the player directory → `players` (names, injuries, `search_rank`).
3a. Read the official injury report (NFL.com page, then nflverse) and Sleeper's live statuses, merged club by club
   (§7.3). Save today's practice level for every listed player to `practice_log` once the day's report is out.
4. Choose card players: every rostered player in tracked users' leagues, plus the top projected
   QB 40 / RB 90 / WR 120 / TE 50 (likely pickups).
5. Build cards from nflverse → `cards`. A changed card gets a new `state_hash`, so it shows up in `pending_cards`.
6. Record the run in `job_runs`. `DRY_RUN=1` builds without writing.
7. Grade any finished week that has predictions and no grade yet (`pipeline/grade.py`). A week counts as finished
   when every game has a final score and nflverse has stats for every team. Truth: top 12 QB/TE, top 24 RB/WR
   in PPR. Each method calls START for its top 12/24 among the scored players, so the accuracies compare fairly.

Last verified run (week 14): 3,229 projections, 3,242 players, 293 cards.

### 8.3 Worker steps (`worker/check.sh` → `worker/worker.py`)
0. `check.sh` asks Supabase for one pending card with a future kickoff and pings `localhost:8888`. It starts
   `worker.py` only if both answer yes, or if the last run was over 110 minutes ago. Otherwise it exits.
1. Read secrets from Keychain (`startsit-supabase-url`, `startsit-supabase-secret`, `unsloth-decision-api`).
2. Fetch `pending_cards` whose kickoff is still ahead (`--include-started` to override).
3. Use the model named in `MODEL`, else `MODEL=` in `config.env` (the same setting `startsit.sh` uses, so the
   site and the command line agree), else `default`. Record it in `worker_status` first: changing the model makes
   every upcoming card pending again, so the switch rescores automatically.
4. Call `POST localhost:8888/v1/systemone` per card with the two training questions
   (`decision`: START/SIT; `tier`: score 0–2); upsert predictions in batches of 25.
5. Write a heartbeat to `worker_status`. Unsloth unreachable → heartbeat says so, exit 0.

Last verified pass: 293 cards in 62 s.

### 8.4 Weekly runbook (owner)
Hands-off: the cloud job and the laptop check run on their own. The only requirement is that the Mac is awake
with Unsloth Studio open and the Decision API serving (no Chat model loaded; 409 means one is). Cards built
while the Mac sleeps are scored within 15 minutes of it waking.
- Practice reports are picked up by the 18:30 rebuild each evening, so a Wednesday "limited" or a Friday
  "Questionable" shows on the cards that night without anything run by hand.
- Optional, for breaking news between runs: **Actions → weekly → Run workflow**; the laptop picks the new cards up
  on its next check.
- `bash install.sh run` scores immediately (including games already under way); `bash install.sh status` shows
  the LaunchAgent and the last log lines.

## 9. Recommendation logic (`web/lib/lineup.ts`)

- **League scoring:** projected points = Σ projected stat × the league's `scoring_settings`. Falls back to
  Sleeper's PPR / half / standard total by reception value when a stat line is missing.
- **Best lineup:** greedy fill, most restrictive slots first (QB, RB, WR, TE, K, DEF, then FLEX, SUPER_FLEX).
  Starters whose game has kicked off are locked in their slots.
- **Start/sit moves:** the difference between the current starters and the best lineup, paired by slot.
- **Pickups:** for each free agent (projected, not on any roster in the league), gain = best lineup with him
  − current best lineup. Keep gains ≥ 0.5, sort, show up to 6.
- **Drop suggestion:** for a K/DEF stream, the K/DEF being replaced. Otherwise the bench player with the worst
  Sleeper `search_rank`. If that player ranks higher overall than the pickup, the card says "Only a one-week gain".
- **Model role:** P(START) is shown beside players and on pickups ("Model agrees" / "Model is skeptical").
  It does not change the lineup math in v1.

## 10. Model

### 10.1 Task
Given a player card, predict whether the player finishes as a weekly starter at his position in a 12-team PPR
league: top 12 QB/TE, top 24 RB/WR (START), else SIT; plus a 0–2 tier score.

### 10.2 Data (`local/pull.py`, `pull_extra.py`, `build.py`, `export.py`)
| Split | Cards | Seasons | START share |
|---|---|---|---|
| Train (v2) | 20,571 | 2019–2025, 2026 weeks 1–8 | 36.5% |
| Held out (v2 test) | 596 | 2026 weeks 9–12 | 37.8% |
| Train (v3) | 20,727 | 2019–2025, 2026 weeks 1–9 | 36.5% |
| Held out (v3 test) | 573 | 2026 weeks 10–13 | 39.3% |

By position (v2 train): QB 3,275 · RB 5,305 · WR 8,295 · TE 3,696. By position (v3 train): QB 3,299 · RB 5,346 ·
WR 8,348 · TE 3,734. Only fully finished weeks get labels.

### 10.3 Training (`local/train_v2.sh`, `train_v2_decision.json`)
Unsloth Studio, Decision mode (`state` / `questions` / `gold`), base `unsloth/Qwen3.5-9B`, LoRA r=64 α=64 on all
attention and MLP projections, 1 epoch, lr 1e-4, batch 8 × grad-accum 2, 3% warmup, max length 4096, on a MacBook
Pro (MLX). Production asks for the run by its id (`MODEL=clef-ft:…startsit-v2…` in `config.env`); the alias
`default` points at whichever run was last sent with "Use in Decision API", which is easy to leave on an old run.

**v3 run** (`startsit-v3-2026w09-qwen35-9b`, started by `retrain.py` on 2026-12-09): same settings as v2 on the
20,727 v3 cards; 1,296 steps, about 6 h 54 min at ~18 s a step, peak memory 27.9 GB. Training loss went from about
0.77 (first 100 steps) to about 0.68; eval loss on the held-out cards fell from 0.786 (step 130) to 0.669 (step
1,170), with most of the gain before step 520. Unsloth saved it the same way as v2: LoRA merged into full
weights plus a `joint_head` decision head, about 19 GB. The weights are not in this repo (no Git LFS); configs and
per-step metrics for both versions are in [`local/models/`](local/models/).

### 10.4 Results of the v2 test (held out, 596 players, 2026 weeks 9–12)
Every method makes the same number of START calls per position and week, so accuracy is a fair head-to-head.

| Method | Ranked accuracy | AUC | vs baseline (right / wrong where they differ) |
|---|---|---|---|
| Best recent average (baseline) | 63.3% | — | — |
| Fine-tuned v1 (first run) | 65.3% | 0.702 | 94 / 82, p = 0.37 |
| Gradient boosting (`gbm.py`) | 67.6% | 0.745 | 81 / 55, p = 0.03 |
| **Fine-tuned v2 (in production at the time)** | **67.6%** | **0.754** | 74 / 48, p = 0.02 |
| Blend (v2 + gradient boosting) | 68.6% | 0.754 | 78 / 46, p < 0.01 |

Honest read: v1 was not distinguishable from the baseline. v2 and gradient boosting both beat it; v2 and the
blend are not distinguishable from each other on 596 players. A multi-season backtest of extra feature groups
(`backtest.py`, 8,799 players, 2023–2026) found none that clearly helps, so they stay off (`backtest_results.txt`).

### 10.5 Model v3 (in production since 2026-12-09)

**What changed.** v3 is the same fine-tune on v3 cards: everything v2 saw (nflverse stats, snaps, usage,
expected points, red-zone work, schedules and Vegas lines, injuries) plus three outside opinions on each card:
Sleeper's projection, ESPN's projection and the FantasyPros expert consensus rank (§7.1, §7.3). It was trained
through 2026 week 9, one week more than v2. On the 573 held-out cards, 554 have a Sleeper projection, 551 an ESPN
projection and 504 a FantasyPros rank; a line is left off when the source doesn't have the player.

**Test.** 573 players, 2026 weeks 10–13 (225 real STARTs), weeks neither v2 nor v3 trained on. Each model was
scored on the card it was trained on (v2 on v2-format cards for the same players), through the Decision API with
`eval_api.py`. Ranked accuracy: each method starts its top 12 QB/TE and top 24 RB/WR per week.

| Method | Ranked accuracy (95% CI) | AUC (95% CI) |
|---|---|---|
| Best recent average (baseline) | 63.9% (59.9–67.7) | 0.687 (0.643–0.731) |
| Fine-tuned v2 | 67.0% (63.2–70.7) | 0.746 (0.704–0.786) |
| Gradient boosting, nflverse features | 67.7% (63.7–71.6) | 0.744 (0.701–0.785) |
| **Fine-tuned v3 (in production)** | **70.2%** (66.3–73.8) | **0.789** (0.750–0.825) |
| Blend (v3 + gradient boosting above) | 69.1% (65.1–72.8) | 0.777 (0.737–0.814) |

**Is the gain over v2 more than noise?** Paired tests on the same 573 players (10,000 bootstrap resamples;
exact McNemar on the ranked calls):

| Comparison | Accuracy difference (95% CI) | Calls only one got right | McNemar p | AUC difference (95% CI) |
|---|---|---|---|---|
| v3 vs v2 | +3.1 pts (−0.2 to +6.5) | 53 vs 35 | 0.069 | +0.043 (+0.021 to +0.066) |
| v3 vs baseline | +6.3 pts (+2.6 to +9.9) | 79 vs 43 | 0.001 | +0.101 (+0.066 to +0.137) |
| v2 vs baseline | +3.1 pts (−0.5 to +6.8) | 69 vs 51 | 0.120 | +0.059 (+0.024 to +0.093) |

Honest read: v3 orders players better than v2, and that AUC gain is outside noise. The 3-point accuracy gain is
borderline on 573 cards (it narrowly misses p < 0.05), so treat it as likely, not proven. v3 was ahead of v2 in
each of the four weeks and at RB, WR and TE; v2 was slightly ahead at QB (68.8% vs 66.2% on 80 players). Averaging
v3 with the nflverse-only gradient boosting did not beat v3 alone. `v3_report.py` on the same weeks had gradient
boosting with the same outside sources at 71.2% and AUC 0.788, so the sources are probably what carries the
gain, not the fine-tune itself; that comparison has not had a paired test.

Caveats: v3 has one more training week than v2; the held-out file is also Unsloth's eval and calibration set, so
calibration figures are slightly optimistic (AUC and ranked accuracy are not affected).

Files: [`local/eval_wk10-13_2026-12-09/`](local/eval_wk10-13_2026-12-09/) has the per-player predictions for v2
and v3, both `eval_api.py` reports, and `significance.py` with its output. To rerun `significance.py`, run it from
`local/` on the Mac after `bash startsit.sh rebuild` (it also reads the held-out cards and gradient boosting's
predictions, which stay on the Mac).

**`CARD_FORMAT` (in `local/config.env`).** The worker sends each model the card it was trained on:
`CARD_FORMAT="3"` makes it send `cards.state_v3` (falling back to the v2 text when a card has none); without the
setting, or with `2`, it sends the v2 card. It must travel with `MODEL`: v3 needs `3`, v2 needs the line removed.
`retrain.py` sets both when a new model takes over. Current production settings:

```
MODEL="clef-ft:unsloth_Qwen3.5-9B__project-startsit-v3-2026w09-qwen35-9b_1796848714"
CARD_FORMAT="3"
```

To roll back to v2: set `MODEL` back to `clef-ft:unsloth_Qwen3.5-9B__project-startsit-v2-decision-qwen35-9b_1796615512`
and delete the `CARD_FORMAT` line. Nothing needs restarting: Unsloth serves whichever saved run a request names,
and the worker and scripts read `config.env` on every run. A change of model makes the worker rescore every
upcoming game on its next check.

**Open gap: the local tools don't build v3 cards.** `local/live.py` (the command line), `local/publish.py` and
`local/web/server.py` (the local website) build their own cards and never pull the Sleeper, ESPN or FantasyPros
data, so with `MODEL` set to v3 they send it cards without the two outside-opinion lines it was trained on.
v3 has not been measured on cards like that; the numbers above are for full v3 cards. The public site is not
affected: its cards come from `pipeline/market.py` and the worker. Until this is fixed, treat local command-line
and local-website calls as weaker than the tested model, or run them with `RANKER=gbm`.

### 10.6 Retraining loop (`local/retrain.py`, `retrain.sh`)
Labels come from real results only. Site traffic and the model's own predictions are never training data.

| When | What |
|---|---|
| Nightly 11pm (launchd) | Check whether a new week has finished. Usually nothing to do. |
| After each finished week | Pull nflverse, rebuild cards and labels with the latest 4 finished weeks held out, retrain gradient boosting |
| Every 4 weeks of new training data, on a Tue/Wed night, Mac on power | Fine-tune a new model in Unsloth on everything before the held-out weeks |
| After training | Score new and current model (and earlier versions, for MODELS.md) on the held-out weeks, each on its own card format. Switch `MODEL` in `config.env` only if the new one's AUC is not lower and its ranked accuracy is within a point; otherwise keep the current one |
| After a switch | The worker sees the new model name and rescores every upcoming game |

Why the test is fair: every model is trained only on data older than the held-out weeks of its day, so neither
the new nor the current model has seen the weeks they are compared on. The cost is that a model is always about
4 weeks behind on training data, under 1% of the set.

Safeguards: `worker/check.sh` pauses scoring while a run is in progress (`.training` file); any unexpected reply
from Unsloth stops the run and leaves the current model in place; everything is logged to `retrain.log` and
`retrain_state.json`. `bash retrain.sh now` forces a run, `bash retrain.sh test <model id>` tests a finished run.

Not yet proven end to end: the unattended fine-tuning step drives Unsloth Studio's training API, which has only
been exercised by hand (`train_v2.sh`). The first automatic run should be watched.

## 11. Local toolkit (`local/`)

Run from the folder on the Mac (it creates `.venv`, stores the Unsloth key in Keychain, settings in `config.env`):

| Command | Does |
|---|---|
| `bash startsit.sh` | This week's START/SIT calls for your Sleeper teams (`live.py`) |
| `bash startsit.sh web` | Local website at http://localhost:8787 (`web/server.py`) |
| `bash startsit.sh week 14` / `all` / `cards` | A given week / every relevant player / cards only |
| `bash startsit.sh eval` (`eval full`) | Accuracy and AUC on held-out players (`eval_api.py`) |
| `bash startsit.sh compare` | Gradient boosting vs Unsloth model vs blend (`compare.py`) |
| `bash startsit.sh rebuild` | Refresh data with finished weeks, retrain gradient boosting (`gbm.py`) |
| `bash startsit.sh check` / `key` / `setup` | Test the Decision API / save token / redo setup |
| `bash retrain.sh install` / `status` / `now` / `data` | Nightly retraining check (§10.6) |
| `bash train_v2.sh` | Start a v2 training run in Unsloth Studio by hand |
| `bash ask.sh "<card>"` | Score one card by hand |

`RANKER` in `config.env` picks `blend`, `llm` or `gbm` for the local calls; `MODEL` and `CARD_FORMAT` pick the
fine-tuned model and its card format (§10.5). `publish.py`, `web/hosted/` and
`deploy/` are the earlier static-scores site and a Docker variant, kept for reference; production is `web/`.

## 12. Setup from scratch

1. **Supabase:** create a project, run `supabase/schema.sql`.
2. **GitHub:** add secrets `SUPABASE_URL` and `SUPABASE_SECRET_KEY`; run the workflow once from Actions.
3. **Vercel:** import the repo, root directory `web`, framework Next.js, env vars `SUPABASE_URL` and
   `SUPABASE_PUBLISHABLE_KEY`.
4. **Mac:** install Unsloth Studio, train or import the model, click *Use in Decision API*, create an access token.
   Save the token with `cd local && bash startsit.sh key`, then `cd worker && bash install.sh` (asks once for the
   Supabase URL and secret key, stores them in Keychain, installs the LaunchAgent that checks every 15 minutes) and `bash install.sh run` for a
   first pass (it also scores players whose game already started).
5. Open the site, enter a Sleeper username.

## 13. Security and privacy

- Read-only everywhere a user can reach: the site uses Sleeper's public API and Supabase's publishable key.
- RLS on all tables; the only anonymous write is `track_user()`, which validates the username format.
- The secret Supabase key lives only in GitHub Actions secrets and the Mac Keychain, never in the repo or Vercel.
- Unsloth is bound to localhost; the worker reaches out to Supabase, nothing reaches in.
- Stored per user: Sleeper username and user id, and when they were last seen. No passwords, emails or tokens.

## 14. Costs

Vercel Hobby, Supabase free tier, GitHub Actions free minutes (~14 runs × ~2 min a week, well under the 2,000 free minutes a month): $0. The model runs on
hardware the owner already has. Supabase free projects pause after a week without traffic; the cron keeps it busy
in season.

## 15. Known limitations and risks

| Limitation | Impact | Mitigation |
|---|---|---|
| Model depends on the laptop being awake with Unsloth serving | Model column goes stale | 15-minute check catches up on wake; status badge on site; lineups never depend on it |
| Data refresh is scheduled, not live | News between runs can lag by a few hours | Runs before every game window; "Run workflow" by hand |
| Projections are Sleeper's | We inherit their misses | Model column as a second opinion |
| Greedy lineup fill | Could miss an optimum with exotic slot rules | Fine for standard/superflex; tests cover a real league |
| Model scores QB/RB/WR/TE only | No K/DEF confidence | Projections drive K/DEF streaming |
| ~600 held-out players | Small gaps between methods are noise | Weekly grading on the site; rolling 4-week held-out test |
| No complete public day-by-day practice history for 2019–2025 (NFL.com's past-week pages and nflverse keep only the last practice of each week) | v4 can't be trained on past seasons' daily practice | `practice_log` collects it from 2026 week 14 on; retrain v4 once a few weeks have built up |
| Local CLI, `publish.py` and the local website don't build v3 cards | v3 gets cards without projection and consensus lines there; accuracy unmeasured | Public site unaffected; fix is roadmap item 1 |
| Model weights (~19 GB a version) exist only on the Mac | A lost disk means retraining (about 7 hours a version) | Data builders, configs and training settings are in the repo |
| Season is hard-coded (2026) in `local/pull.py`, `build.py`, `retrain.py` | Retraining stops making progress in a new season | Bump the season each August |
| Sleeper's public API is undocumented for projections | Could change without notice | Fetches fail soft; site shows what it has |

## 16. Roadmap

1. Build v3 cards in `local/live.py`, `publish.py` and `web/server.py` (pull Sleeper, ESPN and FantasyPros as
   `pipeline/market.py` does), then measure v3 on them.
2. Train v4 (daily practice on the card) once `practice_log` holds a few weeks of evening rebuilds: teach
   `local/pull_practice.py` to read `practice_log` from Supabase, then `retrain.py --now --format 4`. v3 stays in
   production until v4 tests at least as well (§10.6).
3. Use P(START) as a tie-breaker in the lineup when projections are within ~1 point.
4. Retest a blend for the worker with gradient boosting that uses the outside sources; the v3 + nflverse-only
   blend did not beat v3 alone (§10.5).
5. Per-position and season-to-date accuracy on the site (weekly grading and retraining are in place).
6. Waiver priority / FAAB hints for multi-week pickups (rest-of-season value).
7. Notifications when a starter is ruled Out.
8. Move model serving off the laptop (small GPU host) if league mates rely on it.

## 17. Repo layout

| Path | What it is |
|---|---|
| `web/` | Next.js site: `app/` pages (lineup, free agents, matchup), `lib/lineup.ts` (math), `lib/simulate.ts` (matchup simulation), `lib/matchup.ts`, `lib/data.ts` (Sleeper + Supabase), `lib/board.ts`, `test/` |
| `MODELS.md` | Every model version: data, held-out accuracy and AUC (written by the cloud job) |
| `pipeline/` | Cloud job: `weekly_job.py`, `cards.py`, `nflcom.py` (NFL.com injury page), `cardtext.py`, `extra.py`, `market.py`, `models_md.py`, `grade.py`, `sleeper.py`, `db.py`, `test_injuries.py` |
| `worker/` | Laptop worker: `check.sh` (15-minute check), `worker.py`, `decision_api.py`, `install.sh` |
| `supabase/schema.sql` | Tables, policies, view, `track_user()` |
| `supabase/migrations/` | Changes applied to the live database since the first schema (2026-12-10: injury columns, `practice_log`) |
| `.github/workflows/weekly.yml` | Cloud schedule |
| `local/` | Training data builders, evaluation, gradient boosting, retraining loop, local CLI and website, training config |
| `local/models/` | Per version (v2, v3): Unsloth decision config, head config, per-step training metrics, training settings. No weights |
| `local/eval_wk10-13_2026-12-09/` | v3 vs v2 vs baseline on 2026 weeks 10–13: predictions, reports, significance tests |

Data files, model weights (about 19 GB a version; the repo does not use Git LFS), `config.env` and build output
stay on the Mac (see `.gitignore`).

## 18. Testing

- `cd web && npm test` — lineup, moves and pickups against a real week-14 league fixture.
- `cd pipeline && python test_injuries.py` — the club-by-club injury merge and practice lines (also run by the cloud job).
- `cd pipeline && DRY_RUN=1 SEASON=2026 WEEK=14 python weekly_job.py` — builds cards without writing.
- `cd local && bash startsit.sh eval full && bash startsit.sh compare` — model accuracy on held-out weeks.
- After a deploy: open the site, enter a username, confirm the model status badge and the P(START) column.
