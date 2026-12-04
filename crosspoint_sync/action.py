"""Calibre InterfaceAction, background ThreadedJob runner, and summary dialog."""

from __future__ import annotations

from typing import Any, Optional

from calibre.gui2 import Dispatcher, error_dialog, info_dialog, warning_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.gui2.threaded_jobs import ThreadedJob
from qt.core import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QIcon,
    QLabel,
    QMenu,
    QPixmap,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
)

from .client import DEFAULT_SERVER_URL, DEFAULT_TIMEOUT, CrossPointSyncClient
from .config import build_column_mapping_from_db, get_match_options, prefs
from .dismissals import (
    add_dismissed_book_ids,
    filter_report_outcomes,
    get_dismissed_book_ids,
    is_unmatched_outcome,
    remove_dismissed_book_ids,
)
from .formatter import ColumnMapping
from .hashing import normalize_md5_hex
from .matcher import CalibreBook, MatchOptions
from .sync_engine import BookSyncOutcome, SyncReport, run_sync


def _run_sync_job(
    server_url: str,
    username: str,
    auth_key: str,
    timeout: int,
    books: list[CalibreBook],
    mapping: ColumnMapping,
    options: MatchOptions,
    log: Any = None,
    abort: Any = None,
    notifications: Any = None,
) -> SyncReport:
    """Worker function executed inside Calibre's ThreadedJob."""
    client = CrossPointSyncClient(
        server_url=server_url,
        username=username,
        auth_key=auth_key,
        timeout=timeout,
    )

    def _progress(fraction: float, message: str) -> None:
        if notifications is not None:
            notifications.put((fraction, message))
        if log is not None:
            log(message)

    def _abort_check() -> bool:
        return bool(abort is not None and abort.is_set())

    return run_sync(
        client=client,
        books=books,
        mapping=mapping,
        options=options,
        progress_callback=_progress,
        abort_check=_abort_check,
    )


class SyncSummaryDialog(QDialog):
    """Dialog summarizing the results of a CrossPoint Sync run."""

    def __init__(
        self,
        parent: Any,
        report: SyncReport,
        library_id: str = "",
        config: Any = prefs,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("CrossPoint Sync Summary")
        self.resize(760, 480)

        self._report = report
        self._library_id = str(library_id or "")
        self._config = config

        dismissed_ids = get_dismissed_book_ids(self._config, self._library_id)
        self._visible_outcomes, self._hidden_dismissed_count = filter_report_outcomes(
            report.outcomes,
            dismissed_ids,
        )

        layout = QVBoxLayout(self)

        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.table = QTableWidget(len(self._visible_outcomes), 5, self)
        self.table.setHorizontalHeaderLabels(
            ["Book", "Result", "Progress", "Match Method", "Details"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._update_dismiss_buttons)

        for row_idx, outcome in enumerate(self._visible_outcomes):
            self._populate_row(row_idx, outcome)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)

        layout.addWidget(self.table)

        footer = QHBoxLayout()
        self.dismiss_selected_btn = QPushButton("Dismiss Selected")
        self.dismiss_selected_btn.clicked.connect(self._on_dismiss_selected)
        footer.addWidget(self.dismiss_selected_btn)

        self.dismiss_all_btn = QPushButton("Dismiss All Unmatched")
        self.dismiss_all_btn.clicked.connect(self._on_dismiss_all_unmatched)
        footer.addWidget(self.dismiss_all_btn)

        footer.addStretch()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        buttons.accepted.connect(self.accept)
        footer.addWidget(buttons)

        layout.addLayout(footer)

        self._update_summary_label()
        self._update_dismiss_buttons()

    def _populate_row(self, row_idx: int, outcome: BookSyncOutcome) -> None:
        if outcome.error:
            result_label = "Error"
            details = outcome.error
        elif outcome.updated:
            result_label = "Updated"
            details = ", ".join(f"{k}={v}" for k, v in outcome.updates.items())
        elif outcome.matched:
            result_label = "Unchanged"
            details = "Already up to date"
        else:
            result_label = "Unmatched"
            details = "No matching progress on server"

        if outcome.percentage is not None:
            clamped_pct = max(0.0, min(1.0, float(outcome.percentage)))
            pct_str = f"{round(clamped_pct * 100.0, 1)}%"
        else:
            pct_str = "—"

        self.table.setItem(row_idx, 0, QTableWidgetItem(outcome.title))
        self.table.setItem(row_idx, 1, QTableWidgetItem(result_label))
        self.table.setItem(row_idx, 2, QTableWidgetItem(pct_str))
        self.table.setItem(row_idx, 3, QTableWidgetItem(outcome.method or "—"))
        self.table.setItem(row_idx, 4, QTableWidgetItem(details))

    def _visible_unmatched_count(self) -> int:
        return sum(1 for o in self._visible_outcomes if is_unmatched_outcome(o))

    def _selected_unmatched_rows(self) -> list[int]:
        sel_model = self.table.selectionModel()
        if sel_model is None:
            return []
        rows: list[int] = []
        for idx in sel_model.selectedRows():
            row = idx.row()
            if 0 <= row < len(self._visible_outcomes) and is_unmatched_outcome(
                self._visible_outcomes[row]
            ):
                rows.append(row)
        return sorted(set(rows))

    def _update_summary_label(self) -> None:
        report = self._report
        mode_note = (
            " (via KOSync fallback)"
            if report.used_kosync_fallback
            else f" ({report.server_records_fetched} records on server)"
        )
        status_prefix = "Sync aborted. " if report.aborted else ""
        visible_unmatched = self._visible_unmatched_count()
        unmatched_part = f"Unmatched: {visible_unmatched}"
        if self._hidden_dismissed_count > 0:
            unmatched_part += f" ({self._hidden_dismissed_count} dismissed hidden)"

        summary_text = (
            f"{status_prefix}Processed {report.total_books} book(s){mode_note}:\n"
            f"Matched: {report.matched_count}   |   "
            f"Updated: {report.updated_count}   |   "
            f"Unchanged: {report.unchanged_count}   |   "
            f"{unmatched_part}   |   "
            f"Errors: {report.error_count}"
        )
        self.summary_label.setText(summary_text)

    def _update_dismiss_buttons(self) -> None:
        can_persist = bool(self._library_id)
        self.dismiss_selected_btn.setEnabled(
            can_persist and bool(self._selected_unmatched_rows())
        )
        self.dismiss_all_btn.setEnabled(
            can_persist and self._visible_unmatched_count() > 0
        )

    def _dismiss_rows(self, row_indices: list[int]) -> None:
        if not row_indices or not self._library_id:
            return
        book_ids = [self._visible_outcomes[row].book_id for row in row_indices]
        add_dismissed_book_ids(self._config, self._library_id, book_ids)
        for row in sorted(row_indices, reverse=True):
            self.table.removeRow(row)
            del self._visible_outcomes[row]
        self._hidden_dismissed_count += len(row_indices)
        self._update_summary_label()
        self._update_dismiss_buttons()

    def _on_dismiss_selected(self) -> None:
        self._dismiss_rows(self._selected_unmatched_rows())

    def _on_dismiss_all_unmatched(self) -> None:
        rows = [
            idx
            for idx, outcome in enumerate(self._visible_outcomes)
            if is_unmatched_outcome(outcome)
        ]
        self._dismiss_rows(rows)


class CrossPointSyncAction(InterfaceAction):
    """Toolbar and menu action for CrossPoint Sync."""

    name = "CrossPoint Sync"
    action_spec = (
        "CrossPoint Sync",
        None,
        "Sync reading progress from CrossPoint Sync into Calibre custom columns",
        None,
    )
    popup_type = QToolButton.ToolButtonPopupMode.MenuButtonPopup
    action_type = "current"

    def genesis(self) -> None:
        icon = self._load_icon()
        if icon is not None:
            self.qaction.setIcon(icon)

        self.menu = QMenu(self.gui)
        self.qaction.setMenu(self.menu)
        self.qaction.triggered.connect(self.sync_all_books)

        self.create_menu_action(
            self.menu,
            "crosspoint_sync_all",
            "Sync all books in library",
            description="Pull reading progress for every book in the current library",
            triggered=self.sync_all_books,
        )
        self.create_menu_action(
            self.menu,
            "crosspoint_sync_selected",
            "Sync selected books",
            description="Pull reading progress for the currently selected books",
            triggered=self.sync_selected_books,
        )
        self.menu.addSeparator()
        self.create_menu_action(
            self.menu,
            "crosspoint_sync_configure",
            "Configure CrossPoint Sync...",
            description="Configure server URL, credentials, and custom column mappings",
            triggered=self.show_configuration,
        )

    def _load_icon(self) -> Optional[QIcon]:
        try:
            # Calibre injects get_icons into plugin modules at load time
            return get_icons("images/icon.png", "CrossPoint Sync")  # type: ignore[name-defined]
        except Exception:
            pass
        try:
            resources = self.interface_action_base_plugin.load_resources(
                ["images/icon.png"]
            )
            raw = resources.get("images/icon.png")
            if raw:
                pixmap = QPixmap()
                if pixmap.loadFromData(raw):
                    return QIcon(pixmap)
        except Exception:
            pass
        return None

    def apply_settings(self) -> None:
        """Called after plugin configuration is saved."""

    def show_configuration(self) -> None:
        self.interface_action_base_plugin.do_user_config(self.gui)

    def sync_all_books(self) -> None:
        db = self.gui.current_db.new_api
        book_ids = list(db.all_book_ids())
        if not book_ids:
            info_dialog(
                self.gui,
                "CrossPoint Sync",
                "There are no books in the current Calibre library.",
                show=True,
            )
            return
        self._start_sync(book_ids, label="Syncing all books with CrossPoint Sync")

    def sync_selected_books(self) -> None:
        rows = self.gui.library_view.selectionModel().selectedRows()
        if not rows:
            warning_dialog(
                self.gui,
                "No Books Selected",
                "Please select one or more books in Calibre before syncing selected books.",
                show=True,
            )
            return
        book_ids = list(map(self.gui.library_view.model().id, rows))
        self._start_sync(
            book_ids,
            label=f"Syncing {len(book_ids)} selected book(s) with CrossPoint Sync",
        )

    def _start_sync(self, book_ids: list[int], label: str) -> None:
        username = (prefs.get("username") or "").strip()
        auth_key = normalize_md5_hex(prefs.get("auth_key")) or ""
        if not username or not auth_key:
            warning_dialog(
                self.gui,
                "CrossPoint Sync Not Configured",
                "Please configure your CrossPoint Sync username and password first.",
                show=True,
            )
            self.show_configuration()
            return

        db = self.gui.current_db.new_api
        mapping = build_column_mapping_from_db(db, prefs)
        if not mapping.configured_columns():
            warning_dialog(
                self.gui,
                "No Custom Columns Mapped",
                "Please map at least one custom column in CrossPoint Sync settings "
                "before syncing.",
                show=True,
            )
            self.show_configuration()
            return

        books = self._snapshot_books(db, book_ids, mapping)
        options = get_match_options(prefs)

        job = ThreadedJob(
            "crosspoint_sync",
            label,
            _run_sync_job,
            (
                prefs.get("server_url") or DEFAULT_SERVER_URL,
                username,
                auth_key,
                int(prefs.get("timeout") or DEFAULT_TIMEOUT),
                books,
                mapping,
                options,
            ),
            {},
            Dispatcher(self._on_sync_finished),
            killable=True,
        )
        self.gui.job_manager.run_threaded_job(job)
        self.gui.status_bar.show_message(label, 5000)

    def _snapshot_books(
        self,
        db: Any,
        book_ids: list[int],
        mapping: ColumnMapping,
    ) -> list[CalibreBook]:
        """Collect thread-safe CalibreBook snapshots on the GUI thread."""
        configured_cols = [c.lookup_name for c in mapping.configured_columns()]
        doc_hash_col = mapping.doc_hash.lookup_name if mapping.doc_hash else None
        books: list[CalibreBook] = []

        for book_id in book_ids:
            title = db.field_for("title", book_id) or f"Book #{book_id}"
            authors = tuple(db.field_for("authors", book_id) or ())
            formats = db.formats(book_id, verify_formats=False) or ()
            fmt_paths: list[tuple[str, str]] = []
            for fmt in formats:
                path = db.format_abspath(book_id, fmt)
                if path:
                    fmt_paths.append((fmt, path))

            existing_values: dict[str, Any] = {}
            for col_name in configured_cols:
                existing_values[col_name] = db.field_for(col_name, book_id)

            cached_hash = (
                existing_values.get(doc_hash_col) if doc_hash_col is not None else None
            )

            books.append(
                CalibreBook(
                    book_id=book_id,
                    title=str(title),
                    authors=tuple(str(a) for a in authors),
                    format_paths=tuple(fmt_paths),
                    cached_doc_hash=str(cached_hash) if cached_hash else None,
                    existing_values=existing_values,
                )
            )
        return books

    def _on_sync_finished(self, job: ThreadedJob) -> None:
        if job.failed:
            self.gui.job_exception(job, dialog_title="CrossPoint Sync Failed")
            return

        report: Optional[SyncReport] = job.result
        if report is None:
            error_dialog(
                self.gui,
                "CrossPoint Sync Failed",
                "Sync job returned no result.",
                show=True,
            )
            return

        db = self.gui.current_db.new_api
        library_id = str(getattr(db, "library_id", "") or "")

        matched_ids = [o.book_id for o in report.outcomes if o.matched]
        if library_id and matched_ids:
            remove_dismissed_book_ids(prefs, library_id, matched_ids)

        if report.field_updates:
            for col_name, book_value_map in report.field_updates.items():
                db.set_field(col_name, book_value_map)
            self.gui.library_view.model().refresh_ids(list(report.updated_book_ids))
            self.gui.tags_view.recount()

        self.gui.status_bar.show_message(
            f"CrossPoint Sync finished: {report.updated_count} updated, "
            f"{report.matched_count} matched.",
            6000,
        )
        dialog = SyncSummaryDialog(self.gui, report, library_id=library_id)
        dialog.exec()
