# Start/Sit — Product Requirements Document

Weekly lineup, start/sit and free-agent recommendations for Sleeper fantasy football leagues. Anyone types a
Sleeper username into the website and gets the highest projected lineup for each of their leagues, the moves
needed to get there, and free agents worth picking up. A fine-tuned model that runs on the owner's MacBook adds
a second opinion on every QB, RB, WR and TE.

- **Live site:** https://startsit-beta.vercel.app
- **Repo:** `ashishkondaka/startsit` (private)
- **Model versions, data and accuracy:** [MODELS.md](MODELS.md) (updates itself after every model test)
- **Status:** v1 in production for the 2026 season (week 14). Owner: Ashish Kondaka.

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
| Model ranked accuracy on held-out weeks | beat the "best recent average" baseline | 67.6% vs 63.3% (p = 0.02) |
| Model AUC on held-out weeks | ≥ 0.72 | 0.754 |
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

### 5.2 Weekly data refresh (cloud)
GitHub Actions rebuilds projections, player names and model cards daily, before every game window, and whenever
the card-building code changes; see §8.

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
            free agents, live state)                                  Qwen3.5-9B + LoRA "startsit-v2"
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
Three formats exist so every model is always tested and served on the card it was trained on: v1 (no
opportunity line), v2 (above), v3 (with outside opinions).
Injury lines use the official NFL report when nflverse has the week, otherwise Sleeper's live status.
Key teammates ruled Out/Doubtful are listed as team news.

## 8. Operations

### 8.1 Schedules
| What | When (ET) | Notes |
|---|---|---|
| Cloud job | daily 10:00; Thu/Sun/Mon 19:00 (night-game inactives); Fri 17:00; Sat 18:00; Sun 11:45 and 15:15 (inactives) | `.github/workflows/weekly.yml`; also on every push that changes `pipeline/` or the workflow, and "Run workflow" by hand with an optional week |
| Laptop check | every 15 minutes while the Mac is awake | `~/Library/LaunchAgents/com.startsit.worker.plist` → `worker/check.sh` |
| Laptop worker | when cards are pending and Unsloth answers, or ~2 h since the last run | `worker/worker.py`, started by the check |
| Website | on demand | Reads Sleeper live; Supabase data as of the last job/worker run |

### 8.2 Cloud job steps (`pipeline/weekly_job.py`)
1. Target week from Sleeper `state/nfl` (or `SEASON`/`WEEK` env).
2. Pull projections for QB/RB/WR/TE/K/DEF → `projections`.
3. Pull the player directory → `players` (names, injuries, `search_rank`).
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
| Held out | 596 | 2026 weeks 9–12 | 37.8% |

By position (train): QB 3,275 · RB 5,305 · WR 8,295 · TE 3,696. Only fully finished weeks get labels.

### 10.3 Training (`local/train_v2.sh`, `train_v2_decision.json`)
Unsloth Studio, Decision mode (`state` / `questions` / `gold`), base `unsloth/Qwen3.5-9B`, LoRA r=64 α=64 on all
attention and MLP projections, 1 epoch, lr 1e-4, batch 8 × grad-accum 2, 3% warmup, max length 4096, on a MacBook
Pro (MLX). Production asks for the run by its id (`MODEL=clef-ft:…startsit-v2…` in `config.env`); the alias
`default` points at whichever run was last sent with "Use in Decision API", which is easy to leave on an old run.

### 10.4 Results (held out, 596 players, 2026 weeks 9–12)
Every method makes the same number of START calls per position and week, so accuracy is a fair head-to-head.

| Method | Ranked accuracy | AUC | vs baseline (right / wrong where they differ) |
|---|---|---|---|
| Best recent average (baseline) | 63.3% | — | — |
| Fine-tuned v1 (first run) | 65.3% | 0.702 | 94 / 82, p = 0.37 |
| Gradient boosting (`gbm.py`) | 67.6% | 0.745 | 81 / 55, p = 0.03 |
| **Fine-tuned v2 (in production)** | **67.6%** | **0.754** | 74 / 48, p = 0.02 |
| Blend (v2 + gradient boosting) | 68.6% | 0.754 | 78 / 46, p < 0.01 |

Honest read: v1 was not distinguishable from the baseline. v2 and gradient boosting both beat it; v2 and the
blend are not distinguishable from each other on 596 players. A multi-season backtest of extra feature groups
(`backtest.py`, 8,799 players, 2023–2026) found none that clearly helps, so they stay off (`backtest_results.txt`).

### 10.5 Model v3: outside opinions
v3 is the same fine-tune on v3 cards: nflverse plus Sleeper and ESPN projections and the FantasyPros expert
consensus. `local/v3_report.py` shows what each source adds on the held-out weeks before a night is spent
training. First check, FantasyPros only, 440 players (2026 weeks 10-12): gradient boosting went from 68.2% to
68.6% accuracy and AUC 0.756 to 0.764, a gain within noise; Sleeper and ESPN had not been measured yet.
Run it with `bash retrain.sh now`. Results for every version land in [MODELS.md](MODELS.md).

Not done for v3: the local command-line tool (`live.py`) still builds v2 cards.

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

`RANKER` in `config.env` picks `blend`, `llm` or `gbm` for the local calls. `publish.py`, `web/hosted/` and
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
| Season is hard-coded (2026) in `local/pull.py`, `build.py`, `retrain.py` | Retraining stops making progress in a new season | Bump the season each August |
| Sleeper's public API is undocumented for projections | Could change without notice | Fetches fail soft; site shows what it has |

## 16. Roadmap

1. Use P(START) as a tie-breaker in the lineup when projections are within ~1 point.
2. Serve the blend (v2 + gradient boosting) in the worker, since it tested at least as well.
3. Per-position and season-to-date accuracy on the site (weekly grading and retraining are in place).
4. Waiver priority / FAAB hints for multi-week pickups (rest-of-season value).
5. Notifications when a starter is ruled Out.
6. Move model serving off the laptop (small GPU host) if league mates rely on it.

## 17. Repo layout

| Path | What it is |
|---|---|
| `web/` | Next.js site: `app/` pages, `lib/lineup.ts` (math), `lib/data.ts` (Sleeper + Supabase), `lib/board.ts`, `test/` |
| `MODELS.md` | Every model version: data, held-out accuracy and AUC (written by the cloud job) |
| `pipeline/` | Cloud job: `weekly_job.py`, `cards.py`, `cardtext.py`, `extra.py`, `market.py`, `models_md.py`, `grade.py`, `sleeper.py`, `db.py` |
| `worker/` | Laptop worker: `check.sh` (15-minute check), `worker.py`, `decision_api.py`, `install.sh` |
| `supabase/schema.sql` | Tables, policies, view, `track_user()` |
| `.github/workflows/weekly.yml` | Cloud schedule |
| `local/` | Training data builders, evaluation, gradient boosting, retraining loop, local CLI and website, training config |

Data files, models, `config.env` and build output stay on the Mac (see `.gitignore`).

## 18. Testing

- `cd web && npm test` — lineup, moves and pickups against a real week-14 league fixture.
- `cd pipeline && DRY_RUN=1 SEASON=2026 WEEK=14 python weekly_job.py` — builds cards without writing.
- `cd local && bash startsit.sh eval full && bash startsit.sh compare` — model accuracy on held-out weeks.
- After a deploy: open the site, enter a username, confirm the model status badge and the P(START) column.
