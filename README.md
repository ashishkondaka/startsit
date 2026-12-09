# Start/Sit

Weekly lineup and free-agent recommendations for Sleeper leagues, combining Sleeper's projections
(rescored with each league's own scoring) with a fine-tuned decision model that runs on a laptop.

```
GitHub Actions (Tue/Thu/Sat/Sun) ──► Supabase ◄── Vercel website (anyone enters a Sleeper username)
  projections + player cards          ▲   │
                                       │   ▼ pending cards
                          predictions  └── laptop worker ──► Unsloth Decision API (local model)
```

| Folder | What it is |
|---|---|
| `pipeline/` | Weekly cloud job: Sleeper projections, player names, model-ready cards (`weekly_job.py`) |
| `worker/` | Laptop worker: scores pending cards with the local model every 10 minutes (`install.sh`) |
| `web/` | Next.js site: best lineup, start/sit moves, pickups that raise the projected score |
| `supabase/schema.sql` | Tables, read-only public policies, `track_user()` |
| `training/` | Scripts that built the training data (`pull.py`, `build.py`, `export.py`) |

## How recommendations work
- **Lineup**: the highest projected lineup under the league's slot rules. Starters whose game already kicked off stay put.
- **Pickups**: a free agent is recommended only if adding him raises this week's best projected lineup. The drop
  suggestion is the replaced kicker or defense when streaming, otherwise the bench player Sleeper ranks lowest overall.
- **Model**: P(starter-level week) for QB/RB/WR/TE, shown next to each player as a confidence check. It doesn't
  change the lineup math.

## Setup
1. Supabase: run `supabase/schema.sql` in a new project.
2. GitHub secrets: `SUPABASE_URL`, `SUPABASE_SECRET_KEY`. Run the workflow once from the Actions tab.
3. Vercel: import the repo with root directory `web`, env vars `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`.
4. Mac: `cd worker && bash install.sh` (asks for the Supabase URL and secret key once; stores them in Keychain).

## Local checks
- `cd web && npm test`: lineup and pickup logic against a real Week 14 league fixture.
- `cd pipeline && DRY_RUN=1 SEASON=2026 WEEK=14 python weekly_job.py`: build cards without writing anything.
