"""Database module - now using in-memory DocumentStore for simplicity."""

# Re-export DocumentStore as Database for backward compatibility
from .document import DocumentStore as Database

__all__ = ['Database']
