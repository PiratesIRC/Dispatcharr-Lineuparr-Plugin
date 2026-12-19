"""The manual Full Sync button holds one operation lock for the whole run.

Before this fix, _full_sync started _do_full_sync with lock_owner=None, so
each of the five steps took the lock under a fresh token and released it when
the step ended. Between two steps no lock file existed, and a scheduled Full
Sync or a manual action on the other uWSGI worker could start in that gap
(found in the PR #33 container test, 2026-12-15). The scheduled run already
held one lock for its whole run; the manual run now does the same through
_do_manual_full_sync.
"""
import logging

import Lineuparr.plugin as plugin_module
import pytest
from Lineuparr.plugin import Plugin, PluginConfig

from Lineuparr import storage

STEPS = ("_sync_groups", "_sync_channels", "_apply_stream_match",
         "_apply_epg_match", "_apply_logo_match")


@pytest.fixture
def plugin():
    return Plugin()


@pytest.fixture
def logger():
    return logging.getLogger("test")


@pytest.fixture
def lock_path(tmp_path, monkeypatch):
    path = tmp_path / "op.lock"
    monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(path))
    # Every lock path must be the temporary one, or a test would touch the real /data.
    assert storage.operation_lock_files(PluginConfig) == [str(path)]
    monkeypatch.setattr(plugin_module, "_EPG_AVAILABLE", True)
    monkeypatch.setattr(plugin_module, "_LOGO_AVAILABLE", True)
    monkeypatch.setattr(plugin_module, "send_websocket_update", lambda *a, **k: None)
    return path


def _independent_acquire(plugin, logger):
    """True if an unrelated operation could take the lock now. Releases what
    it took, so the probe itself never blocks the run it is watching."""
    token = plugin._acquire_lock(logger)
    if token:
        plugin._release_lock(logger, token)
    return bool(token)


def _fake_steps(plugin, logger, monkeypatch, calls, fail_at=None, raise_at=None):
    """Replace the five steps with fakes that take and release the lock the
    way the real steps do, and record what they saw."""
    def make(name):
        def step(settings, logger_, lock_owner=None):
            # A different, independent operation must be refused while a step runs.
            calls.append((name, lock_owner, plugin._lock_file_owner(PluginConfig.OPERATION_LOCK_FILE),
                          _independent_acquire(plugin, logger)))
            if name == raise_at:
                raise RuntimeError(f"{name} blew up")
            token = plugin._acquire_lock(logger, owner=lock_owner)
            assert token, f"{name} was refused by its own run's lock"
            plugin._release_lock(logger, token, inherited_owner=lock_owner)
            if name == fail_at:
                return {"status": "error", "error": f"{name} failed"}
            return {"status": "ok", "message": f"{name} done"}
        return step
    for name in STEPS:
        monkeypatch.setattr(plugin, name, make(name))
    monkeypatch.setattr(plugin, "_trigger_frontend_refresh", lambda logger_: None)


def test_full_sync_button_starts_the_locking_wrapper(plugin, logger, lock_path, monkeypatch):
    started = []

    def fake_start(target, args, inline):
        started.append((target, inline))
        return None
    monkeypatch.setattr(plugin, "_start_operation", fake_start)
    monkeypatch.setattr(plugin, "_load_lineup", lambda s, l: {"categories": {}})

    plugin._full_sync({}, logger)

    assert started == [(plugin._do_manual_full_sync, plugin._do_manual_full_sync)]


def test_one_lock_is_held_from_the_first_step_to_the_last(plugin, logger, lock_path, monkeypatch):
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls)

    result = plugin._do_manual_full_sync({}, logger)

    assert result["status"] == "ok", result
    assert [c[0] for c in calls] == list(STEPS)
    owners = {c[1] for c in calls}
    assert len(owners) == 1 and None not in owners, "every step must get the same run token"
    token = owners.pop()
    assert all(c[2] == token for c in calls), "the lock file must carry the run token at every step"
    assert not any(c[3] for c in calls), "an independent operation got the lock during the run"
    assert not lock_path.exists()


def test_the_lock_is_held_between_steps(plugin, logger, lock_path, monkeypatch):
    """Between two steps (where the old code had no lock file at all) an
    independent acquire, such as a scheduled run, must be refused."""
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls)
    between = []
    real_report = plugin._report_full_sync_step

    def report(number, label, result, failures, logger_):
        between.append((lock_path.exists(), _independent_acquire(plugin, logger)))
        return real_report(number, label, result, failures, logger_)
    monkeypatch.setattr(plugin, "_report_full_sync_step", report)

    plugin._do_manual_full_sync({}, logger)

    assert len(between) == 3
    assert all(exists and not got for exists, got in between)


def test_a_scheduled_run_during_a_manual_run_is_skipped(plugin, logger, lock_path, monkeypatch, tmp_path):
    monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))
    monkeypatch.setattr(plugin, "_report_usage", lambda *a, **k: None)
    scheduled = []
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls)
    real_channels = plugin._sync_channels

    def channels_then_scheduled(settings, logger_, lock_owner=None):
        scheduled.append(Plugin().run_scheduled_full_sync({}, logger_))
        return real_channels(settings, logger_, lock_owner=lock_owner)
    monkeypatch.setattr(plugin, "_sync_channels", channels_then_scheduled)

    plugin._do_manual_full_sync({}, logger)

    assert scheduled == [{"status": "skipped"}]


@pytest.mark.parametrize("fail_at", ["_sync_groups", "_sync_channels"])
def test_the_lock_is_released_when_an_early_step_stops_the_run(plugin, logger, lock_path, monkeypatch, fail_at):
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls, fail_at=fail_at)

    result = plugin._do_manual_full_sync({}, logger)

    assert result["status"] == "error"
    assert not lock_path.exists()


def test_the_lock_is_released_when_a_step_raises(plugin, logger, lock_path, monkeypatch):
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls, raise_at="_apply_stream_match")

    result = plugin._do_manual_full_sync({}, logger)

    assert result["status"] == "error"
    assert not lock_path.exists()


def test_the_lock_is_released_when_the_run_is_cancelled(plugin, logger, lock_path, monkeypatch):
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls)
    real_groups = plugin._sync_groups

    def groups_then_cancel(settings, logger_, lock_owner=None):
        result = real_groups(settings, logger_, lock_owner=lock_owner)
        plugin._stop_event.set()
        return result
    monkeypatch.setattr(plugin, "_sync_groups", groups_then_cancel)

    result = plugin._do_manual_full_sync({}, logger)

    assert result["status"] == "warning"
    assert [c[0] for c in calls] == ["_sync_groups"]
    assert not lock_path.exists()


def test_refused_when_another_operation_holds_the_lock(plugin, logger, lock_path, monkeypatch):
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls)
    other = Plugin()._acquire_lock(logger)
    assert other

    result = plugin._do_manual_full_sync({}, logger)

    assert result["status"] == "error"
    assert result["error"] == "Another operation is in progress. Try again later."
    assert "message" not in result
    assert calls == []
    assert plugin._lock_file_owner(str(lock_path)) == other, "the other operation's lock was changed"


def test_the_button_on_the_inline_path_holds_the_lock(plugin, logger, lock_path, monkeypatch):
    """Through _full_sync and the real _start_operation, as Dispatcharr 0.34
    runs an action inside a Celery task."""
    monkeypatch.setattr(plugin_module, "_in_celery_task", lambda: True)
    monkeypatch.setattr(plugin, "_load_lineup", lambda s, l: {"categories": {}})
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls)

    result = plugin._full_sync({}, logger)

    assert result["status"] == "ok", result
    assert len(calls) == len(STEPS)
    assert None not in {c[1] for c in calls}
    assert all(c[1] == c[2] for c in calls)
    assert not any(c[3] for c in calls)
    assert not lock_path.exists()


def test_the_button_on_the_inline_path_is_refused_when_locked(plugin, logger, lock_path, monkeypatch):
    monkeypatch.setattr(plugin_module, "_in_celery_task", lambda: True)
    monkeypatch.setattr(plugin, "_load_lineup", lambda s, l: {"categories": {}})
    calls = []
    _fake_steps(plugin, logger, monkeypatch, calls)
    other = Plugin()._acquire_lock(logger)

    result = plugin._full_sync({}, logger)

    assert result["status"] == "error"
    assert result["error"] == "Another operation is in progress. Try again later."
    assert calls == []
    assert plugin._lock_file_owner(str(lock_path)) == other
