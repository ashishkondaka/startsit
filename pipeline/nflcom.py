"""Official NFL injury report from NFL.com's weekly page (https://www.nfl.com/injuries/league/<season>/reg<week>).

The page shows every club that has filed this week: player, position, injury, latest practice status and
game status. It is updated the same afternoon a club files, while nflverse's injury file can lag by days.
Clubs that have not filed yet show "No Injuries Reported" and no table; they are left out here, so the
card builder falls back to Sleeper for them. Rows carry names, not gsis ids: cards.py matches them by
name and team.
"""
import re
import urllib.request
from html import unescape
from html.parser import HTMLParser

import pandas as pd

URL = "https://www.nfl.com/injuries/league/{season}/reg{week}"
TEAMS = {
    "Cardinals": "ARI", "Falcons": "ATL", "Ravens": "BAL", "Bills": "BUF", "Panthers": "CAR", "Bears": "CHI",
    "Bengals": "CIN", "Browns": "CLE", "Cowboys": "DAL", "Broncos": "DEN", "Lions": "DET", "Packers": "GB",
    "Texans": "HOU", "Colts": "IND", "Jaguars": "JAX", "Chiefs": "KC", "Raiders": "LV", "Chargers": "LAC",
    "Rams": "LA", "Dolphins": "MIA", "Vikings": "MIN", "Patriots": "NE", "Saints": "NO", "Giants": "NYG",
    "Jets": "NYJ", "Eagles": "PHI", "Steelers": "PIT", "49ers": "SF", "Seahawks": "SEA", "Buccaneers": "TB",
    "Titans": "TEN", "Commanders": "WAS",
}
COLS = ["player", "position", "injury", "practice", "game_status"]


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.team = [], None
        self._in_title = self._in_cell = False
        self._row, self._cell = None, []

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class") or ""
        if tag == "div" and "d3-o-section-sub-title" in cls:
            self._in_title = True
        elif tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._in_cell, self._cell = True, []

    def handle_endtag(self, tag):
        if tag == "div":
            self._in_title = False
        elif tag == "td" and self._in_cell:
            self._row.append(" ".join("".join(self._cell).split()))
            self._in_cell = False
        elif tag == "tr" and self._row:
            if len(self._row) == len(COLS) and self.team:
                self.rows.append(dict(zip(COLS, self._row), team=self.team))
            self._row = None

    def handle_data(self, data):
        if self._in_title and data.strip() in TEAMS:
            self.team = TEAMS[data.strip()]
        elif self._in_cell:
            self._cell.append(data)


def parse(html):
    """One row per listed player: team, full_name, position, report_status, report_primary_injury, practice_status."""
    p = _Page()
    p.feed(html)
    df = pd.DataFrame(p.rows, columns=COLS + ["team"])
    blank = lambda s: s.astype(object).where(s.str.strip().ne(""), None)
    df = df.assign(full_name=df.player.map(unescape), report_status=blank(df.game_status),
                   report_primary_injury=blank(df.injury), practice_status=blank(df.practice))
    return df[["team", "full_name", "position", "report_status", "report_primary_injury", "practice_status"]]


def fetch(season, week, timeout=60):
    req = urllib.request.Request(URL.format(season=season, week=week),
                                 headers={"User-Agent": "Mozilla/5.0 (startsit injury report reader)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def report(season, week):
    return parse(fetch(season, week))


_SUFFIX = re.compile(r"\b(jr|sr|ii|iii|iv|v)\b")


def name_key(name):
    """Lower-case name with punctuation and suffixes removed, for matching NFL.com names to nflverse rosters."""
    n = re.sub(r"[^a-z ]", "", unescape(str(name)).lower().replace("-", " "))
    return " ".join(_SUFFIX.sub("", n).split())
