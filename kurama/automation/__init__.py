"""Windows system automation, app discovery, and safety confirmation layer."""

from .app_index import AppEntry, WindowsAppIndex
from .registry import ToolRegistry
from .safety import ConfirmationManager, RiskTier

__all__ = [
    "AppEntry",
    "ConfirmationManager",
    "RiskTier",
    "ToolRegistry",
    "WindowsAppIndex",
]
