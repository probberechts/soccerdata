"""Unittests for class soccerdata.ClubElo."""

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from soccerdata import ClubElo


class TestReadByDate:
    """Tests for ClubElo.read_by_date"""

    def _check_dataframe(self, df: pd.DataFrame) -> None:
        """Check if the dataframe has the expected structure."""
        assert isinstance(df, pd.DataFrame)
        assert not df.empty
        assert df.index.name == "team"
        assert set(df.columns) == {"rank", "slug", "country", "level", "elo", "league"}
        assert pd.api.types.is_numeric_dtype(df["elo"])
        assert pd.api.types.is_numeric_dtype(df["rank"])
        assert pd.api.types.is_numeric_dtype(df["level"])
        assert df["elo"].is_monotonic_decreasing
        assert "ENG-Premier League" in set(df["league"])

    @pytest.mark.fails_gha
    def test_default(self, elo: ClubElo) -> None:
        """It should return a dataframe with the latest ELO ratings if no date is given."""
        df = elo.read_by_date()
        self._check_dataframe(df)

    def test_string_date(self, elo: ClubElo) -> None:
        """It should accept a date string in 'YYYY-MM-DD' format."""
        df = elo.read_by_date("2025-12-06")
        self._check_dataframe(df)
        assert df.index[0] == "Arsenal"

        with pytest.raises(ValueError, match="time data '2017' does not match format '%Y-%m-%d'"):
            _ = elo.read_by_date("2017")

    def test_datetime_date(self, elo: ClubElo) -> None:
        """It should accept a datetime object."""
        df = elo.read_by_date(datetime(2025, 12, 6, tzinfo=timezone.utc))
        self._check_dataframe(df)

    def test_raises_when_date_not_available(self, elo: ClubElo) -> None:
        """It should raise an error if ClubElo has no ratings for the date."""
        with pytest.raises(ValueError, match="No data found for date 2017-04-01"):
            _ = elo.read_by_date("2017-04-01")
        assert not (elo.data_dir / "2017-04-01.html").exists()

    def test_raises_on_bad_params(self, elo: ClubElo) -> None:
        """It should raise an error if the parameters are invalid."""
        with pytest.raises(
            TypeError, match="'date' must be a datetime object or string like 'YYYY-MM-DD'"
        ):
            elo.read_by_date(1 / 4)  # type: ignore


class TestReadTeamHistory:
    """Tests for ClubElo.read_team_history"""

    def _check_dataframe(self, df: pd.DataFrame) -> None:
        """Check if the dataframe has the expected structure."""
        assert isinstance(df, pd.DataFrame)
        assert not df.empty
        assert df.index.name == "date"
        assert pd.api.types.is_datetime64_any_dtype(df.index)
        assert df.index.is_monotonic_increasing
        assert set(df.columns) == {"team", "elo"}
        assert pd.api.types.is_numeric_dtype(df["elo"])

    def test_with_valid_team(self, elo: ClubElo) -> None:
        """It should return a dataframe with the ELO history for the specified club."""
        df = elo.read_team_history("Feyenoord", max_age=None)
        self._check_dataframe(df)

    def test_with_teamname_replacements(self, elo: ClubElo) -> None:
        """It should use the replacement names from teamname_replacements.json."""
        # ClubElo uses "Man City" as the team name
        df_original = elo.read_team_history("Man City", max_age=None)
        df_replacement = elo.read_team_history("Manchester City", max_age=None)
        assert df_original.equals(df_replacement)

    def test_raises_when_team_not_found(self, elo: ClubElo) -> None:
        """It should raise an error if the team is not found."""
        with pytest.raises(ValueError, match="No data found for team FC Knudde"):
            _ = elo.read_team_history("FC Knudde", max_age=None)

    def test_handles_special_characters_in_team_names(self, elo: ClubElo) -> None:
        """It should be able to deal with special characters in team names."""
        df = elo.read_team_history("Brighton & Hove Albion", max_age=None)
        self._check_dataframe(df)
        with pytest.raises(ValueError, match="No data found for team Team & City"):
            _ = elo.read_team_history("Team & City", max_age=None)

    def test_with_hyphenated_team_name(self, elo: ClubElo) -> None:
        """It should find teams with a hyphenated name (e.g. Saint-Etienne)."""
        df = elo.read_team_history("Saint-Etienne", max_age=None)
        self._check_dataframe(df)
        assert (df["team"] == "Saint-Étienne").all()

    def test_with_listed_team_name(self, elo: ClubElo) -> None:
        """It should find teams whose listed name differs from their URL."""
        df_name = elo.read_team_history("Bayern München", max_age=None)
        self._check_dataframe(df_name)
        df_slug = elo.read_team_history("Bayern", max_age=None)
        assert df_name.equals(df_slug)

    def test_with_numeric_team_name(self, elo: ClubElo) -> None:
        """It should keep digits so 'Metalist 1925' isn't confused with the older 'Metalist'."""
        df = elo.read_team_history("Metalist 1925", max_age=None)
        self._check_dataframe(df)
        assert (df["team"] == "Metalist 1925").all()

    @pytest.mark.fails_gha
    def test_respects_max_age_and_updates_cache(self, elo: ClubElo) -> None:
        """It should not use cached data if it is older than max_age."""
        max_age = timedelta(milliseconds=1)
        assert isinstance(elo.read_team_history("Feyenoord", max_age), pd.DataFrame)
        update_time = (
            (Path(__file__).parent / "appdata" / "data" / "ClubElo" / "Feyenoord.html")
            .stat()
            .st_mtime
        )
        current_time = time.time()
        # Ensure the cache file is recently updated (within a small tolerance)
        assert current_time - update_time < 5

    def test_raises_on_bad_params(self, elo: ClubElo) -> None:
        """It should raise an error if the parameters are invalid."""
        with pytest.raises(TypeError, match="'max_age' must be of type int or datetime.timedelta"):
            _ = elo.read_team_history("Feyenoord", max_age=datetime.now(tz=timezone.utc))  # type: ignore
