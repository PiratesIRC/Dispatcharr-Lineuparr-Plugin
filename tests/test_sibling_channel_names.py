"""A stream named exactly as another channel of the same lineup does not reach
this channel by substring or fuzzy matching.

Reported on issue #39 (2026-12-16): "Spectrum SportsNet USA" and a plain
"Spectrum SportsNet" matched the separate channel "Spectrum SportsNet LA" at
86 by substring, in lineups that carry both channels (US_DirecTV-Premier 690
and 691). Alias and exact matches stay, so "Fox Sports 1 USA" still reaches
"FOX Sports" by alias. The callsign step is left as it is: a shared
high-confidence callsign means the same station.
"""
import pytest
from Lineuparr.aliases import CHANNEL_ALIASES
from Lineuparr.fuzzy_matcher import FuzzyMatcher

SPECTRUM = ["Spectrum SportsNet", "Spectrum SportsNet LA"]
STREAMS = ["Spectrum SportsNet USA", "Spectrum SportsNet", "US: Spectrum SportsNet",
           "Spectrum SportsNet LA", "US: Spectrum SportsNet LA HD"]


@pytest.fixture
def matcher():
    return FuzzyMatcher(match_threshold=80)


def names(results):
    return sorted(r[0] for r in results)


@pytest.mark.parametrize("country", [None, "US"])
def test_the_la_channel_no_longer_takes_the_other_channels_streams(matcher, country):
    matcher.set_lineup_channel_names(SPECTRUM)
    got = names(matcher.match_all_streams("Spectrum SportsNet LA", STREAMS, CHANNEL_ALIASES,
                                          lineup_country=country))
    assert got == ["Spectrum SportsNet LA", "US: Spectrum SportsNet LA HD"]


def test_the_shorter_channel_keeps_its_own_streams(matcher):
    matcher.set_lineup_channel_names(SPECTRUM)
    got = names(matcher.match_all_streams("Spectrum SportsNet", STREAMS, CHANNEL_ALIASES,
                                          lineup_country="US"))
    assert "Spectrum SportsNet USA" in got and "Spectrum SportsNet" in got
    assert "US: Spectrum SportsNet" in got


def test_without_lineup_names_nothing_changes(matcher):
    got = names(matcher.match_all_streams("Spectrum SportsNet LA", STREAMS, CHANNEL_ALIASES,
                                          lineup_country="US"))
    assert "Spectrum SportsNet USA" in got and "Spectrum SportsNet" in got


def test_a_lineup_without_the_sibling_is_unchanged(matcher):
    matcher.set_lineup_channel_names(["Spectrum SportsNet LA", "ESPN"])
    got = names(matcher.match_all_streams("Spectrum SportsNet LA", ["Spectrum SportsNet"], CHANNEL_ALIASES,
                                          lineup_country="US"))
    assert got == ["Spectrum SportsNet"]


def test_an_alias_match_to_a_sibling_named_stream_is_kept(matcher):
    matcher.set_lineup_channel_names(["FS1", "FOX Sports"])
    got = names(matcher.match_all_streams("FOX Sports", ["Fox Sports 1 USA"], CHANNEL_ALIASES,
                                          lineup_country="US"))
    assert got == ["Fox Sports 1 USA"]


def test_an_hd_twin_of_the_same_name_is_not_a_sibling(matcher):
    matcher.set_lineup_channel_names(["WFOR", "WFOR HD"])
    got = names(matcher.match_all_streams("WFOR HD", ["US: WFOR"], {"WFOR HD": ["WFOR"]},
                                          lineup_country="US"))
    assert got == ["US: WFOR"]


def test_empty_and_short_names_are_ignored(matcher):
    matcher.set_lineup_channel_names(["", None, "W", "Spectrum SportsNet"])
    assert "spectrumsportsnet" in matcher.sibling_channel_norms


def test_the_plugin_gives_the_whole_lineup_to_the_matcher(matcher, monkeypatch):
    """Single channel mode narrows the lineup to one channel; the names must
    still come from the whole lineup, or the rule could never fire there."""
    import logging

    from Lineuparr.plugin import Plugin
    plugin = Plugin()
    lineup = {"categories": {"Sports": [{"name": "Spectrum SportsNet", "number": 691},
                                        {"name": "Spectrum SportsNet LA", "number": 690}]}}
    monkeypatch.setattr(plugin, "_load_lineup", lambda s, l: lineup)
    plugin._set_sibling_channel_names(matcher, {"single_channel_name": "Spectrum SportsNet LA"},
                                      logging.getLogger("test"))
    assert matcher.sibling_channel_norms == {"spectrumsportsnet", "spectrumsportsnetla"}


def test_the_plugin_helper_never_raises(matcher, monkeypatch):
    import logging

    from Lineuparr.plugin import Plugin
    plugin = Plugin()

    def boom(s, l):
        raise RuntimeError("lineup file missing")
    monkeypatch.setattr(plugin, "_load_lineup", boom)
    plugin._set_sibling_channel_names(matcher, {}, logging.getLogger("test"))
    assert matcher.sibling_channel_norms == frozenset()


def test_an_accent_twin_still_shares_its_streams(matcher):
    """DO_Claro carries "Color Visi\u00f3n" and "Color Vision HD", one channel
    in SD and HD. A fuzzy score of 100 is let through, as before the rule."""
    matcher.set_lineup_channel_names(["Color Visi\u00f3n", "Color Vision HD"])
    got = names(matcher.match_all_streams("Color Visi\u00f3n", ["Color Vision HD"], CHANNEL_ALIASES))
    assert got == ["Color Vision HD"]


def test_u_and_yesterday_keeps_the_yesterday_stream(matcher):
    """UK_Combined carries both "U&Yesterday" (628) and "Yesterday" (632), one
    channel renamed on 16 July 2024. Alias lookup is case-sensitive, so the
    "U&YESTERDAY" entry did not reach the mixed-case lineup name, and the
    same-name rule then left "U&Yesterday" with no stream (measured on the
    live UK_Combined preview, 2026-12-19). An alias match is not affected by
    that rule."""
    matcher.set_lineup_channel_names(["U&Yesterday", "Yesterday", "U&Yesterday +1"])
    got = names(matcher.match_all_streams("U&Yesterday", ["UK: YESTERDAY"], CHANNEL_ALIASES,
                                          lineup_country="UK"))
    assert got == ["UK: YESTERDAY"]


@pytest.mark.parametrize("channel,stream", [
    ("U&Gold", "UK: GOLD"),
    ("U&Alibi", "UK: ALIBI"),
])
def test_mixed_case_uktv_names_reach_their_short_name_stream(matcher, channel, stream):
    """UK_Combined and UK_SkyTV_ENG_simple spell these "U&Gold" and "U&Alibi";
    the alias table had them only as "U&GOLD" and "U&alibi", and alias keys are
    matched case-sensitively (measured: no match on the live UK_Combined
    preview, 2026-12-19)."""
    got = names(matcher.match_all_streams(channel, [stream], CHANNEL_ALIASES, lineup_country="UK"))
    assert got == [stream]


@pytest.mark.parametrize("channel,stream", [
    ("U&Gold +1", "UK: GOLD +1 \u25c9"),
    ("U&Alibi +1", "UK: ALIBI +1 \u25c9"),
])
def test_the_uktv_timeshift_channels_reach_their_short_name_stream(matcher, channel, stream):
    """The provider names these "UK: GOLD +1" and "UK: ALIBI +1" (measured in
    the live stream table, 2026-12-19); no alias key existed for either."""
    matcher.set_lineup_channel_names(["U&Gold", "U&Gold +1", "U&Alibi", "U&Alibi +1"])
    got = names(matcher.match_all_streams(channel, [stream], CHANNEL_ALIASES, lineup_country="UK"))
    assert got == [stream]


@pytest.mark.parametrize("channel", ["U&Gold", "U&Alibi"])
def test_the_main_uktv_channels_do_not_take_the_timeshift(matcher, channel):
    matcher.set_lineup_channel_names(["U&Gold", "U&Gold +1", "U&Alibi", "U&Alibi +1"])
    got = names(matcher.match_all_streams(channel, ["UK: GOLD +1 \u25c9", "UK: ALIBI +1 \u25c9"],
                                          CHANNEL_ALIASES, lineup_country="UK"))
    assert got == []
