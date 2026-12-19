"""Built-in alias WETV for the channel WE tv (issue #39 follow-up, 2026-12-16).

A stream named "WETV USA" matched "All Reality WeTV" by callsign but not
"WE tv", and "US: WETV" did not match "WE tv" either: the normalized names
"wetv" and "we tv" differ by the space, which no rule closes.
"""
import pytest

from Lineuparr.aliases import CHANNEL_ALIASES
from Lineuparr.fuzzy_matcher import FuzzyMatcher


@pytest.fixture
def matcher():
    return FuzzyMatcher(match_threshold=80)


@pytest.mark.parametrize("stream,country", [
    ("WETV USA", "US"),
    ("US: WETV", "US"),
    ("WETV", None),
    ("US: WE TV HD", "US"),
])
def test_a_wetv_stream_reaches_we_tv(matcher, stream, country):
    results = matcher.match_all_streams("WE tv", [stream], CHANNEL_ALIASES, lineup_country=country)
    assert [r[0] for r in results] == [stream]


def test_the_entry_is_keyed_by_the_lineup_name():
    assert "WETV" in CHANNEL_ALIASES["WE tv"]


@pytest.mark.parametrize("country", [None, "US"])
def test_all_reality_wetv_does_not_reach_we_tv(matcher, country):
    """All Reality WeTV is a separate channel (DirecTV 4253 beside WE tv 260).
    WETV has callsign shape, so without the exclusion the alias made WE tv
    accept any stream carrying the word WETV."""
    results = matcher.match_all_streams("WE tv", ["All Reality WeTV"], CHANNEL_ALIASES,
                                        lineup_country=country)
    assert results == []


def test_wetv_is_not_read_as_a_callsign(matcher):
    assert matcher._alias_callsign("WETV") is None
    assert matcher._alias_callsign("WE TV") is None
    assert matcher._alias_callsign("WWOR") == "WWOR"
