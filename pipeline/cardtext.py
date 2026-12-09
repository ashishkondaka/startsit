"""Shared player-card text so training and live cards match exactly."""
import pandas as pd

def f(x, d=1, pct=False):
    if pd.isna(x):
        return "n/a"
    x = round(float(x), 6)  # drop float noise so 14.65 rounds the same way in training and live
    return f"{x*100:.0f}%" if pct else f"{x:.{d}f}"

def ordinal(n):
    n = int(n); return f"{n}{'th' if 11 <= n % 100 <= 13 else {1:'st',2:'nd',3:'rd'}.get(n % 10, 'th')}"

def market_lines(x):
    """Outside opinions (v3 cards): Sleeper and ESPN projections, FantasyPros expert consensus. Only what exists."""
    pos, out, proj = x.position, [], []
    for name, pts, rank in (("Sleeper", getattr(x, "slp_proj", None), getattr(x, "slp_rank", None)),
                            ("ESPN", getattr(x, "espn_proj", None), getattr(x, "espn_rank", None))):
        if pts is not None and pd.notna(pts) and pd.notna(rank):
            proj.append(f"{name} {f(pts)} PPR ({pos}{int(rank)} this week)")
    if proj:
        out.append("Projections: " + "; ".join(proj) + ".")
    ecr = getattr(x, "ecr", None)
    if ecr is not None and pd.notna(ecr):
        line = f"Expert consensus (FantasyPros): average rank {f(ecr)} among {pos}s"
        best, worst = getattr(x, "ecr_best", None), getattr(x, "ecr_worst", None)
        if pd.notna(best) and pd.notna(worst):
            line += f" (best {int(best)}, worst {int(worst)})"
        out.append(line + ".")
    return out


def make_text(x, market=True, opportunity=True):
    """market=False gives the v2 card (no outside opinions), whatever columns the row has.
    opportunity=False also drops the opportunity line: the v1 card."""
    pos = x.position
    lines = [f"Player: {x.full_name} ({pos}, {x.team}) | {x.season} Week {x.week} | Scoring: PPR, 12-team league"]
    loc = "home" if x.is_home else "away"
    m = f"Matchup: {'vs' if x.is_home else '@'} {x.opp} ({loc})."
    if pd.notna(x.team_spread):
        m += (f" Team favored by {abs(x.team_spread):.1f}" if x.team_spread > 0 else
              f" Team underdog by {abs(x.team_spread):.1f}" if x.team_spread < 0 else " Pick'em")
        m += f"; implied team total {x.implied:.1f} (game total {x.total_line:.1f})."
    lines.append(m)
    if pd.notna(x.dvp_rank):
        lines.append(f"Opponent defense: allows {x.allowed_std:.1f} PPR/g to {pos}s, {ordinal(x.dvp_rank)}-most of {int(x.n_def)} teams (season to date).")
    else:
        lines.append("Opponent defense: no season-to-date data yet.")
    if pd.notna(x.l4_ppg):
        form = f"Recent form: {f(x.l4_ppg)} PPR/g last 4 games (last game {f(x.last_ppr)}); season {f(x.szn_ppg)} PPR/g over {int(x.games_prior)} game{'s' if x.games_prior != 1 else ''}"
        if x.weeks_since_game and x.weeks_since_game > 1:
            form += f"; returning after missing {int(x.weeks_since_game) - 1} game(s)"
    else:
        form = "Recent form: no games yet this season"
    if pd.notna(x.prev_szn_ppg):
        form += f"; {x.season - 1}: {f(x.prev_szn_ppg)} PPR/g"
    lines.append(form + ".")
    if pd.notna(x.l4_ppg):
        if pos == "QB":
            u = f"Usage (last 3): {f(x.l3_attempts)} pass att/g, {f(x.l3_passing_yards,0)} pass yds/g, {f(x.l3_carries)} rush att/g, {f(x.l3_rushing_yards,0)} rush yds/g."
        elif pos == "RB":
            u = f"Usage (last 3): {f(x.l3_offense_pct, pct=True)} snaps, {f(x.l3_carries)} carries/g, {f(x.l3_targets)} targets/g, {f(x.l3_rushing_yards,0)} rush yds/g."
        else:
            u = (f"Usage (last 3): {f(x.l3_offense_pct, pct=True)} snaps, {f(x.l3_targets)} targets/g, "
                 f"target share {f(x.l3_target_share, pct=True)}, air-yards share {f(x.l3_air_yards_share, pct=True)}.")
        lines.append(u)
        # expected points from usage, and red-zone work (targets + carries + pass attempts inside the 20 / 10)
        if opportunity:
            lines.append(f"Opportunity (last 3): {f(x.l3_xfp)} expected PPR/g from usage; "
                         f"{f(x.l3_rz_opps)} red-zone plays/g ({f(x.l3_i10_opps)} inside the 10).")
    if market:
        lines += market_lines(x)
    if isinstance(x.report_status, str):
        inj_txt = f"Injury report: {x.report_status}"
        if isinstance(x.report_primary_injury, str): inj_txt += f" ({x.report_primary_injury.lower()})"
        if isinstance(x.practice_status, str) and x.practice_status.strip():
            inj_txt += f"; practice: {x.practice_status.replace(' in Practice','').replace(' In Practice','')}"
        lines.append(inj_txt + ".")
    elif isinstance(x.practice_status, str) and x.practice_status.strip():
        lines.append(f"Injury report: no game status; practice: {x.practice_status.replace(' in Practice','')}.")
    else:
        lines.append("Injury report: not listed.")
    if isinstance(x.team_news, str) and x.team_news:
        lines.append(f"Team news: teammates ruled out or doubtful: {x.team_news}.")
    lines.append(f"Decision: start or sit this {pos} this week?")
    return "\n".join(lines)

