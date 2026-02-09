"""Analyzer for detecting document splits, merges, and other changes."""

import re
import urllib.parse
from pathlib import Path
from typing import List, Optional, Set, Dict, Tuple
from dataclasses import dataclass, field
from enum import Enum

from .document import Document, ImageReference, DocumentStore
from .asset import Asset
from .config import Config


class ChangeType(Enum):
    """Types of changes that can be detected."""
    DOCUMENT_CREATED = "document_created"
    DOCUMENT_MODIFIED = "document_modified"
    DOCUMENT_DELETED = "document_deleted"
    CROSS_REFERENCE_FOUND = "cross_reference_found"
    MISSING_ASSET = "missing_asset"
    ORPHAN_ASSET = "orphan_asset"


@dataclass
class DetectedChange:
    """Represents a detected change."""
    change_type: ChangeType
    source_path: Path
    target_path: Optional[Path] = None
    details: Dict = field(default_factory=dict)
    action_required: bool = True


class Analyzer:
    """Analyzes file changes and detects issues."""

    def __init__(self, store: DocumentStore, config: Optional[Config] = None):
        self.store = store
        self.config = config or Config()
        self.repo_root = self.config.repo_root

    def analyze_file_change(self, file_path: Path, change_type: str) -> List[DetectedChange]:
        """Analyze a single file change and return detected changes.

        Args:
            file_path: Path to the changed file
            change_type: 'created', 'modified', 'deleted', or 'moved'

        Returns:
            List of detected changes requiring action
        """
        changes = []

        if self.config.is_markdown(file_path):
            changes.extend(self._analyze_document_change(file_path, change_type))
        elif self.config.is_managed_file(file_path):
            changes.extend(self._analyze_asset_change(file_path, change_type))

        return changes

    def _analyze_document_change(self, doc_path: Path, change_type: str) -> List[DetectedChange]:
        """Analyze a document change."""
        changes = []

        if change_type == 'deleted':
            self.store.remove_document(doc_path)
            return changes

        # Load current document state
        try:
            doc = Document.from_file(doc_path)
            self.store.add_document(doc)
        except Exception as e:
            return [DetectedChange(
                change_type=ChangeType.DOCUMENT_MODIFIED,
                source_path=doc_path,
                details={'error': str(e)}
            )]

        # Check for cross-references and missing assets
        for ref in doc.image_refs:
            if ref.is_external:
                continue

            local_assets_dir = doc.get_local_assets_dir()
            local_path = local_assets_dir / ref.filename

            if local_path.exists():
                # Asset exists locally - good
                continue

            # Check if it exists elsewhere
            resolved = doc.resolve_image_path(ref)
            if resolved and resolved.exists():
                # Cross-reference detected
                changes.append(DetectedChange(
                    change_type=ChangeType.CROSS_REFERENCE_FOUND,
                    source_path=resolved,
                    target_path=doc_path,
                    details={
                        'asset': ref.filename,
                        'current_location': str(resolved),
                        'target_location': str(local_path),
                        'ref_path': ref.ref_path
                    }
                ))
            else:
                # Missing asset
                changes.append(DetectedChange(
                    change_type=ChangeType.MISSING_ASSET,
                    source_path=doc_path,
                    details={
                        'asset': ref.filename,
                        'ref_path': ref.ref_path
                    }
                ))

        if not changes and change_type == 'created':
            changes.append(DetectedChange(
                change_type=ChangeType.DOCUMENT_CREATED,
                source_path=doc_path,
                action_required=False
            ))
        elif not changes and change_type == 'modified':
            changes.append(DetectedChange(
                change_type=ChangeType.DOCUMENT_MODIFIED,
                source_path=doc_path,
                action_required=False
            ))

        return changes

    def _analyze_asset_change(self, asset_path: Path, change_type: str) -> List[DetectedChange]:
        """Analyze an asset change."""
        changes = []

        if change_type == 'created':
            try:
                asset = Asset.from_file(asset_path)
                self.store.add_asset(asset)
            except Exception as e:
                changes.append(DetectedChange(
                    change_type=ChangeType.DOCUMENT_MODIFIED,
                    source_path=asset_path,
                    details={'error': str(e)}
                ))
        elif change_type == 'deleted':
            self.store.remove_asset(asset_path)

        return changes

    def scan_for_issues(self) -> List[DetectedChange]:
        """Full repository scan for all issues."""
        changes = []

        # Re-scan the repository
        self.store.scan()

        # Check all documents for issues
        for doc in self.store.documents.values():
            doc_changes = self._analyze_document_change(doc.path, 'modified')
            changes.extend([c for c in doc_changes if c.action_required])

        # Check for orphan assets using the store's scan_for_orphan_assets
        orphans = self.store.scan_for_orphan_assets()
        for asset in orphans:
            changes.append(DetectedChange(
                change_type=ChangeType.ORPHAN_ASSET,
                source_path=asset.path,
                action_required=False,
                details={'filename': asset.filename}
            ))

        return changes

    def find_cross_references(self) -> List[DetectedChange]:
        """Find all cross-references in the repository."""
        changes = []

        if not self.store._scanned:
            self.store.scan()

        for doc in self.store.documents.values():
            for ref in doc.image_refs:
                if ref.is_external:
                    continue

                local_assets_dir = doc.get_local_assets_dir()
                local_path = local_assets_dir / ref.filename

                if local_path.exists():
                    continue

                resolved = doc.resolve_image_path(ref)
                if resolved and resolved.exists():
                    changes.append(DetectedChange(
                        change_type=ChangeType.CROSS_REFERENCE_FOUND,
                        source_path=resolved,
                        target_path=doc.path,
                        details={
                            'asset': ref.filename,
                            'current_location': str(resolved),
                            'target_location': str(local_path),
                            'ref_path': ref.ref_path
                        }
                    ))

        return changes

    def find_missing_assets(self) -> List[DetectedChange]:
        """Find all missing assets in the repository."""
        changes = []

        if not self.store._scanned:
            self.store.scan()

        for doc in self.store.documents.values():
            for ref in doc.image_refs:
                if ref.is_external:
                    continue

                local_assets_dir = doc.get_local_assets_dir()
                local_path = local_assets_dir / ref.filename

                if local_path.exists():
                    continue

                resolved = doc.resolve_image_path(ref)
                if not resolved or not resolved.exists():
                    changes.append(DetectedChange(
                        change_type=ChangeType.MISSING_ASSET,
                        source_path=doc.path,
                        details={
                            'asset': ref.filename,
                            'ref_path': ref.ref_path
                        }
                    ))

        return changes
