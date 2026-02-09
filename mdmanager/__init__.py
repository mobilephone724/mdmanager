"""
Markdown Document Management System

A background daemon for managing markdown documents and their assets,
ensuring 1:1 document-asset relationships and automatic healing.

Basic usage:

    >>> from mdmanager import Database, Config, Healer
    >>> config = Config(repo_root="/path/to/notes")
    >>> db = Database(config)
    >>> healer = Healer(db, config)
    >>> healer.repair_all()

CLI usage:
    $ mdmanager init
    $ mdmanager start
    $ mdmanager check
"""

__version__ = "1.0.0"
__author__ = "mdmanager contributors"
__license__ = "MIT"

from .database import Database
from .config import Config, get_config
from .document import Document, ImageReference
from .asset import Asset
from .healer import Healer, RepairResult
from .downloader import ImageDownloader, DownloadResult

__all__ = [
    "Database",
    "Config",
    "get_config",
    "Document",
    "ImageReference",
    "Asset",
    "Healer",
    "RepairResult",
    "ImageDownloader",
    "DownloadResult",
]
