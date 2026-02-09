"""SQLite database operations for mdmanager."""

import sqlite3
import hashlib
import json
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Tuple, Set
from contextlib import contextmanager

from .config import Config


class Database:
    """SQLite database for managing document and asset state."""

    SCHEMA = """
    -- Documents table
    CREATE TABLE IF NOT EXISTS documents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        path TEXT UNIQUE NOT NULL,
        doc_id TEXT,
        last_modified INTEGER,
        content_hash TEXT,
        status TEXT DEFAULT 'active'
    );
    CREATE INDEX IF NOT EXISTS idx_docs_doc_id ON documents(doc_id);

    -- Assets table
    CREATE TABLE IF NOT EXISTS assets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename TEXT UNIQUE NOT NULL,
        path TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        size INTEGER,
        created_at INTEGER,
        status TEXT DEFAULT 'active'
    );

    -- References table (many-to-many with constraints)
    CREATE TABLE IF NOT EXISTS asset_references (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_id INTEGER NOT NULL,
        asset_id INTEGER NOT NULL,
        ref_path TEXT NOT NULL,
        FOREIGN KEY (doc_id) REFERENCES documents(id),
        FOREIGN KEY (asset_id) REFERENCES assets(id),
        UNIQUE(doc_id, asset_id)
    );

    -- Events log for debugging/auditing
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp INTEGER DEFAULT (unixepoch()),
        event_type TEXT NOT NULL,
        details TEXT
    );

    -- URL mappings for downloaded external images
    CREATE TABLE IF NOT EXISTS url_mappings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        url TEXT UNIQUE NOT NULL,
        asset_id INTEGER NOT NULL,
        downloaded_at INTEGER DEFAULT (unixepoch()),
        FOREIGN KEY (asset_id) REFERENCES assets(id) ON DELETE CASCADE
    );

    -- Indexes for performance
    CREATE INDEX IF NOT EXISTS idx_docs_path ON documents(path);
    CREATE INDEX IF NOT EXISTS idx_docs_doc_id ON documents(doc_id);
    CREATE INDEX IF NOT EXISTS idx_assets_filename ON assets(filename);
    CREATE INDEX IF NOT EXISTS idx_assets_hash ON assets(content_hash);
    CREATE INDEX IF NOT EXISTS idx_refs_doc ON asset_references(doc_id);
    CREATE INDEX IF NOT EXISTS idx_refs_asset ON asset_references(asset_id);
    CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type);
    CREATE INDEX IF NOT EXISTS idx_events_time ON events(timestamp);
    CREATE INDEX IF NOT EXISTS idx_url_mappings_url ON url_mappings(url);
    CREATE INDEX IF NOT EXISTS idx_url_mappings_asset ON url_mappings(asset_id);
    """

    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config()
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        """Initialize database schema."""
        with self._connect() as conn:
            conn.executescript(self.SCHEMA)
            conn.commit()

    @contextmanager
    def _connect(self):
        """Context manager for database connections."""
        conn = sqlite3.connect(str(self.config.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # Document operations

    def upsert_document(self, path: Path, doc_id: Optional[str] = None,
                        last_modified: Optional[int] = None,
                        content_hash: Optional[str] = None) -> int:
        """Insert or update a document record."""
        path_str = str(path)

        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO documents (path, doc_id, last_modified, content_hash, status)
                   VALUES (?, ?, ?, ?, 'active')
                   ON CONFLICT(path) DO UPDATE SET
                       doc_id = excluded.doc_id,
                       last_modified = excluded.last_modified,
                       content_hash = excluded.content_hash,
                       status = 'active'
                   RETURNING id""",
                (path_str, doc_id, last_modified, content_hash)
            )
            doc_row_id = cursor.fetchone()[0]
            conn.commit()
            return doc_row_id

    def get_document_by_path(self, path: Path) -> Optional[Dict]:
        """Get document by path."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM documents WHERE path = ?",
                (str(path),)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_document_by_doc_id(self, doc_id: str) -> Optional[Dict]:
        """Get document by doc_id (4-digit prefix)."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM documents WHERE doc_id = ?",
                (doc_id,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def mark_document_deleted(self, path: Path) -> None:
        """Mark a document as deleted."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET status = 'deleted' WHERE path = ?",
                (str(path),)
            )
            conn.commit()

    def get_all_documents(self, status: str = 'active') -> List[Dict]:
        """Get all documents with given status."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM documents WHERE status = ?",
                (status,)
            )
            return [dict(row) for row in cursor.fetchall()]

    # Asset operations

    def upsert_asset(self, filename: str, path: Path, content_hash: str,
                     size: Optional[int] = None) -> int:
        """Insert or update an asset record."""
        path_str = str(path)
        created_at = int(datetime.now().timestamp())

        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO assets (filename, path, content_hash, size, created_at, status)
                   VALUES (?, ?, ?, ?, ?, 'active')
                   ON CONFLICT(filename) DO UPDATE SET
                       path = excluded.path,
                       content_hash = excluded.content_hash,
                       size = excluded.size,
                       status = 'active'
                   RETURNING id""",
                (filename, path_str, content_hash, size, created_at)
            )
            asset_row_id = cursor.fetchone()[0]
            conn.commit()
            return asset_row_id

    def get_asset_by_filename(self, filename: str) -> Optional[Dict]:
        """Get asset by filename."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM assets WHERE filename = ?",
                (filename,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_asset_by_hash(self, content_hash: str) -> List[Dict]:
        """Get all assets with given content hash."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM assets WHERE content_hash = ?",
                (content_hash,)
            )
            return [dict(row) for row in cursor.fetchall()]

    def find_assets_by_name_pattern(self, pattern: str) -> List[Dict]:
        """Find assets matching a filename pattern (SQL LIKE)."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM assets WHERE filename LIKE ?",
                (pattern,)
            )
            return [dict(row) for row in cursor.fetchall()]

    def mark_asset_orphan(self, asset_id: int) -> None:
        """Mark an asset as orphan."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE assets SET status = 'orphan' WHERE id = ?",
                (asset_id,)
            )
            conn.commit()

    def get_orphan_assets(self) -> List[Dict]:
        """Get all orphan assets."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM assets WHERE status = 'orphan'"
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_all_assets(self, status: str = 'active') -> List[Dict]:
        """Get all assets with given status."""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT * FROM assets WHERE status = ?",
                (status,)
            )
            return [dict(row) for row in cursor.fetchall()]

    # Reference operations

    def create_reference(self, doc_id: int, asset_id: int, ref_path: str) -> None:
        """Create a document-asset reference."""
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO asset_references (doc_id, asset_id, ref_path)
                   VALUES (?, ?, ?)
                   ON CONFLICT(doc_id, asset_id) DO UPDATE SET
                       ref_path = excluded.ref_path""",
                (doc_id, asset_id, ref_path)
            )
            conn.commit()

    def delete_reference(self, doc_id: int, asset_id: int) -> None:
        """Delete a document-asset reference."""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM asset_references WHERE doc_id = ? AND asset_id = ?",
                (doc_id, asset_id)
            )
            conn.commit()

    def delete_all_document_references(self, doc_id: int) -> None:
        """Delete all references for a document."""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM asset_references WHERE doc_id = ?",
                (doc_id,)
            )
            conn.commit()

    def get_document_references(self, doc_id: int) -> List[Dict]:
        """Get all asset references for a document."""
        with self._connect() as conn:
            cursor = conn.execute(
                """SELECT ar.*, a.filename, a.path, a.content_hash
                   FROM asset_references ar
                   JOIN assets a ON ar.asset_id = a.id
                   WHERE ar.doc_id = ?""",
                (doc_id,)
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_asset_references(self, asset_id: int) -> List[Dict]:
        """Get all documents referencing an asset."""
        with self._connect() as conn:
            cursor = conn.execute(
                """SELECT ar.*, d.path as doc_path, d.doc_id
                   FROM asset_references ar
                   JOIN documents d ON ar.doc_id = d.id
                   WHERE ar.asset_id = ?""",
                (asset_id,)
            )
            return [dict(row) for row in cursor.fetchall()]

    def find_documents_by_asset_filename(self, filename: str) -> List[Dict]:
        """Find all documents referencing an asset by filename."""
        with self._connect() as conn:
            cursor = conn.execute(
                """SELECT DISTINCT d.*
                   FROM documents d
                   JOIN asset_references ar ON d.id = ar.doc_id
                   JOIN assets a ON ar.asset_id = a.id
                   WHERE a.filename = ? AND d.status = 'active'""",
                (filename,)
            )
            return [dict(row) for row in cursor.fetchall()]

    # URL mappings for downloaded external images

    def store_url_mapping(self, url: str, asset_id: int) -> None:
        """Store mapping from URL to asset."""
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO url_mappings (url, asset_id)
                   VALUES (?, ?)
                   ON CONFLICT(url) DO UPDATE SET
                       asset_id = excluded.asset_id,
                       downloaded_at = unixepoch()""",
                (url, asset_id)
            )
            conn.commit()

    def get_asset_by_url(self, url: str) -> Optional[Dict]:
        """Get asset by its original URL."""
        with self._connect() as conn:
            cursor = conn.execute(
                """SELECT a.* FROM assets a
                   JOIN url_mappings u ON a.id = u.asset_id
                   WHERE u.url = ?""",
                (url,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    # Event logging

    def log_event(self, event_type: str, details: Optional[Dict] = None) -> None:
        """Log an event."""
        details_json = json.dumps(details) if details else None
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events (event_type, details) VALUES (?, ?)",
                (event_type, details_json)
            )
            conn.commit()

    def get_recent_events(self, limit: int = 100, event_type: Optional[str] = None) -> List[Dict]:
        """Get recent events."""
        with self._connect() as conn:
            if event_type:
                cursor = conn.execute(
                    """SELECT * FROM events
                       WHERE event_type = ?
                       ORDER BY timestamp DESC
                       LIMIT ?""",
                    (event_type, limit)
                )
            else:
                cursor = conn.execute(
                    """SELECT * FROM events
                       ORDER BY timestamp DESC
                       LIMIT ?""",
                    (limit,)
                )
            return [dict(row) for row in cursor.fetchall()]

    # Statistics

    def get_stats(self) -> Dict:
        """Get database statistics."""
        with self._connect() as conn:
            stats = {}

            cursor = conn.execute("SELECT COUNT(*) FROM documents WHERE status = 'active'")
            stats['active_documents'] = cursor.fetchone()[0]

            cursor = conn.execute("SELECT COUNT(*) FROM documents WHERE status = 'deleted'")
            stats['deleted_documents'] = cursor.fetchone()[0]

            cursor = conn.execute("SELECT COUNT(*) FROM assets WHERE status = 'active'")
            stats['active_assets'] = cursor.fetchone()[0]

            cursor = conn.execute("SELECT COUNT(*) FROM assets WHERE status = 'orphan'")
            stats['orphan_assets'] = cursor.fetchone()[0]

            cursor = conn.execute("SELECT COUNT(*) FROM asset_references")
            stats['total_references'] = cursor.fetchone()[0]

            cursor = conn.execute(
                """SELECT COUNT(*) FROM (
                    SELECT asset_id FROM asset_references
                    GROUP BY asset_id HAVING COUNT(*) > 1
                )"""
            )
            stats['shared_assets'] = cursor.fetchone()[0]

            return stats

    # Utility

    def clear_all(self) -> None:
        """Clear all data (use with caution)."""
        with self._connect() as conn:
            conn.execute("DELETE FROM asset_references")
            conn.execute("DELETE FROM events")
            conn.execute("DELETE FROM assets")
            conn.execute("DELETE FROM documents")
            conn.commit()
