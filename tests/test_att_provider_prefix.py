"""Issue #41: "AT&T" as a provider prefix on a stream name."""
import pytest

from Lineuparr.fuzzy_matcher import FuzzyMatcher, detect_stream_country


@pytest.fixture
def matcher():
    return FuzzyMatcher(match_threshold=80)


def names(matcher, channel, pool, country, aliases=()):
    result = matcher.match_all_streams(channel, pool, {channel: list(aliases)}, lineup_country=country)
    return {r[0] for r in result}


@pytest.mark.parametrize("stream", [
    "AT&T: ESPN", "AT&T | ESPN", "AT&T - ESPN", "AT&T| ESPN HD", "AT&T:ESPN", "AT&T- ESPN",
    "AT&T \u2503 ESPN", "AT&T \u2502 ESPN", "at&t: ESPN", "AT & T: ESPN", " AT&T: ESPN", "AT&T: US: ESPN"])
def test_the_prefix_is_removed(matcher, stream):
    assert matcher.normalize_name(stream) == "ESPN"
    assert names(matcher, "ESPN", [stream], "US") == {stream}
    assert names(matcher, "ESPN", [stream], None) == {stream}


def test_the_precomputed_path_matches_too(matcher):
    pool = ["AT&T: ESPN", "AT&T: ESPN2", "ESPN"]
    matcher.precompute_normalizations(pool)
    assert names(matcher, "ESPN", pool, "US") == {"AT&T: ESPN", "ESPN"}


@pytest.mark.parametrize("name", [
    "AT&T SportsNet Pittsburgh", "AT&T SportsNet Rocky Mountain", "AT&T-SportsNet Pittsburgh", "AT&T"])
def test_a_name_without_a_separator_keeps_att(matcher, name):
    assert matcher.normalize_name(name).startswith("AT&T")
    assert detect_stream_country(name) is None


@pytest.mark.parametrize("stream", [
    "AT&T SportsNet Pittsburgh", "US: AT&T SPORTSNET PITTSBURGH HD", "AT&T: AT&T SportsNet Pittsburgh"])
def test_att_sportsnet_still_matches(matcher, stream):
    assert names(matcher, "AT&T SportsNet Pittsburgh", [stream], "US") == {stream}


@pytest.mark.parametrize("stream,country", [
    ("AT&T: CNBC", "US"), ("AT&T: USA Network", "US"), ("AT&T: UK: Sky News", "UK"),
    ("AT&T | CA: TSN 1", "CA"), ("AT: ORF 1", "AT")])
def test_the_country_it_stands_for(stream, country):
    assert detect_stream_country(stream) == country


def test_it_stays_off_another_country(matcher):
    assert names(matcher, "CNBC", ["AT&T: CNBC"], "UK") == set()


def test_usa_network_keeps_its_name(matcher):
    assert names(matcher, "USA Network", ["AT&T: USA Network"], "US") == {"AT&T: USA Network"}
