"""Lineuparr sends nothing: no usage reporter, no telemetry endpoint, no consent setting.

The package folder is scanned as text, so a reintroduced reporter fails here even when no
test imports it. The local channel tally stays; only the code that sent it is gone.
"""
from pathlib import Path

from Lineuparr.plugin import Plugin

from Lineuparr import plugin as plugin_module

PACKAGE = Path(__file__).resolve().parent.parent / "Lineuparr"
FORBIDDEN = ("plugin-stats", "usage_client", "UsageReporter", "share_usage_counts")
RETIRED_SETTING = "share_usage_counts"


def _package_files():
    return sorted(p for p in PACKAGE.rglob("*") if p.is_file() and p.suffix in (".py", ".json"))


def test_the_package_scan_covers_real_files():
    assert len(_package_files()) > 3


def test_no_package_file_names_the_reporter_or_its_endpoint():
    hits = []
    for path in _package_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for word in FORBIDDEN:
            if word in text:
                hits.append(f"{path.relative_to(PACKAGE)}: {word}")
    assert hits == []


def test_the_served_settings_have_no_usage_consent_field():
    flat_ids = [f.get("id") for f in Plugin().fields]
    assert RETIRED_SETTING not in flat_ids
    served_ids = [f.get("id") for f in Plugin().get_fields()]
    assert RETIRED_SETTING not in served_ids


def test_the_plugin_has_no_usage_reporter_attribute():
    assert not hasattr(plugin_module, "USAGE")
    assert not hasattr(Plugin, "_report_usage")
