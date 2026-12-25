"""Scraper for clubelo.com."""

import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd
from lxml import html
from lxml.etree import _Element
from unidecode import unidecode

from ._common import (
    BaseRequestsReader,
    _sanitize_filename,
    add_alt_team_names,
)
from ._config import DATA_DIR, NOCACHE, NOSTORE, TEAMNAME_REPLACEMENTS

CLUB_ELO_DATADIR = DATA_DIR / "ClubElo"
CLUB_ELO_URL = "https://clubelo.com"

# The club list truncates club names to this many characters.
_MAX_LISTED_NAME_LENGTH = 16


def _parse_ratings(tree: _Element) -> pd.DataFrame:
    """Parse the club list that clubelo.com includes on every page."""
    rows = []
    for table in tree.xpath("//div[@class='accordion-content']/table"):
        level = float("nan")
        for tr in table.xpath("./tr"):
            level_header = re.match(r"\s*Level (\d+)", tr.xpath("string(./td/i)"))
            if level_header:
                level = float(level_header.group(1))
                continue
            links = tr.xpath("./td/a[span[@class='Ast']]")
            if not links:
                continue
            rank = tr.xpath("string(./td/span/small)").strip()
            rows.append(
                {
                    "rank": float(rank) if rank else float("nan"),
                    "team": links[0].xpath("string(./span[@class='Ast'])").strip(),
                    "slug": links[0].get("href", "").lstrip("/"),
                    "country": tr.xpath("string(./td/a/img/@alt)"),
                    "level": level,
                    # provisional ratings are marked with a trailing "p"
                    "elo": float(tr.xpath("string(./td[@class='r'])").strip().rstrip("p")),
                }
            )
    return pd.DataFrame(rows, columns=["rank", "team", "slug", "country", "level", "elo"])


def _parse_history(tree: _Element) -> pd.DataFrame | None:
    """Parse the rating history from a club page.

    Returns None if the page is not a club page.
    """
    for script in tree.xpath("//script[contains(text(), 'vegaJson')]"):
        match = re.search(r"vegaJson\s*=\s*", script.text)
        if match is None:
            continue
        try:
            spec, _ = json.JSONDecoder().raw_decode(script.text, match.end())
        except json.JSONDecodeError:
            continue
        for records in spec.get("datasets", {}).values():
            if records and "Date" in records[0] and "Elo" in records[0]:
                return pd.DataFrame.from_records(records, columns=["Date", "Elo"])
    return None


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unidecode(name).lower())


class ClubElo(BaseRequestsReader):
    """Provides pd.DataFrames from data published on https://clubelo.com.

    Data will be downloaded as necessary and cached locally in
    ``~/soccerdata/data/ClubElo``.

    Since the source does not provide league names, this class will not filter
    by league. League names will be inserted from the other sources where
    available. Leagues that are only covered by clubelo.com will have NaN
    values.

    .. note::
        The CSV API at ``api.clubelo.com`` that this class used to rely on is
        no longer available. The data is now scraped from the website, which
        publishes less: ratings are rounded to whole numbers, club names in
        the list of all clubs are cut off at 16 characters, ratings by date
        only go back to early 2025 and a club's history to early 2023.

    Parameters
    ----------
    proxy : 'tor' or or dict or list(dict) or callable, optional
        Use a proxy to hide your IP address. Valid options are:
            - "tor": Uses the Tor network. Tor should be running in
              the background on port 9050.
            - str: The address of the proxy server to use.
            - list(str): A list of proxies to choose from. A different proxy will
              be selected from this list after failed requests, allowing rotating
              proxies.
            - callable: A function that returns a valid proxy. This function will
              be called after failed requests, allowing rotating proxies.
    no_cache : bool
        If True, will not use cached data.
    no_store : bool
        If True, will not store downloaded data.
    data_dir : Path
        Path to directory where data will be cached.
    """

    def __init__(
        self,
        proxy: str | list[str] | Callable[[], str] | None = None,
        no_cache: bool = NOCACHE,
        no_store: bool = NOSTORE,
        data_dir: Path = CLUB_ELO_DATADIR,
    ):
        """Initialize a new ClubElo reader."""
        super().__init__(proxy=proxy, no_cache=no_cache, no_store=no_store, data_dir=data_dir)

    def read_by_date(self, date: str | datetime | None = None) -> pd.DataFrame:
        """Retrieve ELO scores for all teams at specified date.

        Elo scores by date are only available from early 2025 onwards.
        Ratings are rounded to whole numbers and club names are cut off at 16
        characters. The ``slug`` column holds the club's identifier on
        clubelo.com, which :func:`~soccerdata.ClubElo.read_team_history` also
        accepts. The ``rank`` is only set for the clubs that clubelo.com
        ranks.

        Parameters
        ----------
        date : datetime object or string like 'YYYY-MM-DD'
            Date for which to retrieve ELO scores. If no date is specified,
            get today's scores.

        Raises
        ------
        TypeError
            If date is not a date string or datetime object.
        ValueError
            If data is an invalid date string or if no ELO scores are
            available for the given date.

        Returns
        -------
        pd.DataFrame
        """
        today = datetime.now(tz=timezone.utc)
        if not date:
            date = today
        elif isinstance(date, str):
            date = datetime.strptime(date, "%Y-%m-%d").astimezone(timezone.utc)

        if not isinstance(date, datetime):
            raise TypeError("'date' must be a datetime object or string like 'YYYY-MM-DD'")

        datestring = date.strftime("%Y-%m-%d")
        filepath = self.data_dir / f"{datestring}.html"
        # The latest ratings are on the front page. Past dates have their own page.
        is_past_date = datestring < today.strftime("%Y-%m-%d")
        url = f"{CLUB_ELO_URL}/{datestring}" if is_past_date else CLUB_ELO_URL

        with self.get(url, filepath) as data:
            tree = html.fromstring(data.read())

        # clubelo.com redirects to the front page if it has no page for a date
        if is_past_date and tree.xpath("string(//h1)").strip() != datestring:
            filepath.unlink(missing_ok=True)
            raise ValueError(f"No data found for date {datestring}")

        return (
            _parse_ratings(tree)
            .replace({"team": TEAMNAME_REPLACEMENTS})
            .assign(league=lambda x: x["country"] + "_" + x["level"].astype("Int64").astype(str))
            .pipe(self._translate_league)
            .sort_values("elo", ascending=False, kind="stable")
            .reset_index(drop=True)
            .set_index("team")
        )

    def read_team_history(self, team: str, max_age: int | timedelta | None = 1) -> pd.DataFrame:
        """Retrieve ELO history for one club.

        The history only goes back to early 2023. For the exact spelling of
        a club's name, check the result of
        :func:`~soccerdata.ClubElo.read_by_date` or `clubelo.com
        <https://clubelo.com/Ranking>`__. You can use the club's name, its
        ``slug`` or the alternative team names specified in
        `teamname_replacements.json`.

        Parameters
        ----------
        team : str
            The club's name.
        max_age : int for age in days, or timedelta object
            The max. age of locally cached file before re-download. To disable
            re-downloading, set to None.

        Raises
        ------
        TypeError
            If max_age is not an integer or timedelta object.
        ValueError
            If no ratings for the given team are available.

        Returns
        -------
        pd.DataFrame
        """
        teams_to_check = add_alt_team_names(team)
        teams_to_check = {re.sub(r"[\s']", "", unidecode(team)) for team in teams_to_check}

        clubs = None
        for _team in teams_to_check:
            # Keep digits and hyphens: ClubElo URLs use them (e.g. Metalist 1925).
            slug = re.sub(r"[^a-zA-Z0-9-]", "", _team)
            df, clubs = self._read_club_page(slug, _sanitize_filename(_team), max_age)
            if df is not None:
                return df

        # The name is not a club's URL. Look it up in the list of all clubs instead.
        if clubs is not None:
            names = {_normalize(_team) for _team in teams_to_check}
            names |= {
                _normalize(_team[:_MAX_LISTED_NAME_LENGTH]) for _team in add_alt_team_names(team)
            }
            is_match = clubs["team"].map(_normalize).isin(names) | clubs["slug"].map(
                _normalize
            ).isin(names)
            for slug in clubs.loc[is_match, "slug"]:
                df, _ = self._read_club_page(slug, _sanitize_filename(slug), max_age)
                if df is not None:
                    return df

        raise ValueError(f"No data found for team {team}")

    def _read_club_page(
        self, slug: str, filename: str, max_age: int | timedelta | None
    ) -> tuple[pd.DataFrame | None, pd.DataFrame]:
        """Retrieve a club's ELO history and the list of all clubs from the club's page.

        The ELO history is None if clubelo.com has no page for the given slug.
        """
        filepath = self.data_dir / f"{filename}.html"
        url = f"{CLUB_ELO_URL}/{quote(slug)}"
        with self.get(url, filepath, max_age) as data:
            tree = html.fromstring(data.read())

        clubs = _parse_ratings(tree)
        history = _parse_history(tree)
        if history is None:
            # clubelo.com redirects to the front page for a nonexistent club
            filepath.unlink(missing_ok=True)
            return None, clubs

        df = (
            history.rename(columns={"Date": "date", "Elo": "elo"})
            .assign(
                date=lambda x: pd.to_datetime(x["date"]),
                team=tree.xpath("string(//h1)").strip(),
            )
            .replace({"team": TEAMNAME_REPLACEMENTS})
            .set_index("date")
            .sort_index()[["team", "elo"]]
        )
        return df, clubs
