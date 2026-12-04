"""Calibre plugin entry point for CrossPoint Sync."""

from __future__ import annotations

__version__ = "1.0.0"

try:
    from calibre.customize import InterfaceActionBase
except ImportError:  # pragma: no cover - allows importing pure-Python submodules in pytest
    InterfaceActionBase = None


if InterfaceActionBase is not None:

    class CrossPointSyncPlugin(InterfaceActionBase):
        """Pull reading progress from CrossPoint Sync into Calibre custom columns."""

        name = "CrossPoint Sync"
        description = (
            "Sync reading progress, status, last read date, and device from a "
            "CrossPoint Sync (or KOSync) account into Calibre custom columns."
        )
        supported_platforms = ["windows", "osx", "linux"]
        author = "dankatri"
        version = (1, 0, 0)
        minimum_calibre_version = (6, 0, 0)

        actual_plugin = "calibre_plugins.crosspoint_sync.action:CrossPointSyncAction"

        def is_customizable(self) -> bool:
            return True

        def config_widget(self):
            from .config import ConfigWidget

            return ConfigWidget(self.actual_plugin_)

        def save_settings(self, config_widget) -> None:
            config_widget.save_settings()
            ac = self.actual_plugin_
            if ac is not None:
                ac.apply_settings()
