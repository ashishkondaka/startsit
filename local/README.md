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
