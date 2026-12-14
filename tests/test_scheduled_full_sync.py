"""Automatic Full Sync (GitHub issue #31): an optional django-celery-beat
schedule that reuses the exact manual Full Sync path.

Covers the three constraints the maintainer's issue reply set before
accepting a PR, plus three more raised in code review of this PR's first
version:

  1. The periodic task must be routed to the "dvr" Celery queue, not the
     default "celery" queue - _reconcile_schedule sets queue="dvr" on the
     PeriodicTask row itself.
  2. A scheduled run must take the operation lock itself, as the owner for
     the whole run, and skip (not overlap) if a different Plugin instance
     already holds it - run_scheduled_full_sync. Its own groups, channels,
     stream match, EPG match and logo assignment steps reacquire that same
     lock and succeed (reentrant, via an owner token) rather than
     rejecting themselves - _acquire_lock / TestAcquireLockReentrancy.
  3. Off by default, and the last scheduled run's outcome (including a
     skip or a failure) must be visible via Validate Settings / Plugin
     Status - _schedule_status_row / _load_schedule_state.
  4. The default Time Zone must come from Dispatcharr's own
     CoreSettings.get_system_time_zone(), not Django's settings.TIME_ZONE
     (which Dispatcharr pins to UTC regardless of the admin-configured
     zone) - _detected_timezone / TestDetectedTimezone.
  5. _reconcile_schedule, called on every action dispatch, must skip its
     database query when nothing relevant to the schedule changed since
     the last call - TestReconcileSkipsTheQueryWhenUnchanged.

django-celery-beat is not a dependency of this plugin's own test suite (it
is Dispatcharr's), so these tests fake its two models rather than importing
them, the same way tests/test_group_prefix_only.py fakes ChannelGroup.
"""
import json
import logging
import sys
import types
from datetime import datetime, timedelta

import pytest

from Lineuparr.plugin import Plugin, PluginConfig


@pytest.fixture
def plugin():
    return Plugin()


@pytest.fixture
def logger():
    return logging.getLogger("test")


# --- Fakes for django_celery_beat.models -----------------------------------

class _FakeCrontabSchedule:
    _rows = []

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

    class objects:
        @staticmethod
        def get_or_create(**kwargs):
            for row in _FakeCrontabSchedule._rows:
                if row.__dict__ == kwargs:
                    return row, False
            row = _FakeCrontabSchedule(**kwargs)
            _FakeCrontabSchedule._rows.append(row)
            return row, True


class _FakePeriodicTask:
    _rows = {}  # name -> _FakePeriodicTask

    def __init__(self, name, **kwargs):
        self.name = name
        for k, v in kwargs.items():
            setattr(self, k, v)

    class objects:
        @staticmethod
        def update_or_create(name, defaults):
            existing = _FakePeriodicTask._rows.get(name)
            created = existing is None
            if existing is None:
                existing = _FakePeriodicTask(name, **defaults)
                _FakePeriodicTask._rows[name] = existing
            else:
                for k, v in defaults.items():
                    setattr(existing, k, v)
            return existing, created

        @staticmethod
        def filter(name=None):
            match = _FakePeriodicTask._rows.get(name)
            return _FakeQuerySet([match] if match else [])


class _FakeQuerySet:
    def __init__(self, items):
        self._items = items

    def delete(self):
        count = len(self._items)
        for item in self._items:
            _FakePeriodicTask._rows.pop(item.name, None)
        return count, {}

    def first(self):
        return self._items[0] if self._items else None


@pytest.fixture(autouse=True)
def _reset_fakes():
    _FakeCrontabSchedule._rows = []
    _FakePeriodicTask._rows = {}
    yield
    _FakeCrontabSchedule._rows = []
    _FakePeriodicTask._rows = {}


@pytest.fixture
def fake_celery_beat(monkeypatch):
    """Install a fake django_celery_beat.models module so
    `from django_celery_beat.models import PeriodicTask, CrontabSchedule`
    resolves inside _reconcile_schedule without the real package installed.

    Also installs a fake celery.schedules.crontab, used only to validate a
    Custom Cron Expression's syntax before writing it to the database. Mimics
    celery's own range checks (minute 0-59, hour 0-23, day_of_month 1-31,
    month_of_year 1-12) closely enough to exercise the validation wiring,
    without depending on the real celery package.
    """
    fake_models = types.ModuleType("django_celery_beat.models")
    fake_models.PeriodicTask = _FakePeriodicTask
    fake_models.CrontabSchedule = _FakeCrontabSchedule
    fake_pkg = types.ModuleType("django_celery_beat")
    fake_pkg.models = fake_models
    monkeypatch.setitem(sys.modules, "django_celery_beat", fake_pkg)
    monkeypatch.setitem(sys.modules, "django_celery_beat.models", fake_models)

    def _fake_crontab_validator(minute, hour, day_of_month, month_of_year, day_of_week):
        def _check(field, low, high):
            if field == "*":
                return
            for part in field.split(","):
                if not part.lstrip("-").isdigit() or not (low <= int(part) <= high):
                    raise ValueError(f"invalid field {field!r} (expected {low}-{high} or *)")
        _check(minute, 0, 59)
        _check(hour, 0, 23)
        _check(day_of_month, 1, 31)
        _check(month_of_year, 1, 12)
        _check(day_of_week, 0, 6)

    fake_schedules = types.ModuleType("celery.schedules")
    fake_schedules.crontab = _fake_crontab_validator
    fake_celery_pkg = types.ModuleType("celery")
    fake_celery_pkg.schedules = fake_schedules
    monkeypatch.setitem(sys.modules, "celery", fake_celery_pkg)
    monkeypatch.setitem(sys.modules, "celery.schedules", fake_schedules)

    return fake_models


class TestReconcileScheduleQueueRouting:
    """Requirement 1: every periodic task this plugin creates must be
    routed to the 'dvr' queue."""

    def test_daily_schedule_is_routed_to_the_dvr_queue(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule(
            {"auto_full_sync": "daily", "auto_full_sync_time": "03:30"}, logger
        )
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.queue == "dvr"
        assert task.task == PluginConfig.SCHEDULED_TASK_CELERY_NAME
        assert task.enabled is True

    def test_weekly_schedule_sets_the_chosen_day(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule(
            {"auto_full_sync": "weekly", "auto_full_sync_time": "04:15", "auto_full_sync_day": "friday"},
            logger,
        )
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.day_of_week == "fri"
        assert task.crontab.hour == "4"
        assert task.crontab.minute == "15"

    def test_settings_snapshot_is_stored_on_the_task(self, plugin, logger, fake_celery_beat):
        settings = {"auto_full_sync": "daily", "auto_full_sync_time": "03:00", "lineup_file": "US_Foo.json"}
        plugin._reconcile_schedule(settings, logger)
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        stored = json.loads(task.kwargs)
        assert stored["settings"]["lineup_file"] == "US_Foo.json"


class TestReconcileScheduleMonthly:
    def test_monthly_sets_the_chosen_day_of_month(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule(
            {"auto_full_sync": "monthly", "auto_full_sync_time": "02:00", "auto_full_sync_day_of_month": 15},
            logger,
        )
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.day_of_month == "15"
        assert task.crontab.day_of_week == "*"
        assert task.crontab.hour == "2"
        assert task.crontab.minute == "0"
        assert task.queue == "dvr"

    def test_monthly_defaults_to_day_1_when_missing(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule({"auto_full_sync": "monthly", "auto_full_sync_time": "02:00"}, logger)
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.day_of_month == "1"

    @pytest.mark.parametrize("bad_day", [0, 32, -1, "not-a-number"])
    def test_invalid_day_of_month_does_not_create_a_schedule(self, plugin, logger, fake_celery_beat, bad_day):
        plugin._reconcile_schedule(
            {"auto_full_sync": "monthly", "auto_full_sync_time": "02:00", "auto_full_sync_day_of_month": bad_day},
            logger,
        )
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows


class TestReconcileScheduleCustom:
    def test_valid_custom_cron_creates_the_schedule_with_exact_fields(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule(
            {"auto_full_sync": "custom", "auto_full_sync_cron": "15 4 1 * 0"},
            logger,
        )
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.minute == "15"
        assert task.crontab.hour == "4"
        assert task.crontab.day_of_month == "1"
        assert task.crontab.month_of_year == "*"
        assert task.crontab.day_of_week == "0"
        assert task.queue == "dvr"

    def test_custom_ignores_sync_time_and_day_settings(self, plugin, logger, fake_celery_beat):
        # Sync Time/Sync Day are for daily/weekly/monthly only - custom must
        # use only the cron expression, even if the other fields are also set
        # (e.g. left over from switching modes in the UI).
        plugin._reconcile_schedule(
            {
                "auto_full_sync": "custom",
                "auto_full_sync_cron": "0 3 * * *",
                "auto_full_sync_time": "23:59",
                "auto_full_sync_day": "sunday",
                "auto_full_sync_day_of_month": 31,
            },
            logger,
        )
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.hour == "3"
        assert task.crontab.minute == "0"

    @pytest.mark.parametrize("bad_cron", [
        "0 3 * *",       # only 4 fields
        "0 3 * * * *",   # 6 fields
        "",               # blank
        "99 3 * * *",    # minute out of range
        "0 25 * * *",    # hour out of range
    ])
    def test_invalid_custom_cron_does_not_create_a_schedule(self, plugin, logger, fake_celery_beat, bad_cron):
        plugin._reconcile_schedule({"auto_full_sync": "custom", "auto_full_sync_cron": bad_cron}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows


class TestReconcileScheduleTimeZone:
    """Regression: tested live against a real install with
    DISPATCHARR_TIME_ZONE=America/New_York - a schedule created without an
    explicit timezone fired on UTC instead of the box's local time, silently
    missing the intended run. The Time Zone setting must be explicit and
    passed straight through, never inferred from the server."""

    def test_explicit_timezone_is_passed_to_the_crontab(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule(
            {"auto_full_sync": "daily", "auto_full_sync_time": "03:00", "auto_full_sync_timezone": "America/New_York"},
            logger,
        )
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.timezone == "America/New_York"

    def test_missing_timezone_defaults_to_utc(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}, logger)
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.timezone == "UTC"

    def test_unrecognized_timezone_does_not_create_a_schedule(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule(
            {"auto_full_sync": "daily", "auto_full_sync_time": "03:00", "auto_full_sync_timezone": "Not/A_Real_Zone"},
            logger,
        )
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows

    def test_blank_timezone_uses_the_detected_default(self, plugin, logger, fake_celery_beat, monkeypatch):
        monkeypatch.setattr(plugin, "_detected_timezone", lambda: "Europe/London")
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}, logger)
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.timezone == "Europe/London"


@pytest.fixture
def fake_core_settings(monkeypatch):
    """Install a fake core.models.CoreSettings so
    `from core.models import CoreSettings` resolves inside _detected_timezone
    without a real Dispatcharr/Django environment, the same way
    fake_celery_beat fakes django_celery_beat.models.

    Returns the setter used by each test to control what
    get_system_time_zone() reports.
    """
    fake_module = types.ModuleType("core.models")

    class _FakeCoreSettings:
        _zone = None

        @staticmethod
        def get_system_time_zone():
            return _FakeCoreSettings._zone

    fake_module.CoreSettings = _FakeCoreSettings
    monkeypatch.setitem(sys.modules, "core.models", fake_module)

    def _set(zone):
        _FakeCoreSettings._zone = zone

    yield _set
    _FakeCoreSettings._zone = None


class TestDetectedTimezone:
    """_detected_timezone offers Dispatcharr's own configured zone as the
    Time Zone field's default, so a fresh install does not have to already
    know its IANA name. Never authoritative once a setting is actually saved."""

    def test_falls_back_to_utc_with_nothing_configured(self, plugin, monkeypatch):
        monkeypatch.delenv("DISPATCHARR_TIME_ZONE", raising=False)
        assert plugin._detected_timezone() == "UTC"

    def test_reads_the_dispatcharr_time_zone_env_var(self, plugin, monkeypatch):
        monkeypatch.setenv("DISPATCHARR_TIME_ZONE", "America/Chicago")
        assert plugin._detected_timezone() == "America/Chicago"

    def test_an_invalid_env_var_value_falls_back_to_utc(self, plugin, monkeypatch):
        monkeypatch.setenv("DISPATCHARR_TIME_ZONE", "Not/A_Real_Zone")
        assert plugin._detected_timezone() == "UTC"

    def test_the_settings_field_defaults_to_the_detected_zone(self, monkeypatch):
        monkeypatch.setenv("DISPATCHARR_TIME_ZONE", "America/Chicago")
        fields = Plugin.__new__(Plugin).fields
        tz_field = next(f for f in fields if f.get("id") == "auto_full_sync_timezone")
        assert tz_field["default"] == "America/Chicago"

    def test_prefers_core_settings_system_time_zone_over_the_env_var(self, plugin, monkeypatch, fake_core_settings):
        """Regression from code review: Django's settings.TIME_ZONE is
        pinned to UTC by Dispatcharr regardless of the admin-configured
        zone, so checking it first always returned "UTC" - a valid IANA
        name - without ever reaching CoreSettings or
        DISPATCHARR_TIME_ZONE. Measured live on a container whose system
        time zone was America/Chicago. CoreSettings.get_system_time_zone()
        is Dispatcharr's own setting and must win even when a different
        value is sitting in the env var too."""
        fake_core_settings("America/Chicago")
        monkeypatch.setenv("DISPATCHARR_TIME_ZONE", "Europe/London")
        assert plugin._detected_timezone() == "America/Chicago"

    def test_falls_back_to_the_env_var_when_core_settings_has_no_zone(self, plugin, monkeypatch, fake_core_settings):
        fake_core_settings(None)
        monkeypatch.setenv("DISPATCHARR_TIME_ZONE", "America/Chicago")
        assert plugin._detected_timezone() == "America/Chicago"


class TestReconcileScheduleOffByDefault:
    def test_off_creates_nothing(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule({"auto_full_sync": "off"}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows

    def test_missing_setting_defaults_to_off(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule({}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows

    def test_turning_off_removes_an_existing_schedule(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME in _FakePeriodicTask._rows

        plugin._reconcile_schedule({"auto_full_sync": "off"}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows

    def test_django_celery_beat_not_installed_does_not_raise(self, plugin, logger):
        # No fake_celery_beat fixture here - the import genuinely fails.
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}, logger)


class TestReconcileScheduleValidation:
    @pytest.mark.parametrize("bad_time", ["not-a-time", "25:00", "12:60", "12"])
    def test_invalid_time_does_not_create_a_schedule(self, plugin, logger, fake_celery_beat, bad_time):
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": bad_time}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows

    def test_empty_time_falls_back_to_the_default(self, plugin, logger, fake_celery_beat):
        # Consistent with how every other setting in this plugin treats "":
        # settings.get(x) or default, not an error.
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": ""}, logger)
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert task.crontab.hour == "3"
        assert task.crontab.minute == "0"

    def test_invalid_day_does_not_create_a_schedule(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule(
            {"auto_full_sync": "weekly", "auto_full_sync_time": "03:00", "auto_full_sync_day": "someday"},
            logger,
        )
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows

    def test_invalid_mode_does_not_create_a_schedule(self, plugin, logger, fake_celery_beat):
        plugin._reconcile_schedule({"auto_full_sync": "hourly"}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows


class TestReconcileSkipsTheQueryWhenUnchanged:
    """Requirement 3 from code review: _reconcile_schedule runs on every
    action dispatch (there is no settings-changed hook), which meant a
    DELETE or an update_or_create on every single button press, including
    read-only ones like Plugin Status. It now compares a hash of what it is
    about to write against a hash of what it wrote last time, stored in
    SCHEDULE_RECONCILE_HASH_FILE, and skips the database call entirely when
    nothing relevant changed.
    """

    @staticmethod
    def _count_calls(monkeypatch, obj, method_name):
        calls = []
        original = getattr(obj, method_name)

        def _wrapped(*args, **kwargs):
            calls.append(True)
            return original(*args, **kwargs)
        monkeypatch.setattr(obj, method_name, _wrapped)
        return calls

    def test_an_unchanged_daily_schedule_only_writes_once(self, plugin, logger, fake_celery_beat, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "SCHEDULE_RECONCILE_HASH_FILE", str(tmp_path / "hash.json"))
        calls = self._count_calls(monkeypatch, _FakePeriodicTask.objects, "update_or_create")
        settings = {"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}

        plugin._reconcile_schedule(settings, logger)
        plugin._reconcile_schedule(dict(settings), logger)
        plugin._reconcile_schedule(dict(settings), logger)

        assert len(calls) == 1

    def test_a_changed_setting_writes_again(self, plugin, logger, fake_celery_beat, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "SCHEDULE_RECONCILE_HASH_FILE", str(tmp_path / "hash.json"))
        calls = self._count_calls(monkeypatch, _FakePeriodicTask.objects, "update_or_create")

        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}, logger)
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "04:00"}, logger)

        assert len(calls) == 2

    def test_an_unrelated_setting_change_still_refreshes_the_kwargs_snapshot(self, plugin, logger, fake_celery_beat, tmp_path, monkeypatch):
        """The settings snapshot stored in the PeriodicTask row's kwargs is
        what the scheduled task actually runs with, so a change to a
        setting outside the schedule fields (e.g. the selected lineup file)
        must still refresh it, not be skipped as "unchanged"."""
        monkeypatch.setattr(PluginConfig, "SCHEDULE_RECONCILE_HASH_FILE", str(tmp_path / "hash.json"))
        calls = self._count_calls(monkeypatch, _FakePeriodicTask.objects, "update_or_create")

        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00", "lineup_file": "US_Foo.json"}, logger)
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00", "lineup_file": "US_Bar.json"}, logger)

        assert len(calls) == 2
        task = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        assert json.loads(task.kwargs)["settings"]["lineup_file"] == "US_Bar.json"

    def test_repeatedly_off_only_queries_once(self, plugin, logger, fake_celery_beat, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "SCHEDULE_RECONCILE_HASH_FILE", str(tmp_path / "hash.json"))
        # Establish a schedule first so "off" actually has something to delete.
        plugin._reconcile_schedule({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}, logger)

        calls = self._count_calls(monkeypatch, _FakePeriodicTask.objects, "filter")
        plugin._reconcile_schedule({"auto_full_sync": "off"}, logger)
        plugin._reconcile_schedule({"auto_full_sync": "off"}, logger)
        plugin._reconcile_schedule({"auto_full_sync": "off"}, logger)

        assert len(calls) == 1
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows


# --- run_scheduled_full_sync: locking + status recording --------------------

class TestRunScheduledFullSyncLocking:
    """Requirement 2: skip rather than overlap when another run is in
    progress. Regression from a second round of code review on this PR:
    the first fix kept the owner token on the Plugin instance, but
    Dispatcharr creates exactly one Plugin instance per worker and calls
    run() on that same instance for every manual action, so two unrelated
    manual actions sharing that one instance could no longer be told
    apart from one operation's own nested steps - a second manual action
    was wrongly let through instead of being rejected while the first was
    still running (see TestAcquireLockReentrancy below for that regression
    in isolation).

    The owner token is now passed explicitly: run_scheduled_full_sync
    acquires the lock with owner=None (always a new, independent
    operation) and gets back a token, which it then threads through
    _do_full_sync's groups, channels, stream match, EPG match and logo
    assignment steps so each of those recognizes it and extends the same
    lock instead of acquiring its own - see _acquire_lock. An even earlier
    version did not hold the lock across those steps at all, which is the
    original self-deadlock: wrapping the call in its own acquire without
    any reentrancy produced exactly three "Operation locked" warnings from
    one single invocation, and no sync ever completed.
    """

    def test_skips_and_records_it_when_another_operation_holds_the_lock(self, plugin, logger, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(tmp_path / "op.lock"))
        monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))
        assert plugin._acquire_lock(logger)  # simulate a manual action already holding it

        do_full_sync_called = []
        monkeypatch.setattr(plugin, "_do_full_sync", lambda settings, logger, lock_owner=None: do_full_sync_called.append(True))

        result = plugin.run_scheduled_full_sync({}, logger)

        assert result == {"status": "skipped"}
        assert not do_full_sync_called  # never even attempted
        state = plugin._load_schedule_state()
        assert state["status"] == "skipped"

    def test_holds_the_lock_across_do_full_syncs_own_reacquires(self, plugin, logger, tmp_path, monkeypatch):
        """The regression test: _do_full_sync's own sub-steps reacquire the
        lock using the token passed down to them and succeed - rather than
        finding it already held by this same run and rejecting themselves.
        The lock file exists throughout, proving the outer acquire from
        run_scheduled_full_sync is the one actually holding it, and an
        inner release never removes it early."""
        lock_path = tmp_path / "op.lock"
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(lock_path))
        monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))

        acquired_count = []

        def _fake_do_full_sync(settings, logger, lock_owner=None):
            # Mimics what _do_full_sync's real sub-steps do: acquire and
            # release the lock themselves, more than once, using the
            # owner token they were handed.
            for _ in range(5):
                acquired = plugin._acquire_lock(logger, owner=lock_owner)
                assert acquired, (
                    "a step given the run's own owner token must reuse the "
                    "lock, not reject itself"
                )
                assert lock_path.exists()
                acquired_count.append(True)
                plugin._release_lock(logger, lock_owner, inherited_owner=lock_owner)
                assert lock_path.exists(), "an inner release must not remove the lock while the outer run still holds it"
            return {"status": "ok", "message": "Full Sync complete."}

        monkeypatch.setattr(plugin, "_do_full_sync", _fake_do_full_sync)

        result = plugin.run_scheduled_full_sync({}, logger)

        assert result["status"] == "ok"
        assert len(acquired_count) == 5
        assert not lock_path.exists()  # released for good once the outer run finished
        state = plugin._load_schedule_state()
        assert state["status"] == "ok"

    def test_records_failure_and_still_releases_the_lock(self, plugin, logger, tmp_path, monkeypatch):
        lock_path = tmp_path / "op.lock"
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(lock_path))
        monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))

        def _boom(settings, logger, lock_owner=None):
            raise RuntimeError("stream matching blew up")
        monkeypatch.setattr(plugin, "_do_full_sync", _boom)

        result = plugin.run_scheduled_full_sync({}, logger)

        assert result["status"] == "error"
        assert "stream matching blew up" in result["error"]
        assert not lock_path.exists()  # released even on failure
        state = plugin._load_schedule_state()
        assert state["status"] == "error"


class TestAcquireLockReentrancy:
    """_acquire_lock's owner-token mechanism, isolated from
    run_scheduled_full_sync: the behavior the three _do_apply_* steps,
    _sync_groups and _do_sync_channels all now depend on.

    Regression covered here (from the maintainer's own test on a second
    review round): Dispatcharr runs every manual action through one
    Plugin instance per worker, so a fix that stored the owner token on
    the instance (or inferred it from the current thread, which plain
    pytest never switches either) could not tell a second, independent
    manual action apart from a nested step of an operation already in
    progress - it let the second one through instead of rejecting it. The
    fix is to never infer ownership from the instance or the thread: a
    call with owner=None (the default - an ordinary action, not told by
    some outer caller that it is one of that caller's own steps) always
    generates a fresh token and never matches whatever token is already
    in the lock file, regardless of which instance or thread it runs on.
    """

    def test_a_call_with_no_owner_always_gets_a_fresh_token(self, plugin, logger, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(tmp_path / "op.lock"))
        token = plugin._acquire_lock(logger)
        assert token
        assert token != True  # noqa: E712 - must be a real token, not a bare bool

    def test_a_second_independent_call_on_the_same_instance_is_rejected(self, plugin, logger, tmp_path, monkeypatch):
        """The maintainer's own regression test, adapted to this owner-token
        design: one shared Plugin instance, two manual actions back to
        back, neither one told it is a nested step of the other. Passes on
        upstream/main (no owner concept at all) and must also pass here."""
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(tmp_path / "op.lock"))
        shared = plugin
        assert shared._acquire_lock(logger)   # action 1 holds the lock
        assert shared._acquire_lock(logger) is False  # action 2 on the same instance

    def test_a_call_given_the_holders_own_token_is_reentrant(self, plugin, logger, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(tmp_path / "op.lock"))
        token = plugin._acquire_lock(logger)
        assert plugin._acquire_lock(logger, owner=token) == token  # a nested step, given the same token

    def test_an_inner_release_does_not_unlock_for_an_outer_holder(self, plugin, logger, tmp_path, monkeypatch):
        lock_path = tmp_path / "op.lock"
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(lock_path))
        token = plugin._acquire_lock(logger)  # outer, owner=None
        assert plugin._acquire_lock(logger, owner=token)  # inner, given the outer's token
        plugin._release_lock(logger, token, inherited_owner=token)  # inner's release - it was given a token, so it is not responsible
        assert lock_path.exists(), "the outer acquire still holds it"
        plugin._release_lock(logger, token)  # outer's release - no inherited_owner, it does the actual cleanup
        assert not lock_path.exists()

    def test_reentrant_acquire_refreshes_a_near_stale_timestamp(self, plugin, logger, tmp_path, monkeypatch):
        """The staleness-related case from code review: with the lock held
        only by short-lived sub-steps, one running past
        OPERATION_LOCK_TIMEOUT_MINUTES let a second scheduled run start
        while the first was still going. A reentrant call given the
        holder's own token now refreshes the timestamp instead of being
        evaluated against it, so a long-running step no longer makes its
        own run's lock look stale to a genuinely different operation."""
        lock_path = tmp_path / "op.lock"
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(lock_path))
        token = plugin._acquire_lock(logger)

        old_time = (datetime.now() - timedelta(minutes=15)).isoformat()
        data = json.loads(lock_path.read_text())
        data["timestamp"] = old_time
        lock_path.write_text(json.dumps(data))

        assert plugin._acquire_lock(logger, owner=token)  # same token - refreshes, ignores staleness
        assert plugin._acquire_lock(logger) is False  # a genuinely different, independent call is still rejected

    def test_a_genuinely_stale_lock_is_overridden(self, plugin, logger, tmp_path, monkeypatch):
        lock_path = tmp_path / "op.lock"
        monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(lock_path))
        old_time = (datetime.now() - timedelta(minutes=20)).isoformat()
        lock_path.write_text(json.dumps({"timestamp": old_time, "action": "lineuparr", "owner": "some-other-owner"}))

        assert plugin._acquire_lock(logger)


# --- Status visibility -------------------------------------------------------

class TestScheduleStatusRow:
    """Requirement 3: off by default, and status visible via Validate
    Settings / Plugin Status."""

    def test_off_reports_off(self, plugin):
        row = plugin._schedule_status_row({"auto_full_sync": "off"})
        assert row["Value"] == "Off"
        assert row["Status"] == "OK"

    def test_default_with_no_setting_at_all_is_off(self, plugin):
        row = plugin._schedule_status_row({})
        assert row["Value"] == "Off"

    def test_scheduled_but_never_run_says_so(self, plugin, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "does_not_exist.json"))
        row = plugin._schedule_status_row({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"})
        assert "daily" in row["Value"]
        assert "has not run yet" in row["Status"]

    def test_shows_the_last_recorded_outcome(self, plugin, logger, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))
        plugin._save_schedule_state({"ran_at": "2026-09-29T03:00:00", "status": "ok", "message": ""}, logger)

        row = plugin._schedule_status_row({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"})

        assert "Last run 2026-09-29" in row["Status"]
        assert "ok" in row["Status"]

    def test_plugin_status_includes_the_schedule_when_not_off(self, plugin, logger, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "PROGRESS_FILE", str(tmp_path / "progress.json"))
        monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))
        result = plugin._plugin_status({"auto_full_sync": "daily", "auto_full_sync_time": "03:00"}, logger)
        assert "Automatic Full Sync" in result["message"]

    def test_plugin_status_omits_the_schedule_when_off(self, plugin, logger, tmp_path, monkeypatch):
        monkeypatch.setattr(PluginConfig, "PROGRESS_FILE", str(tmp_path / "progress.json"))
        monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))
        result = plugin._plugin_status({"auto_full_sync": "off"}, logger)
        assert "Automatic Full Sync" not in result["message"]


class TestReconcileCalledOnEveryAction:
    """There is no settings-changed hook in Dispatcharr's plugin API, so
    reconciliation has to piggyback on every action dispatch instead."""

    def test_run_calls_reconcile_schedule_before_dispatching(self, monkeypatch):
        plugin = Plugin.__new__(Plugin)
        calls = []
        monkeypatch.setattr(plugin, "_reconcile_schedule", lambda settings, logger: calls.append(settings))
        monkeypatch.setattr(plugin, "_plugin_status", lambda settings, logger: {"status": "ok", "message": "x"})

        plugin.run("plugin_status", {}, {"logger": logging.getLogger("test"), "settings": {"auto_full_sync": "daily"}})

        assert calls == [{"auto_full_sync": "daily"}]

    def test_a_broken_reconcile_does_not_block_the_requested_action(self, monkeypatch):
        plugin = Plugin.__new__(Plugin)

        def _boom(settings, logger):
            raise RuntimeError("schedule DB unreachable")
        monkeypatch.setattr(plugin, "_reconcile_schedule", _boom)
        monkeypatch.setattr(plugin, "_plugin_status", lambda settings, logger: {"status": "ok", "message": "fine"})

        result = plugin.run("plugin_status", {}, {"logger": logging.getLogger("test"), "settings": {}})

        assert result == {"status": "ok", "message": "fine"}


# --- Third review round: failed runs, a lock held through a long step -------

_STEPS = ("_sync_groups", "_sync_channels", "_apply_stream_match", "_apply_epg_match",
          "_apply_logo_match")


@pytest.fixture
def sched_paths(tmp_path, monkeypatch):
    """The lock and both schedule files under tmp_path, with all five steps available."""
    module = sys.modules[Plugin.__module__]
    monkeypatch.setattr(module, "_EPG_AVAILABLE", True)
    monkeypatch.setattr(module, "_LOGO_AVAILABLE", True)
    monkeypatch.setattr(PluginConfig, "OPERATION_LOCK_FILE", str(tmp_path / "op.lock"))
    monkeypatch.setattr(PluginConfig, "SCHEDULE_STATE_FILE", str(tmp_path / "sched.json"))
    monkeypatch.setattr(PluginConfig, "SCHEDULE_RECONCILE_HASH_FILE", str(tmp_path / "hash.json"))
    return tmp_path / "op.lock"


def _stub_steps(plugin, monkeypatch, **results):
    """Replace the five steps with stubs. Returns the list of steps that ran."""
    ran = []
    for name in _STEPS:
        def _step(settings, logger, lock_owner=None, _name=name):
            ran.append(_name)
            return results.get(_name, {"status": "ok", "message": "done"})
        monkeypatch.setattr(plugin, name, _step)
    monkeypatch.setattr(plugin, "_trigger_frontend_refresh", lambda logger: None)
    return ran


class TestScheduledRunRecordsFailures:
    @pytest.mark.parametrize("step", _STEPS)
    def test_a_step_that_returns_an_error_records_error(self, plugin, logger, sched_paths, monkeypatch, step):
        _stub_steps(plugin, monkeypatch, **{step: {"status": "error", "error": "it broke"}})

        result = plugin.run_scheduled_full_sync({}, logger)

        assert result["status"] == "error"
        state = plugin._load_schedule_state()
        assert state["status"] == "error"
        assert "it broke" in state["message"]
        assert not sched_paths.exists()

    @pytest.mark.parametrize("step", _STEPS[:2])
    def test_a_groups_or_channels_failure_stops_the_run(self, plugin, logger, sched_paths, monkeypatch, step):
        ran = _stub_steps(plugin, monkeypatch, **{step: {"status": "error", "error": "it broke"}})
        plugin.run_scheduled_full_sync({}, logger)
        assert ran == list(_STEPS[:_STEPS.index(step) + 1])

    def test_a_later_failure_lets_the_remaining_steps_run(self, plugin, logger, sched_paths, monkeypatch):
        ran = _stub_steps(plugin, monkeypatch,
                          _apply_stream_match={"status": "error", "error": "No streams found."})
        plugin.run_scheduled_full_sync({}, logger)
        assert ran == list(_STEPS)
        assert plugin._load_schedule_state()["message"] == "Stream matching failed: No streams found."

    def test_an_exception_in_a_step_records_error(self, plugin, logger, sched_paths, monkeypatch):
        _stub_steps(plugin, monkeypatch)

        def _boom(settings, logger, lock_owner=None):
            raise RuntimeError("stream matching blew up")
        monkeypatch.setattr(plugin, "_apply_stream_match", _boom)

        plugin.run_scheduled_full_sync({}, logger)

        state = plugin._load_schedule_state()
        assert state["status"] == "error"
        assert "stream matching blew up" in state["message"]
        assert not sched_paths.exists()

    def test_partial_channel_failures_record_warning(self, plugin, logger, sched_paths, monkeypatch):
        _stub_steps(plugin, monkeypatch,
                    _sync_channels={"status": "warning", "message": "3 failed"})
        plugin.run_scheduled_full_sync({}, logger)
        state = plugin._load_schedule_state()
        assert state["status"] == "warning"
        assert "3 failed" in state["message"]

    def test_a_clean_run_records_ok(self, plugin, logger, sched_paths, monkeypatch):
        _stub_steps(plugin, monkeypatch)
        plugin.run_scheduled_full_sync({}, logger)
        state = plugin._load_schedule_state()
        assert (state["status"], state["message"]) == ("ok", "")

    def test_a_failed_run_is_a_warning_in_status_and_validate(self, plugin, logger, sched_paths, monkeypatch):
        _stub_steps(plugin, monkeypatch, _sync_groups={"status": "error", "error": "it broke"})
        plugin.run_scheduled_full_sync({}, logger)
        row = plugin._schedule_status_row({"auto_full_sync": "daily", "auto_full_sync_timezone": "UTC"})
        assert row["Status"].startswith("WARNING: Last run ")
        assert "error - Groups failed: it broke" in row["Status"]


class TestScheduledRunInsideACeleryTask:
    """On Dispatcharr 0.34, _runs_nested is False in a Celery task unless the
    operation was started through _run_inline. The real step dispatchers have
    to run their work directly, with the run's token."""

    def test_every_step_gets_the_runs_token(self, plugin, logger, sched_paths, monkeypatch):
        module = sys.modules[Plugin.__module__]
        monkeypatch.setattr(module, "_in_celery_task", lambda: True)
        monkeypatch.setattr(plugin, "_trigger_frontend_refresh", lambda logger: None)
        ran = []
        for name in ("_sync_groups", "_do_sync_channels", "_do_apply_stream_match",
                     "_do_apply_epg_match", "_do_apply_logo_match"):
            def _work(settings, logger, lock_owner=None, _name=name):
                assert plugin._acquire_lock(logger, owner=lock_owner), _name
                plugin._release_lock(logger, lock_owner, inherited_owner=lock_owner)
                ran.append(_name)
                return {"status": "ok", "message": "done"}
            monkeypatch.setattr(plugin, name, _work)

        result = plugin.run_scheduled_full_sync({}, logger)

        assert result["status"] == "ok", result
        assert len(ran) == 5


def _age_lock(path, minutes):
    data = json.loads(path.read_text())
    data["timestamp"] = (datetime.now() - timedelta(minutes=minutes)).isoformat()
    path.write_text(json.dumps(data))


class TestLockDuringALongStep:
    def test_a_long_running_sync_is_not_taken_over(self, plugin, logger, sched_paths, monkeypatch):
        """A step that outlasts the timeout: its progress updates keep the lock
        fresh, so a manual action is still refused."""
        module = sys.modules[Plugin.__module__]
        monkeypatch.setattr(module, "save_progress_atomic", lambda *a: None)
        clock = [1000.0]
        monkeypatch.setattr(module.time, "time", lambda: clock[0])
        _stub_steps(plugin, monkeypatch)
        manual = []

        def _long_stream_match(settings, logger, lock_owner=None):
            progress = module.ProgressTracker(
                100, "apply_stream_match", logger,
                keep_alive=lambda: plugin._refresh_lock(lock_owner, logger))
            # The lock was last written longer ago than the timeout.
            _age_lock(sched_paths, PluginConfig.OPERATION_LOCK_TIMEOUT_MINUTES + 5)
            clock[0] += PluginConfig.LOCK_REFRESH_SECONDS + 1
            progress.update()
            manual.append(plugin._acquire_lock(logger))
            return {"status": "ok", "message": "done"}
        monkeypatch.setattr(plugin, "_apply_stream_match", _long_stream_match)

        plugin.run_scheduled_full_sync({}, logger)

        assert manual == [False]

    @pytest.mark.parametrize("method", [
        "_do_sync_channels", "_do_apply_stream_match", "_do_apply_epg_match", "_do_apply_logo_match",
    ])
    def test_every_long_loop_refreshes_the_lock(self, method):
        import inspect
        assert "keep_alive=lambda: self._refresh_lock(lock, logger)" in inspect.getsource(getattr(Plugin, method))

    def test_release_leaves_a_lock_that_another_owner_holds(self, plugin, logger, sched_paths):
        first = plugin._acquire_lock(logger)
        _age_lock(sched_paths, PluginConfig.OPERATION_LOCK_TIMEOUT_MINUTES + 5)
        second = plugin._acquire_lock(logger)  # takes over the stale lock
        assert second and second != first

        plugin._release_lock(logger, first)
        assert json.loads(sched_paths.read_text())["owner"] == second
        plugin._release_lock(logger, second)
        assert not sched_paths.exists()

    def test_refresh_does_not_touch_another_owners_lock(self, plugin, logger, sched_paths):
        plugin._acquire_lock(logger)
        before = sched_paths.read_text()
        plugin._refresh_lock("someone-else", logger)
        assert sched_paths.read_text() == before

    def test_refresh_does_not_recreate_a_released_lock(self, plugin, logger, sched_paths):
        token = plugin._acquire_lock(logger)
        plugin._release_lock(logger, token)
        plugin._refresh_lock(token, logger)
        assert not sched_paths.exists()


class TestInactiveScheduleShowsInStatus:
    @pytest.mark.parametrize("settings, expected", [
        ({"auto_full_sync": "daily", "auto_full_sync_time": "25:00"}, "invalid Sync Time"),
        ({"auto_full_sync": "daily", "auto_full_sync_timezone": "Mars/Olympus"}, "unrecognized Time Zone"),
        ({"auto_full_sync": "custom", "auto_full_sync_cron": "0 3 *"}, "must have exactly 5 fields"),
    ])
    def test_invalid_settings(self, plugin, sched_paths, settings, expected):
        settings = {"auto_full_sync_timezone": "UTC", **settings}
        row = plugin._schedule_status_row(settings)
        assert row["Status"].startswith("WARNING: not active - ")
        assert expected in row["Status"]

    def test_invalid_settings_remove_the_previous_schedule(self, plugin, logger, sched_paths, fake_celery_beat):
        good = {"auto_full_sync": "daily", "auto_full_sync_time": "03:00",
                "auto_full_sync_timezone": "UTC"}
        plugin._reconcile_schedule(good, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME in _FakePeriodicTask._rows

        plugin._reconcile_schedule({**good, "auto_full_sync_time": "nope"}, logger)
        assert PluginConfig.SCHEDULE_TASK_NAME not in _FakePeriodicTask._rows

        plugin._reconcile_schedule(good, logger)  # corrected: it comes back
        assert PluginConfig.SCHEDULE_TASK_NAME in _FakePeriodicTask._rows
        assert "not active" not in plugin._schedule_status_row(good)["Status"]

    def test_a_schedule_that_could_not_be_created(self, plugin, logger, sched_paths, fake_celery_beat, monkeypatch):
        def _fail(*a, **k):
            raise RuntimeError("database is down")
        monkeypatch.setattr(_FakePeriodicTask.objects, "update_or_create", staticmethod(_fail))
        settings = {"auto_full_sync": "daily", "auto_full_sync_timezone": "UTC"}

        with pytest.raises(RuntimeError):
            plugin._reconcile_schedule(settings, logger)

        row = plugin._schedule_status_row(settings)
        assert "not active - could not create the schedule: database is down" in row["Status"]

    def test_a_problem_comes_first_in_the_status_message(self, plugin, logger, sched_paths, monkeypatch):
        module = sys.modules[Plugin.__module__]
        monkeypatch.setattr(module, "build_status_message", lambda progress: "x" * 400)
        reply = plugin._plugin_status({"auto_full_sync": "daily", "auto_full_sync_time": "nope",
                                       "auto_full_sync_timezone": "UTC"}, logger)
        assert reply["message"].startswith("Automatic Full Sync (")


class TestLastRunTimeZone:
    """The status row sits beside a schedule in the configured zone, so the
    last run time must be in that zone too, and say which one it is."""

    SETTINGS = {"auto_full_sync": "daily", "auto_full_sync_timezone": "America/New_York"}

    def test_it_is_shown_in_the_configured_zone(self, plugin, logger, sched_paths, monkeypatch):
        from datetime import timezone
        from zoneinfo import ZoneInfo
        progress_status = sys.modules[Plugin.__module__.rsplit(".", 1)[0] + ".progress_status"]
        monkeypatch.setattr(progress_status, "_display_tz", lambda: ZoneInfo("America/New_York"))
        # 15:15 UTC, written the way the run writes it: naive, in the process clock.
        instant = datetime(2026, 11, 28, 15, 15, tzinfo=timezone.utc).timestamp()
        saved = datetime.fromtimestamp(instant).isoformat()
        plugin._save_schedule_state({"ran_at": saved, "status": "ok", "message": ""}, logger)

        row = plugin._schedule_status_row(self.SETTINGS)

        assert row["Status"] == "Last run 2026-11-28 10:15 EST: ok"

    def test_an_unreadable_time_is_shown_as_saved(self, plugin, logger, sched_paths):
        plugin._save_schedule_state({"ran_at": "not a time", "status": "ok", "message": ""}, logger)
        assert plugin._schedule_status_row(self.SETTINGS)["Status"] == "Last run not a time: ok"


# --- Fourth review round: a schedule that looks fine but never runs ----------

def _crontab_at(when, tz=None, **fields):
    """The parts of Celery's parsed crontab that the status reads, for a
    schedule due at the minute of `when`, every day unless `fields` says so."""
    from datetime import timezone
    local = when.astimezone(tz or timezone.utc)
    return types.SimpleNamespace(**{
        "tz": tz or timezone.utc, "minute": {local.minute}, "hour": {local.hour},
        "day_of_month": set(range(1, 32)), "month_of_year": set(range(1, 13)),
        "day_of_week": set(range(7)), **fields,
    })


class TestScheduleThatNeverRuns:
    SETTINGS = {"auto_full_sync": "daily", "auto_full_sync_time": "03:00",
                "auto_full_sync_timezone": "UTC"}

    @pytest.fixture
    def scheduled(self, plugin, logger, sched_paths, fake_celery_beat):
        """A schedule that reconcile has created. Returns its row."""
        plugin._reconcile_schedule(self.SETTINGS, logger)
        row = _FakePeriodicTask._rows[PluginConfig.SCHEDULE_TASK_NAME]
        row.total_run_count, row.last_run_at = 0, None
        return row

    def _status(self, plugin):
        return plugin._schedule_status_row(self.SETTINGS)["Status"]

    def _send(self, row, seconds_ago):
        from datetime import timezone
        row.total_run_count += 1
        row.last_run_at = datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)
        row.schedule = _crontab_at(row.last_run_at)

    def _reenable(self, row, seconds_ago):
        """What Dispatcharr writes when the plugin is switched off and on:
        last_run_at becomes the time of the switch and the run count stays."""
        from datetime import timezone
        row.last_run_at = datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)

    def _record(self, plugin, logger, seconds_ago, status="ok", **extra):
        ran_at = (datetime.now() - timedelta(seconds=seconds_ago)).isoformat()
        plugin._save_schedule_state({"ran_at": ran_at, "status": status, "message": "", **extra}, logger)

    def test_a_new_schedule_is_ok(self, plugin, scheduled):
        assert self._status(plugin) == "OK (has not run yet)"

    def test_a_row_deleted_outside_the_plugin(self, plugin, logger, scheduled):
        self._record(plugin, logger, 3600)
        _FakePeriodicTask._rows.clear()
        assert self._status(plugin).startswith("WARNING: not active - the schedule was removed")

    def test_a_disabled_row(self, plugin, scheduled):
        scheduled.enabled = False
        assert self._status(plugin).startswith("WARNING: not active")

    def test_sent_but_never_recorded(self, plugin, scheduled):
        self._send(scheduled, 3600)
        assert "sent but never recorded - restart" in self._status(plugin)

    def test_a_later_run_that_was_lost(self, plugin, logger, scheduled):
        self._record(plugin, logger, 90000)
        self._send(scheduled, 3600)
        assert "sent but never recorded" in self._status(plugin)

    def test_a_run_just_sent_is_given_time_to_arrive(self, plugin, scheduled):
        self._send(scheduled, 5)
        assert self._status(plugin) == "OK (has not run yet)"

    def test_a_run_that_arrived(self, plugin, logger, scheduled):
        self._send(scheduled, 3600)
        self._record(plugin, logger, 3598)
        assert self._status(plugin).endswith(": ok")

    def test_last_run_at_without_a_send_is_not_a_lost_run(self, plugin, scheduled):
        self._send(scheduled, 3600)
        scheduled.total_run_count = 0
        assert self._status(plugin) == "OK (has not run yet)"

    def test_switching_the_plugin_off_and_on_is_not_a_lost_run(self, plugin, logger, scheduled):
        self._send(scheduled, 10 * 3600)
        self._record(plugin, logger, 10 * 3600 - 2)
        self._reenable(scheduled, 3600)
        assert self._status(plugin).endswith(": ok")

    def test_a_run_lost_after_the_plugin_was_switched_off_and_on(self, plugin, logger, scheduled):
        self._record(plugin, logger, 30 * 3600)
        self._reenable(scheduled, 10 * 3600)
        self._send(scheduled, 3600)
        assert "sent but never recorded" in self._status(plugin)

    def test_a_schedule_that_cannot_be_read_does_not_raise(self, plugin, scheduled):
        self._send(scheduled, 3600)
        scheduled.schedule = None
        assert self._status(plugin) == "OK (has not run yet)"

    @pytest.mark.parametrize("sent, fields, expected", [
        ("2026-12-13T09:00:02+00:00", {}, True),                        # 03:00:02 in Chicago
        ("2026-12-13T09:01:01+00:00", {}, True),                        # sent a little late
        ("2026-12-13T09:05:00+00:00", {}, False),
        ("2026-12-13T08:59:59+00:00", {}, False),                       # before it was due
        ("2026-12-13T03:00:02+00:00", {}, False),                       # 03:00 UTC is not 03:00 there
        ("2026-12-13T09:00:02+00:00", {"day_of_week": {0}}, True),      # a Sunday, which cron calls 0
        ("2026-12-13T09:00:02+00:00", {"day_of_week": {1}}, False),
        ("2026-12-13T09:00:02+00:00", {"day_of_month": {14}}, False),
        ("2026-12-13T09:00:02+00:00", {"month_of_year": {11}}, False),
    ])
    def test_only_a_scheduled_minute_counts_as_a_send(self, plugin, sent, fields, expected):
        from datetime import timezone
        chicago = timezone(timedelta(hours=-6))
        due = datetime(2026, 12, 13, 3, 0, tzinfo=chicago)
        row = types.SimpleNamespace(
            last_run_at=datetime.fromisoformat(sent), schedule=_crontab_at(due, chicago, **fields))
        assert plugin._sent_on_schedule(row) is expected

    def test_a_run_in_progress(self, plugin, logger, scheduled):
        token = plugin._acquire_lock(logger)
        self._send(scheduled, 3600)
        self._record(plugin, logger, 3600, status="running", owner=token)
        assert self._status(plugin).startswith("Running since ")

    @pytest.mark.parametrize("lock", ["released", "stale", "taken by another"])
    def test_a_running_record_without_its_lock_did_not_finish(self, plugin, logger, sched_paths, scheduled, lock):
        token = plugin._acquire_lock(logger)
        self._record(plugin, logger, 3600, status="running", owner=token)
        if lock == "stale":
            _age_lock(sched_paths, PluginConfig.OPERATION_LOCK_TIMEOUT_MINUTES + 5)
        else:
            plugin._release_lock(logger, token)
            if lock == "taken by another":
                assert plugin._acquire_lock(logger)
        assert self._status(plugin).startswith("WARNING: Last run ")
        assert "did not finish" in self._status(plugin)

    def test_the_run_records_running_while_it_holds_the_lock(self, plugin, logger, scheduled, monkeypatch):
        seen = []
        _stub_steps(plugin, monkeypatch)

        def _look(settings, logger, lock_owner=None):
            seen.append(self._status(plugin))
            return {"status": "ok", "message": "done"}
        monkeypatch.setattr(plugin, "_sync_groups", _look)

        plugin.run_scheduled_full_sync(self.SETTINGS, logger)

        assert seen[0].startswith("Running since ")
        assert self._status(plugin).endswith(": ok")


def test_the_help_text_says_to_restart():
    import inspect
    source = inspect.getsource(sys.modules[Plugin.__module__])
    assert "restart the Dispatcharr container once before relying on the schedule" in source
