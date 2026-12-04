"""Regression tests for Calibre InterfaceAction job dispatch in action.py."""

from __future__ import annotations

import importlib
import sys
import types
from typing import Any
from unittest.mock import MagicMock


def _install_calibre_stubs(monkeypatch: Any) -> dict[str, Any]:
    """Install minimal calibre and qt.core stubs so action.py can be imported in pytest."""
    recorded: dict[str, Any] = {}

    calibre_mod = types.ModuleType("calibre")
    gui2_mod = types.ModuleType("calibre.gui2")
    actions_mod = types.ModuleType("calibre.gui2.actions")
    threaded_jobs_mod = types.ModuleType("calibre.gui2.threaded_jobs")
    utils_mod = types.ModuleType("calibre.utils")
    config_mod = types.ModuleType("calibre.utils.config")
    qt_mod = types.ModuleType("qt")
    qt_core_mod = types.ModuleType("qt.core")

    class _FakeJSONConfig(dict):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name
            self.defaults: dict[str, Any] = {}

        def get(self, key: str, default: Any = None) -> Any:
            if key in self:
                return self[key]
            return self.defaults.get(key, default)

    class _FakeThreadedJob:
        def __init__(
            self,
            type_: str,
            description: str,
            func: Any,
            args: tuple[Any, ...],
            kwargs: dict[str, Any],
            callback: Any,
            max_concurrent_count: int = 1,
            killable: bool = True,
            log: Any = None,
        ) -> None:
            self.type = type_
            self.description = description
            self.func = func
            self.args = args
            self.kwargs = kwargs
            self.callback = callback
            self.max_concurrent_count = max_concurrent_count
            self.killable = killable
            self.log = log

    class _FakeInterfaceAction:
        def __init__(self, gui: Any = None) -> None:
            self.gui = gui

    class _FakeToolButton:
        class ToolButtonPopupMode:
            MenuButtonPopup = 1

    class _DummyWidget:
        pass

    gui2_mod.Dispatcher = lambda fn, **kw: fn
    gui2_mod.error_dialog = MagicMock()
    gui2_mod.info_dialog = MagicMock()
    gui2_mod.warning_dialog = MagicMock()
    actions_mod.InterfaceAction = _FakeInterfaceAction
    threaded_jobs_mod.ThreadedJob = _FakeThreadedJob
    config_mod.JSONConfig = _FakeJSONConfig

    for attr in (
        "QAbstractItemView",
        "QCheckBox",
        "QComboBox",
        "QDialog",
        "QDialogButtonBox",
        "QFormLayout",
        "QGroupBox",
        "QHBoxLayout",
        "QHeaderView",
        "QIcon",
        "QLabel",
        "QLineEdit",
        "QMenu",
        "QPixmap",
        "QPushButton",
        "QSpinBox",
        "QTableWidget",
        "QTableWidgetItem",
        "QVBoxLayout",
        "QWidget",
    ):
        setattr(qt_core_mod, attr, _DummyWidget)
    qt_core_mod.QToolButton = _FakeToolButton

    for name, mod in (
        ("calibre", calibre_mod),
        ("calibre.gui2", gui2_mod),
        ("calibre.gui2.actions", actions_mod),
        ("calibre.gui2.threaded_jobs", threaded_jobs_mod),
        ("calibre.utils", utils_mod),
        ("calibre.utils.config", config_mod),
        ("qt", qt_mod),
        ("qt.core", qt_core_mod),
    ):
        monkeypatch.setitem(sys.modules, name, mod)

    # Force fresh import of config and action using the stubbed calibre modules
    for mod_name in ("crosspoint_sync.config", "crosspoint_sync.action"):
        monkeypatch.delitem(sys.modules, mod_name, raising=False)

    recorded["ThreadedJob"] = _FakeThreadedJob
    return recorded


def test_start_sync_dispatches_via_run_threaded_job(monkeypatch: Any) -> None:
    stubs = _install_calibre_stubs(monkeypatch)
    action_mod = importlib.import_module("crosspoint_sync.action")
    config_mod = importlib.import_module("crosspoint_sync.config")

    config_mod.prefs["username"] = "alice"
    config_mod.prefs["auth_key"] = "a" * 32
    config_mod.prefs["col_percent"] = "#cp_percent"

    db_new_api = MagicMock()
    db_new_api.field_metadata.custom_field_metadata.return_value = {
        "#cp_percent": {"datatype": "float", "display": {}}
    }
    db_new_api.field_for.side_effect = lambda field, book_id: {
        "title": "Dune",
        "authors": ("Frank Herbert",),
        "#cp_percent": None,
    }[field]
    db_new_api.formats.return_value = ()

    gui = MagicMock()
    gui.current_db.new_api = db_new_api
    # Mimic Calibre's JobManager.run_job(done, name, ...) rejecting a single job arg
    gui.job_manager.run_job.side_effect = TypeError(
        "JobManager.run_job() missing 1 required positional argument: 'name'"
    )

    action = action_mod.CrossPointSyncAction(gui)
    action._start_sync([1], label="Syncing all books with CrossPoint Sync")

    gui.job_manager.run_job.assert_not_called()
    gui.job_manager.run_threaded_job.assert_called_once()
    dispatched_job = gui.job_manager.run_threaded_job.call_args.args[0]
    assert isinstance(dispatched_job, stubs["ThreadedJob"])
    assert dispatched_job.type == "crosspoint_sync"
    assert dispatched_job.description == "Syncing all books with CrossPoint Sync"
    assert dispatched_job.func is action_mod._run_sync_job
    gui.status_bar.show_message.assert_called_once_with(
        "Syncing all books with CrossPoint Sync", 5000
    )


def test_build_column_mapping_extracts_number_format(monkeypatch: Any) -> None:
    _install_calibre_stubs(monkeypatch)
    config_mod = importlib.import_module("crosspoint_sync.config")
    config_mod.prefs["col_percent"] = "#percentread"

    db_new_api = MagicMock()
    db_new_api.field_metadata.custom_field_metadata.return_value = {
        "#percentread": {
            "datatype": "float",
            "display": {"number_format": "{0:.0%}"},
        }
    }

    mapping = config_mod.build_column_mapping_from_db(db_new_api, config_mod.prefs)
    assert mapping.percent is not None
    assert mapping.percent.lookup_name == "#percentread"
    assert mapping.percent.datatype == "float"
    assert mapping.percent.number_format == "{0:.0%}"


def test_on_sync_finished_auto_undismisses_matched_book_and_updates_db(
    monkeypatch: Any,
) -> None:
    _install_calibre_stubs(monkeypatch)
    action_mod = importlib.import_module("crosspoint_sync.action")
    config_mod = importlib.import_module("crosspoint_sync.config")
    from crosspoint_sync.dismissals import add_dismissed_book_ids, get_dismissed_book_ids
    from crosspoint_sync.sync_engine import BookSyncOutcome, SyncReport

    add_dismissed_book_ids(config_mod.prefs, "lib-1", [10, 20])

    db_new_api = MagicMock()
    db_new_api.library_id = "lib-1"
    gui = MagicMock()
    gui.current_db.new_api = db_new_api

    dialog_calls: list[tuple[Any, Any, str]] = []

    class _FakeSummaryDialog:
        def __init__(self, parent: Any, report: Any, library_id: str = "") -> None:
            dialog_calls.append((parent, report, library_id))

        def exec(self) -> int:
            return 0

    monkeypatch.setattr(action_mod, "SyncSummaryDialog", _FakeSummaryDialog)

    report = SyncReport(
        total_books=2,
        matched_count=1,
        updated_count=1,
        unmatched_count=1,
        outcomes=[
            BookSyncOutcome(
                book_id=10,
                title="Previously Dismissed",
                matched=True,
                updated=True,
                method="partial_md5",
                percentage=0.4,
                updates={"#pct": 40.0},
            ),
            BookSyncOutcome(
                book_id=20,
                title="Still Unmatched",
                matched=False,
                updated=False,
            ),
        ],
        field_updates={"#pct": {10: 40.0}},
    )

    job = MagicMock()
    job.failed = False
    job.result = report

    action = action_mod.CrossPointSyncAction(gui)
    action._on_sync_finished(job)

    # Book 10 matched, so it synced normally and was removed from dismissed set;
    # Book 20 stayed dismissed.
    db_new_api.set_field.assert_called_once_with("#pct", {10: 40.0})
    assert get_dismissed_book_ids(config_mod.prefs, "lib-1") == {20}
    assert len(dialog_calls) == 1
    assert dialog_calls[0][2] == "lib-1"
