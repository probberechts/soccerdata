"""Tests for issue #702: SoFIFA women's leagues."""

import io
import json
from pathlib import Path

import pandas as pd
import pytest

from soccerdata import SoFIFA

# Hand-written stand-ins for SoFIFA responses (not scraped data).
LEAGUE_LISTS = {
    "https://sofifa.com/api/league": {
        "data": [{"childs": [{"id": 19, "value": "Bundesliga", "nationName": "Germany"}]}]
    },
    "https://sofifa.com/api/league?gender=1": {
        "data": [
            {"childs": []},
            {"childs": [{"id": 2216, "value": "Women's Super League", "nationName": "England"}]},
        ]
    },
}
TEAMS_HTML = (
    "<table><tbody><tr><td></td>"
    '<td><a href="/team/900001/test-fc/">Test FC</a></td>'
    "</tr></tbody></table>"
)


def _offline_sofifa(
    league: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[SoFIFA, list[tuple[str, str]]]:
    """Return a SoFIFA reader that serves synthetic pages, and the list of requests it makes."""
    leagues = {
        "ENG-Women Super League": "[England] Women's Super League",
        "GER-Bundesliga": "[Germany] Bundesliga",
    }
    versions = pd.DataFrame(
        {"fifa_edition": ["FIFA 23"], "update": ["Sep 1, 2022"]},
        index=pd.Index([230001], name="version_id"),
    )
    monkeypatch.setattr(SoFIFA, "_all_leagues", classmethod(lambda cls: leagues))
    monkeypatch.setattr(SoFIFA, "_init_webdriver", lambda self: None)
    monkeypatch.setattr(SoFIFA, "read_versions", lambda self, *_args, **_kwargs: versions)
    sofifa = SoFIFA(league, versions=[230001], data_dir=tmp_path, no_store=True)
    requested: list[tuple[str, str]] = []

    def fake_get(url: str, filepath: Path, *_args: object, **_kwargs: object) -> io.BytesIO:
        requested.append((url, filepath.name))
        page = json.dumps(LEAGUE_LISTS[url]) if "/api/" in url else TEAMS_HTML
        return io.BytesIO(page.encode("utf-8"))

    monkeypatch.setattr(sofifa, "get", fake_get)
    return sofifa, requested


def test_sofifa_read_leagues_includes_womens_leagues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It should find women's leagues, which SoFIFA only lists with gender=1."""
    sofifa, _ = _offline_sofifa("ENG-Women Super League", tmp_path, monkeypatch)
    leagues = sofifa.read_leagues()
    assert leagues.loc["ENG-Women Super League", "league_id"] == 2216


@pytest.mark.filterwarnings("ignore:Could not parse")  # the fake page has no rating columns
@pytest.mark.parametrize("method", ["read_teams", "read_team_ratings"])
def test_sofifa_requests_womens_teams_page_with_gender(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    """It should request the teams page of a women's league with gender=1."""
    sofifa, requested = _offline_sofifa("ENG-Women Super League", tmp_path, monkeypatch)
    teams = getattr(sofifa, method)()
    assert len(teams) == 1
    [url] = [url for url, _ in requested if "lg=2216" in url]
    assert "&gender=1" in url
    if method == "read_teams":
        assert url == "https://sofifa.com/teams?lg=2216&r=230001&set=true&gender=1"


def test_sofifa_mens_league_requests_are_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It should not fetch the women's league list or add gender=1 for a men's league."""
    sofifa, requested = _offline_sofifa("GER-Bundesliga", tmp_path, monkeypatch)
    sofifa.read_teams()
    assert requested == [
        ("https://sofifa.com/api/league", "leagues.json"),
        ("https://sofifa.com/teams?lg=19&r=230001&set=true", "teams_19_230001.html"),
    ]
