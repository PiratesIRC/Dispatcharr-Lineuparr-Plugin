"""Issue #39 (bare trailing USA), bar-separated country tags and one-character names."""
import pytest

from Lineuparr import fuzzy_matcher
from Lineuparr.fuzzy_matcher import FuzzyMatcher


@pytest.fixture
def matcher():
    return FuzzyMatcher(match_threshold=80)


def names(matcher, channel, pool, country, aliases=()):
    result = matcher.match_all_streams(channel, pool, {channel: list(aliases)}, lineup_country=country)
    return {r[0] for r in result}


@pytest.mark.parametrize("stream", ["TBS USA", "TBS USA HD", "TBS USA [FHD]", "TBS USA (1080p)", "TBS - USA", "TBS usa", "TBS USA HD 1080p"])
def test_a_trailing_usa_is_read_as_a_us_tag(matcher, stream):
    assert names(matcher, "TBS", [stream], "US") == {stream}
    assert names(matcher, "TBS", [stream], "UK") == set()


@pytest.mark.parametrize("channel,country", [
    ("CNBC", "UK"), ("Crime+Investigation", "UK"), ("Nat Geo Wild", "UK"), ("Court TV", "UK")])
def test_a_us_feed_stays_off_a_uk_channel(matcher, channel, country):
    assert names(matcher, channel, [channel + " USA"], country) == set()


@pytest.mark.parametrize("channel,stream,country", [
    ("5 USA", "5 USA", "UK"), ("5 USA", "5 USA HD", "UK"), ("5 USA", "UK: 5 USA", "UK"),
    ("Faith TV USA", "Faith TV USA", "US"), ("CNN Live USA", "CNN Live USA", "DO"),
    ("USA Network", "USA", "US"), ("USA Network", "USA Network", "US")])
def test_names_that_contain_usa_keep_matching(matcher, channel, stream, country):
    assert names(matcher, channel, [stream], country) == {stream}


def test_an_alias_that_ends_in_usa_keeps_its_own_form(matcher):
    assert names(matcher, "Foo", ["Bar Baz USA"], "UK", ["Bar Baz USA"]) == {"Bar Baz USA"}


def test_a_form_equal_to_a_real_stream_name_loses_neither(matcher):
    pool = ["TBS USA", "US: TBS", "TBS"]
    matcher.precompute_normalizations(pool)
    result = matcher.match_all_streams("TBS", pool, {}, lineup_country="US")
    assert sorted(r[0] for r in result) == sorted(pool)


@pytest.mark.parametrize("stream", ["CH| SRF 1", "CH | SRF 1 HD", "CH: SRF 1", "CH - SRF 1", "CH- SRF 1", "CH -SRF 1", "MEX| SRF 1"])
def test_a_swiss_tag_is_stripped_in_every_detected_form(matcher, stream):
    country = "MX" if stream.startswith("MEX") else "CH"
    assert names(matcher, "SRF 1", [stream], country) == {stream}
    assert names(matcher, "SRF 1", [stream], "DE") == set()


@pytest.mark.parametrize("name", ["NFL | 01", "End | A vs. B", "HBO | Comedy"])
def test_a_token_that_is_not_a_country_is_kept(matcher, name):
    assert matcher.normalize_name(name).split()[0] == name.split()[0]


@pytest.mark.parametrize("channel,stream", [
    ("n-tv", "n-tv"), ("n-tv", "n-tv HD"), ("n-tv", "ntv HD"), ("n-tv", "DE: N-TV"), ("K-TV", "K-TV HD"),
    ("K-TV", "KTV"), ("ONE", "ONE HD"), ("ONE", "DE: ONE")])
def test_one_character_names_match_themselves(matcher, channel, stream):
    assert names(matcher, channel, [stream], "DE") == {stream}


@pytest.mark.parametrize("channel,stream", [
    ("K-TV", "KTV 1"), ("K-TV", "KTV Sport"), ("n-tv", "NTV Spor"), ("n-tv", "TR: NTV"), ("ONE", "BBC One"),
    ("ONE", "1 HD"), ("ONE", "ZONE"), ("n-tv", "MTV"), ("K-TV", "n-tv"),
    ("ONE", "One TV"), ("ONE", "US (Asian) One TV (S)")])
def test_one_character_names_do_not_take_other_channels(matcher, channel, stream):
    assert names(matcher, channel, [stream], "DE") == set()


@pytest.mark.parametrize("name", ["CH-SRF 1", "hr-fernsehen"])
def test_a_hyphen_without_spaces_is_not_a_tag(matcher, name):
    assert len(matcher.normalize_name(name).split()) >= 2


def test_a_leading_country_tag_decides_over_a_trailing_usa(matcher):
    assert names(matcher, "TBS", ["UK: TBS USA"], "US") == set()


def test_two_letters_must_remain(matcher):
    assert names(matcher, "FX", ["FX USA"], "US") == {"FX USA"}
    assert matcher._usa_tagged_form("A USA") is None


def test_a_trailing_usa_needs_the_end_of_the_name(matcher):
    assert matcher._usa_tagged_form("TBS USA East Coast Feed") is None


def test_without_a_lineup_country_nothing_is_gained(matcher):
    """The country-relaxed guide pass, plugin.py _do_apply_epg_match."""
    assert names(matcher, "TBS", ["TBS USA"], None) == set()


def test_the_name_outranks_the_provider_group(matcher):
    pool = ["TBS USA", "TBS"]
    result = matcher.match_all_streams(
        "TBS", pool, {}, lineup_country="US", candidate_countries={"TBS USA": "DE", "TBS": "US"})
    assert {r[0] for r in result} == set(pool)
    result = matcher.match_all_streams(
        "TBS", pool, {}, lineup_country="US", candidate_countries={"TBS USA": "US", "TBS": "DE"})
    assert {r[0] for r in result} == {"TBS USA"}


def test_quality_tiers_apply_to_a_trailing_usa(matcher):
    pool = ["TBS USA HD", "TBS USA 4K"]
    result = matcher.match_all_streams("TBS", pool, {}, lineup_country="US", quality_aware=True)
    assert [r[0] for r in result] == ["TBS USA HD"]


def test_duplicate_names_give_one_result_each(matcher):
    result = matcher.match_all_streams("TBS", ["TBS USA", "TBS USA"], {}, lineup_country="US")
    assert [r[0] for r in result] == ["TBS USA"]


def test_precompute_does_not_change_the_callers_list(matcher):
    pool = ["TBS USA", "CNN"]
    matcher.precompute_normalizations(pool)
    assert pool == ["TBS USA", "CNN"]


def test_precompute_yields_while_it_reads_trailing_usa_names(matcher, monkeypatch):
    """No more than PRECOMPUTE_YIELD_EVERY names are read between two yields."""
    since_yield, longest = [0], [0]
    read = matcher._usa_tagged_form

    def counted(name):
        since_yield[0] += 1
        longest[0] = max(longest[0], since_yield[0])
        return read(name)

    monkeypatch.setattr(matcher, "_usa_tagged_form", counted)
    monkeypatch.setattr(fuzzy_matcher.time, "sleep", lambda _: since_yield.__setitem__(0, 0))
    every = fuzzy_matcher.PRECOMPUTE_YIELD_EVERY
    matcher.precompute_normalizations([f"Channel {i} USA" for i in range(every * 3)])
    assert longest[0] <= every
    assert "US: Channel 7 USA" not in matcher._norm_cache
    assert "US: Channel 7" in matcher._norm_cache
