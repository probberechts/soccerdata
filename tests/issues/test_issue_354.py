"""Regression tests for missing FBref match report cells (#354)."""

from io import BytesIO

import pandas as pd
import pytest

from soccerdata import FBref


@pytest.fixture
def fbref(monkeypatch: pytest.MonkeyPatch) -> FBref:
    monkeypatch.setattr(FBref, "_init_webdriver", lambda self: None)
    return FBref("GER-Bundesliga", "21-22", no_store=True)


def test_team_match_reports_stay_aligned(fbref: FBref, monkeypatch: pytest.MonkeyPatch) -> None:
    teams = pd.DataFrame(
        {"url": ["/en/squads/1234/2021-2022/Team-Stats"]},
        index=pd.MultiIndex.from_tuples([("GER-Bundesliga", "2122", "Team")]),
    )
    page = b"""
    <table id="matchlogs_for">
      <thead><tr><th>Date</th><th>Time</th><th>Comp</th><th>Venue</th>
                 <th>Opponent</th><th>Match Report</th></tr></thead>
      <tbody>
        <tr><th>2021-08-14</th><td data-stat="start_time" csk="15:30">15:30</td>
            <td>Fu&szlig;ball-Bundesliga</td><td>Home</td><td>A</td>
            <td data-stat="match_report"><a href="/en/matches/one">Match Report</a></td></tr>
        <tr><th>2021-08-21</th><td data-stat="start_time" csk="15:30">15:30</td>
            <td>Fu&szlig;ball-Bundesliga</td><td>Away</td><td>B</td></tr>
        <tr><th>2021-08-28</th><td data-stat="start_time" csk="15:30">15:30</td>
            <td>Fu&szlig;ball-Bundesliga</td><td>Home</td><td>C</td>
            <td data-stat="match_report"><a href="/en/matches/three">Match Report</a></td></tr>
      </tbody>
    </table>
    """
    monkeypatch.setattr(fbref, "read_team_season_stats", lambda: teams)
    monkeypatch.setattr(fbref, "get", lambda *args, **kwargs: BytesIO(page))

    matches = fbref.read_team_match_stats(team="Team")

    assert matches["opponent"].tolist() == ["A", "B", "C"]
    reports = matches["match_report"]
    assert reports.iloc[0] == "/en/matches/one"
    assert pd.isna(reports.iloc[1])
    assert reports.iloc[2] == "/en/matches/three"


def test_schedule_match_reports_stay_aligned(
    fbref: FBref, monkeypatch: pytest.MonkeyPatch
) -> None:
    seasons = pd.DataFrame(
        {"url": ["/league"]}, index=pd.MultiIndex.from_tuples([("GER-Bundesliga", "2122")])
    )
    fixtures = b"""
        <table id="sched">
          <thead><tr><th>Date</th><th>Home</th><th>Away</th><th>Match Report</th></tr></thead>
          <tbody>
            <tr><th>2021-08-14</th><td>A</td><td>B</td></tr>
            <tr class="spacer"><td colspan="4"></td></tr>
            <tr><th>2021-08-21</th><td>C</td><td>D</td>
                <td data-stat="match_report"><a href="/en/matches/two">Match Report</a></td></tr>
            <tr><th>2021-08-28</th><td>E</td><td>F</td>
                <td data-stat="match_report"><a href="/preview">Match Preview</a></td></tr>
          </tbody>
        </table>
        """
    pages = iter([b'<a href="/fixtures">Scores &amp; Fixtures</a>', fixtures])
    monkeypatch.setattr(fbref, "read_seasons", lambda **kwargs: seasons)
    monkeypatch.setattr(fbref, "get", lambda *args, **kwargs: BytesIO(next(pages)))

    schedule = fbref.read_schedule()

    assert schedule["match_report"].isna().tolist() == [True, False, True]
    assert schedule["match_report"].iloc[1] == "/en/matches/two"
    assert schedule["game_id"].dropna().tolist() == ["two"]
