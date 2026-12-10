# Fantasy start/sit model

Everything runs through one script. Open Terminal and run:

    cd ~/Projects/startsit && bash startsit.sh

The first run sets itself up: it creates a Python environment, installs packages,
asks for your Sleeper username, and offers to save your Unsloth API key in the
macOS Keychain. After that, the same line gives you this week's START/SIT calls
for every team you have on Sleeper.

Prefer a website? Run this and open http://localhost:8787 in your browser:

    cd ~/Projects/startsit && bash startsit.sh web

Type a Sleeper username (no password: Sleeper's public data is read-only), pick a league, and press
Analyze lineup. It fills every slot from that roster, and suggests players nobody in the league has
rostered when they beat a starter. It runs only on this computer; press Ctrl+C in Terminal to stop it.
If Unsloth's Decision API isn't running, the site says so and uses gradient boosting alone.

Other commands (run them from ~/Projects/startsit):

    bash startsit.sh week 14     a specific week
    bash startsit.sh all         every fantasy-relevant player, not just yours
    bash startsit.sh cards       show the player cards without calling the model
    bash startsit.sh eval        accuracy on 300 held-out players from 2026 weeks 9+ (eval full: all 596)
    bash startsit.sh check       test the connection to Unsloth's Decision API
    bash startsit.sh rebuild     refresh the training data with the latest finished weeks
    bash startsit.sh setup       change Sleeper username or API key

Before running: open Unsloth Studio, unload any Chat model, and make sure
Settings > API > Decision API > Serve requests is on.

Which model answers: whichever one you last sent with Train > History > (run) > Use in Decision API.
After the overnight run, click that button on the new run; nothing to change here.

For your teams, each league's lineup slots (QB/RB/WR/TE/FLEX/SUPER_FLEX, from Sleeper) are filled
with your healthy players in order of the model's P(START); everyone else is SIT. With `all`, players
are ranked at each position and the top 12 QB/TE and top 24 RB/WR are called START.

Results are saved as startsit_<season>_wk<week>.csv. Best time to run: Saturday night
or Sunday morning, after Friday's injury reports; for Thursday games, before kickoff.

## The public website (for your league mates)

The public site runs on Vercel and has no model of its own. Your Mac scores every player, and the site just
reads those scores, so it is fast and free to host.

    cd ~/Projects/startsit && bash startsit.sh publish

That scores this week and next week (with your Unsloth model too, if it is serving) and redeploys the site.
Run it again whenever injury news changes; the site shows when its scores were made. The first time, run
`vercel login` once. To try the public version on this Mac: `bash web/hosted/build.sh`, then
`.venv/bin/python web/hosted/dev.py` and open http://localhost:8790.

## v4 cards: daily practice reports

The v4 card is the v3 card with a fuller injury line: the game status, whether the club's final report is out yet,
and every practice day so far ("Injury report (final): Questionable (hamstring); practice Wed DNP, Thu Limited, Fri Limited.").

1. Get the daily practice history into `raw_practice.parquet`. `python pull_practice.py practice_json/` converts
   saved NFL.com weekly reports (one JSON file per week) and needs no API key. There is no complete public
   day-by-day history for 2019-2025, so the real source will be Supabase's `practice_log` table, which every
   evening rebuild fills from 2026 week 14 on. Reading that table in `pull_practice.py` is not built yet; wait
   until it holds a few weeks before training v4.
2. `python retrain.py --data-only` rebuilds the data. With `raw_practice.parquet` present, `build.py` adds the v4 text
   and midweek training copies, and `export.py` writes `startsit_train_decision_v4.jsonl` and `startsit_eval_decision_v4.jsonl`.
3. `python retrain.py --now --format 4` fine-tunes on v4 cards and tests against the model in use; it switches
   `config.env` (MODEL and CARD_FORMAT=4) only if the new model tests at least as well. The nightly run stays on format 3.

The worker scores `state_v4` when CARD_FORMAT is 4, so the Supabase migration in `supabase/migrations/` has to be
applied and the cloud job running on main before switching.
