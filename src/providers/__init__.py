"""Job provider package."""

from .base import JobProvider
from .local_file import LocalFileJobProvider
from .scanify_api import ScanifyApiJobProvider

__all__ = ["JobProvider", "LocalFileJobProvider", "ScanifyApiJobProvider"]
