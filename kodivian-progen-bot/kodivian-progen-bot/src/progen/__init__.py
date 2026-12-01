"""Progen Desktop ERP automation modules."""

from .duplicate_guard import DuplicateCheckResult, DuplicateGuard
from .invoice_poster import ProgenInvoicePoster
from .selectors import ControlSelector, ProgenSelectors, SelectorNotConfiguredError
from .session import ProgenSessionManager
from .ui_backend import DryRunUiBackend, PywinautoBackend, UiAutomationBackend

__all__ = [
    "ControlSelector",
    "DryRunUiBackend",
    "DuplicateCheckResult",
    "DuplicateGuard",
    "ProgenInvoicePoster",
    "ProgenSelectors",
    "ProgenSessionManager",
    "PywinautoBackend",
    "SelectorNotConfiguredError",
    "UiAutomationBackend",
]
