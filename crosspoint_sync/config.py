"""Configuration storage and Qt6 settings dialog for CrossPoint Sync."""

from __future__ import annotations

from typing import Any, Optional

from calibre.gui2 import error_dialog, info_dialog
from calibre.utils.config import JSONConfig
from qt.core import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .client import (
    DEFAULT_SERVER_URL,
    DEFAULT_TIMEOUT,
    AuthenticationError,
    CrossPointSyncClient,
    CrossPointSyncError,
    normalize_server_url,
)
from .dismissals import (
    PREF_KEY as DISMISSED_UNMATCHED_KEY,
    clear_dismissed_book_ids,
    get_dismissed_book_ids,
)
from .formatter import ColumnMapping, ColumnSpec
from .hashing import normalize_md5_hex, password_md5
from .matcher import MatchOptions

prefs = JSONConfig("plugins/crosspoint_sync")

prefs.defaults["server_url"] = DEFAULT_SERVER_URL
prefs.defaults["username"] = ""
prefs.defaults["auth_key"] = ""
prefs.defaults["timeout"] = DEFAULT_TIMEOUT

# Custom column lookup names (empty string = disabled)
prefs.defaults["col_percent"] = ""
prefs.defaults["col_status"] = ""
prefs.defaults["col_last_read"] = ""
prefs.defaults["col_device"] = ""
prefs.defaults["col_progress"] = ""
prefs.defaults["col_doc_hash"] = ""

# Matching strategy toggles
prefs.defaults["match_partial_md5"] = True
prefs.defaults["match_filename_md5"] = True
prefs.defaults["match_title_author"] = True

# Per-library dismissed unmatched book IDs: {library_id: [book_id, ...]}
prefs.defaults[DISMISSED_UNMATCHED_KEY] = {}

COLUMN_FIELD_DEFS = (
    ("col_percent", "Progress percentage:", ("float", "int")),
    ("col_status", "Reading status:", ("text", "enumeration")),
    ("col_last_read", "Last read date:", ("datetime",)),
    ("col_device", "Last device:", ("text",)),
    ("col_progress", "Raw progress / XPath:", ("text",)),
    ("col_doc_hash", "Synced document hash:", ("text",)),
)


def get_match_options(config: Any = prefs) -> MatchOptions:
    """Build MatchOptions from plugin preferences."""
    return MatchOptions(
        match_partial_md5=bool(config.get("match_partial_md5", True)),
        match_filename_md5=bool(config.get("match_filename_md5", True)),
        match_title_author=bool(config.get("match_title_author", True)),
    )


def build_column_mapping_from_db(db_new_api: Any, config: Any = prefs) -> ColumnMapping:
    """Resolve configured custom column lookup names against the active library metadata."""
    custom_cols = db_new_api.field_metadata.custom_field_metadata()

    def _resolve(pref_key: str) -> Optional[ColumnSpec]:
        lookup = (config.get(pref_key) or "").strip()
        if not lookup:
            return None
        meta = custom_cols.get(lookup)
        if not meta:
            return None
        datatype = str(meta.get("datatype") or "")
        display = meta.get("display") or {}
        enum_vals = tuple(display.get("enum_values") or ())
        number_format = str(display.get("number_format") or "")
        return ColumnSpec(
            lookup_name=lookup,
            datatype=datatype,
            permitted_values=enum_vals,
            number_format=number_format,
        )

    return ColumnMapping(
        percent=_resolve("col_percent"),
        status=_resolve("col_status"),
        last_read=_resolve("col_last_read"),
        device=_resolve("col_device"),
        progress=_resolve("col_progress"),
        doc_hash=_resolve("col_doc_hash"),
    )


class ConfigWidget(QWidget):
    """Settings widget displayed in Calibre's plugin configuration dialog."""

    def __init__(self, plugin_action: Any = None) -> None:
        super().__init__()
        self.plugin_action = plugin_action
        self._column_combos: dict[str, QComboBox] = {}
        self._clear_auth_key = False
        self._build_ui()
        self._load_settings()

    def _get_current_library_id(self) -> str:
        if self.plugin_action is None:
            return ""
        gui = getattr(self.plugin_action, "gui", None)
        if gui is None or getattr(gui, "current_db", None) is None:
            return ""
        return str(getattr(gui.current_db.new_api, "library_id", "") or "")

    def _get_custom_columns(self) -> dict[str, dict[str, Any]]:
        if self.plugin_action is None:
            return {}
        gui = getattr(self.plugin_action, "gui", None)
        if gui is None or getattr(gui, "current_db", None) is None:
            return {}
        return dict(gui.current_db.new_api.field_metadata.custom_field_metadata())

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # --- Account & Server ---
        account_group = QGroupBox("CrossPoint Sync Server & Account")
        account_form = QFormLayout(account_group)

        self.server_url_edit = QLineEdit()
        self.server_url_edit.setPlaceholderText(DEFAULT_SERVER_URL)
        account_form.addRow("Server URL:", self.server_url_edit)

        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("Your CrossPoint Sync username")
        account_form.addRow("Username:", self.username_edit)

        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        account_form.addRow("Password:", self.password_edit)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 300)
        self.timeout_spin.setSuffix(" s")
        account_form.addRow("Request timeout:", self.timeout_spin)

        btn_row = QHBoxLayout()
        self.test_btn = QPushButton("Test Connection")
        self.test_btn.clicked.connect(self._on_test_connection)
        btn_row.addWidget(self.test_btn)

        self.clear_pw_btn = QPushButton("Clear Saved Password")
        self.clear_pw_btn.clicked.connect(self._on_clear_password)
        btn_row.addWidget(self.clear_pw_btn)
        btn_row.addStretch()
        account_form.addRow("", btn_row)

        note = QLabel(
            "Passwords are hashed with MD5 before saving; plaintext passwords are never stored."
        )
        note.setWordWrap(True)
        account_form.addRow("", note)

        root.addWidget(account_group)

        # --- Custom Column Mappings ---
        columns_group = QGroupBox("Custom Column Mappings (all optional)")
        columns_form = QFormLayout(columns_group)
        custom_cols = self._get_custom_columns()

        for pref_key, label, allowed_types in COLUMN_FIELD_DEFS:
            combo = QComboBox()
            combo.addItem("(None / Disabled)", "")
            for lookup, meta in sorted(
                custom_cols.items(), key=lambda kv: (kv[1].get("name") or kv[0]).lower()
            ):
                dtype = meta.get("datatype")
                is_multiple = bool(meta.get("is_multiple"))
                if dtype not in allowed_types or is_multiple:
                    continue
                display_name = meta.get("name") or lookup
                combo.addItem(f"{display_name} ({lookup} — {dtype})", lookup)
            self._column_combos[pref_key] = combo
            columns_form.addRow(label, combo)

        col_hint = QLabel(
            "Create custom columns in Calibre via Preferences -> Add your own columns, "
            "then map the ones you want populated."
        )
        col_hint.setWordWrap(True)
        columns_form.addRow("", col_hint)
        root.addWidget(columns_group)

        # --- Matching Options ---
        match_group = QGroupBox("Book Matching Strategies")
        match_layout = QVBoxLayout(match_group)

        self.match_partial_cb = QCheckBox(
            "KOReader partial binary MD5 hash (recommended, matches unmodified files)"
        )
        self.match_filename_cb = QCheckBox(
            "Filename MD5 hash (matches by file basename)"
        )
        self.match_title_author_cb = QCheckBox(
            "Title + Author fallback (matches books modified/optimized during transfer)"
        )
        match_layout.addWidget(self.match_partial_cb)
        match_layout.addWidget(self.match_filename_cb)
        match_layout.addWidget(self.match_title_author_cb)

        root.addWidget(match_group)

        # --- Dismissed Unmatched Books ---
        dismiss_group = QGroupBox("Dismissed Unmatched Books")
        dismiss_layout = QHBoxLayout(dismiss_group)
        self.dismissed_count_label = QLabel()
        dismiss_layout.addWidget(self.dismissed_count_label)
        dismiss_layout.addStretch()
        self.clear_dismissed_btn = QPushButton("Clear Dismissed Unmatched Books")
        self.clear_dismissed_btn.clicked.connect(self._on_clear_dismissed)
        dismiss_layout.addWidget(self.clear_dismissed_btn)
        root.addWidget(dismiss_group)

        root.addStretch()

    def _load_settings(self) -> None:
        self.server_url_edit.setText(prefs.get("server_url") or DEFAULT_SERVER_URL)
        self.username_edit.setText(prefs.get("username") or "")
        self.timeout_spin.setValue(int(prefs.get("timeout") or DEFAULT_TIMEOUT))

        has_saved_key = bool(normalize_md5_hex(prefs.get("auth_key")))
        self.password_edit.clear()
        self.password_edit.setPlaceholderText(
            "Saved (leave blank to keep current password)"
            if has_saved_key
            else "Enter your CrossPoint Sync password"
        )
        self.clear_pw_btn.setEnabled(has_saved_key)

        for pref_key, combo in self._column_combos.items():
            saved_col = (prefs.get(pref_key) or "").strip()
            idx = combo.findData(saved_col)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            elif saved_col:
                # Preserve saved column name even if currently opened library lacks it
                combo.addItem(f"{saved_col} (not in current library)", saved_col)
                combo.setCurrentIndex(combo.count() - 1)
            else:
                combo.setCurrentIndex(0)

        self.match_partial_cb.setChecked(bool(prefs.get("match_partial_md5", True)))
        self.match_filename_cb.setChecked(bool(prefs.get("match_filename_md5", True)))
        self.match_title_author_cb.setChecked(bool(prefs.get("match_title_author", True)))
        self._refresh_dismissed_ui()

    def _refresh_dismissed_ui(self) -> None:
        lib_id = self._get_current_library_id()
        count = len(get_dismissed_book_ids(prefs, lib_id)) if lib_id else 0
        self.dismissed_count_label.setText(
            f"Dismissed unmatched books in this library: {count}"
        )
        self.clear_dismissed_btn.setEnabled(count > 0)

    def _on_clear_dismissed(self) -> None:
        lib_id = self._get_current_library_id()
        if not lib_id:
            return
        clear_dismissed_book_ids(prefs, lib_id)
        self._refresh_dismissed_ui()

    def _effective_auth_key(self) -> str:
        raw_pw = self.password_edit.text()
        if raw_pw:
            return password_md5(raw_pw)
        if self._clear_auth_key:
            return ""
        return normalize_md5_hex(prefs.get("auth_key")) or ""

    def _on_clear_password(self) -> None:
        self._clear_auth_key = True
        self.password_edit.clear()
        self.password_edit.setPlaceholderText("Enter your CrossPoint Sync password")
        self.clear_pw_btn.setEnabled(False)

    def _on_test_connection(self) -> None:
        server_url = normalize_server_url(self.server_url_edit.text())
        username = self.username_edit.text().strip()
        auth_key = self._effective_auth_key()
        timeout = int(self.timeout_spin.value())

        if not username or not auth_key:
            error_dialog(
                self,
                "Missing Credentials",
                "Please enter both a username and password before testing the connection.",
                show=True,
            )
            return

        client = CrossPointSyncClient(
            server_url=server_url,
            username=username,
            auth_key=auth_key,
            timeout=timeout,
        )
        try:
            client.verify_auth()
        except AuthenticationError as exc:
            error_dialog(self, "Authentication Failed", str(exc), show=True)
            return
        except CrossPointSyncError as exc:
            error_dialog(self, "Connection Error", str(exc), show=True)
            return

        info_dialog(
            self,
            "Connection Successful",
            f"Successfully authenticated as '{username}' against {server_url}.",
            show=True,
        )

    def save_settings(self) -> None:
        prefs["server_url"] = normalize_server_url(self.server_url_edit.text())
        prefs["username"] = self.username_edit.text().strip()
        prefs["auth_key"] = self._effective_auth_key()
        prefs["timeout"] = int(self.timeout_spin.value())

        for pref_key, combo in self._column_combos.items():
            prefs[pref_key] = combo.currentData() or ""

        prefs["match_partial_md5"] = self.match_partial_cb.isChecked()
        prefs["match_filename_md5"] = self.match_filename_cb.isChecked()
        prefs["match_title_author"] = self.match_title_author_cb.isChecked()
