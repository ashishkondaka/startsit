"""Checks for the club-by-club injury merge. Run: python pipeline/test_injuries.py (no network, no nflreadpy needed)."""
import sys, types
from datetime import datetime
from zoneinfo import ZoneInfo

sys.modules.setdefault("nflreadpy", types.ModuleType("nflreadpy"))  # cards.py imports it; these checks never call it
import pandas as pd

import cards
import nflcom

ET = ZoneInfo("America/New_York")


def cand():
    return pd.DataFrame({
        "gsis_id": ["cin-higgins", "cin-chase", "min-jefferson", "chi-williams", "det-montgomery", "cin-ir"],
        "full_name": ["Tee Higgins", "Ja'Marr Chase", "Justin Jefferson", "Caleb Williams", "David Montgomery", "Hurt Guy"],
        "team": ["CIN", "CIN", "MIN", "CHI", "DET", "CIN"],
    })


live = pd.DataFrame({
    "gsis_id": ["cin-higgins", "chi-williams", "det-montgomery", "cin-ir", "min-jefferson"],
    "report_status": ["Questionable", "Questionable", "IR", "IR", "Questionable"],
    "report_primary_injury": ["Hamstring", "Ankle", "Knee", "Knee", "Hip"],
    "practice_status": [None, "Limited Participation in Practice", None, None, None],
})
official = pd.DataFrame({
    "gsis_id": ["cin-higgins", "min-jefferson"],
    "team": ["CIN", "MIN"],
    "report_status": [None, None],
    "report_primary_injury": [None, None],
    "practice_status": ["Limited Participation in Practice", "Full Participation in Practice"],
})
sources = {"CIN": "nfl.com", "MIN": "nfl.com"}


def by_id(df):
    return df.set_index("gsis_id")


def test_clubs_that_have_not_filed_use_sleeper():
    out = by_id(cards.merge_injuries(cand(), official, sources, live, final_teams=set()))
    assert out.loc["chi-williams", "report_status"] == "Questionable"   # the old bug: CHI got "not listed"
    assert out.loc["chi-williams", "injury_source"] == "sleeper"
    assert out.loc["det-montgomery", "report_status"] == "IR"            # so the Out/IR filter drops him


def test_midweek_takes_sleeper_designation_with_official_practice():
    out = by_id(cards.merge_injuries(cand(), official, sources, live, final_teams=set()))
    h = out.loc["cin-higgins"]
    assert h.report_status == "Questionable" and h.report_primary_injury == "Hamstring"
    assert h.practice_status == "Limited Participation in Practice"
    assert h.injury_source == "nfl.com+sleeper" and not h.injury_final
    assert out.loc["cin-chase", "report_status"] is None                 # not listed anywhere
    assert out.loc["cin-ir", "report_status"] == "IR"                   # reserve list never on the report


def test_final_report_wins_over_sleeper():
    out = by_id(cards.merge_injuries(cand(), official, sources, live, final_teams={"MIN", "CIN"}))
    assert out.loc["min-jefferson", "report_status"] is None             # cleared on the final report
    assert out.loc["min-jefferson", "injury_final"]
    assert out.loc["cin-ir", "report_status"] == "IR"                    # reserve lists still come from Sleeper
    assert out.loc["cin-higgins", "report_status"] is None


def test_final_report_cutoff():
    k = lambda s: pd.Timestamp(s, tz=ET)
    games = pd.DataFrame({"team": ["MIN", "CIN", "PIT"],
                          "kickoff": [k("2026-12-10 20:15"), k("2026-12-13 13:00"), k("2026-12-14 20:15")]})
    wed_5pm = datetime(2026, 12, 9, 17, 0, tzinfo=ET)
    fri_5pm = datetime(2026, 12, 11, 17, 0, tzinfo=ET)
    assert cards.final_report_teams(games, wed_5pm) == {"MIN"}           # Thursday game: final report Wednesday
    assert cards.final_report_teams(games, fri_5pm) == {"MIN", "CIN"}    # Sunday game: Friday; Monday game: Saturday


PAGE = """<div class="d3-o-section-sub-title"><span>Bengals</span></div><table><thead><tr><th>Player</th></tr></thead><tbody>
<tr><td scope="row"><a href="x"> Tee Higgins </a></td><td>WR</td><td>Hamstring</td><td>Limited Participation in Practice</td><td></td></tr>
<tr><td scope="row"><a href="x"> Ja&#39;Marr Chase </a></td><td>WR</td><td></td><td>Full Participation in Practice</td><td>Questionable</td></tr>
</tbody></table><div class="d3-o-section-sub-title"><span>Steelers</span></div><div>No Injuries Reported</div>"""


def test_nflcom_page():
    df = nflcom.parse(PAGE)
    assert list(df.team.unique()) == ["CIN"]                             # Steelers haven't filed: left to Sleeper
    assert df.iloc[0].practice_status == "Limited Participation in Practice" and df.iloc[0].report_status is None
    assert df.iloc[1].full_name == "Ja'Marr Chase" and df.iloc[1].report_status == "Questionable"


def test_practice_day():
    k = lambda s: pd.Timestamp(s, tz=ET)
    games = pd.DataFrame({"team": ["MIN", "CIN", "PIT"],
                          "kickoff": [k("2026-12-10 20:15"), k("2026-12-13 13:00"), k("2026-12-14 20:15")]})
    at = lambda s: datetime.fromisoformat(s).replace(tzinfo=ET)
    assert cards.practice_day(games, at("2026-12-09 18:30")) == {"MIN": "2026-12-09", "CIN": "2026-12-09"}
    assert cards.practice_day(games, at("2026-12-10 10:00")) == {"MIN": "2026-12-09", "CIN": "2026-12-09"}
    assert cards.practice_day(games, at("2026-12-11 18:30")) == {"CIN": "2026-12-11", "PIT": "2026-12-11"}
    assert cards.practice_day(games, at("2026-12-12 18:30")) == {"PIT": "2026-12-12"}   # no Saturday report for CIN


def test_nflcom_names():
    assert nflcom.name_key("Billy Bowman Jr.") == nflcom.name_key("Billy Bowman")
    assert nflcom.name_key("Amon-Ra St. Brown") == "amon ra st brown"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
