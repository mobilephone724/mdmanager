"""Analyzer for detecting document splits, merges, and other changes."""

from pathlib import Path
from typing import List, Optional, Set, Dict, Tuple
from dataclasses import dataclass, field
from enum import Enum

from .database import Database
from .document import Document, ImageReference
from .asset import Asset
from .config import Config


class ChangeType(Enum):
    """Types of changes that can be detected."""
    DOCUMENT_CREATED = "document_created"
    DOCUMENT_MODIFIED = "document_modified"
    DOCUMENT_DELETED = "document_deleted"
    DOCUMENT_RENAMED = "document_renamed"
    ASSET_ADDED = "asset_added"
    ASSET_REMOVED = "asset_removed"
    SPLIT_DETECTED = "split_detected"
    MERGE_DETECTED = "merge_detected"
    CROSS_REFERENCE = "cross_reference"


@dataclass
class DetectedChange:
    """Represents a detected change."""
    change_type: ChangeType
    source_path: Path
    target_path: Optional[Path] = None
    details: Dict = field(default_factory=dict)
    action_required: bool = True


class Analyzer:
    """Analyzes file changes and detects splits, merges, and conflicts."""

    def __init__(self, database: Database, config: Optional[Config] = None):
        self.db = database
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

        if file_path.suffix.lower() in ['.md']:
            changes.extend(self._analyze_document_change(file_path, change_type))
        elif Asset.is_image(file_path):
            changes.extend(self._analyze_asset_change(file_path, change_type))

        return changes

    def _analyze_document_change(self, doc_path: Path, change_type: str) -> List[DetectedChange]:
        """Analyze a document change."""
        changes = []

        if change_type == 'deleted':
            # Check for merge scenario
            changes.extend(self._detect_merge(doc_path))
            return changes

        # Load current document state
        try:
            doc = Document.from_file(doc_path)
        except Exception as e:
            return [DetectedChange(
                change_type=ChangeType.DOCUMENT_MODIFIED,
                source_path=doc_path,
                details={'error': str(e)}
            )]

        # Get previous state from database
        doc_record = self.db.get_document_by_path(doc_path)

        if change_type == 'created' or not doc_record:
            # New document - check for split scenario
            changes.extend(self._detect_split_for_new_doc(doc))
            changes.append(DetectedChange(
                change_type=ChangeType.DOCUMENT_CREATED,
                source_path=doc_path,
                details={'doc_id': doc.doc_id}
            ))
        else:
            # Modified document - check for various changes
            old_refs = self._get_previous_references(doc_record['id'])
            new_refs = {ref.filename for ref in doc.image_refs if not ref.is_external}

            # Check for new references
            added_refs = new_refs - old_refs
            for ref_filename in added_refs:
                # Check if this asset exists elsewhere (potential split)
                other_docs = self.db.find_documents_by_asset_filename(ref_filename)
                if other_docs:
                    changes.append(DetectedChange(
                        change_type=ChangeType.SPLIT_DETECTED,
                        source_path=Path(other_docs[0]['path']),
                        target_path=doc_path,
                        details={
                            'asset': ref_filename,
                            'source_doc': other_docs[0]['path'],
                            'action': 'copy_asset'
                        }
                    ))

            # Check for removed references
            removed_refs = old_refs - new_refs
            for ref_filename in removed_refs:
                changes.append(DetectedChange(
                    change_type=ChangeType.ASSET_REMOVED,
                    source_path=doc_path,
                    details={'asset': ref_filename}
                ))

            # Check for document ID change (rename)
            if doc_record['doc_id'] != doc.doc_id:
                changes.append(DetectedChange(
                    change_type=ChangeType.DOCUMENT_RENAMED,
                    source_path=doc_path,
                    details={
                        'old_doc_id': doc_record['doc_id'],
                        'new_doc_id': doc.doc_id
                    }
                ))

            if not changes:
                changes.append(DetectedChange(
                    change_type=ChangeType.DOCUMENT_MODIFIED,
                    source_path=doc_path,
                    details={'content_changed': doc_record['content_hash'] != doc.content_hash}
                ))

        return changes

    def _analyze_asset_change(self, asset_path: Path, change_type: str) -> List[DetectedChange]:
        """Analyze an asset change."""
        changes = []

        if change_type == 'created':
            # Check for name collisions
            filename = asset_path.name
            existing = self.db.get_asset_by_filename(filename)

            if existing:
                # Same name exists - check content
                new_hash = Asset.from_file(asset_path).content_hash
                if new_hash != existing['content_hash']:
                    changes.append(DetectedChange(
                        change_type=ChangeType.CROSS_REFERENCE,
                        source_path=Path(existing['path']),
                        target_path=asset_path,
                        details={
                            'filename': filename,
                            'existing_path': existing['path'],
                            'action': 'rename_incoming'
                        }
                    ))

            changes.append(DetectedChange(
                change_type=ChangeType.ASSET_ADDED,
                source_path=asset_path,
                details={'filename': filename}
            ))

        return changes

    def _detect_split_for_new_doc(self, doc: Document) -> List[DetectedChange]:
        """Detect if a new document is part of a split.

        A split is detected when a new document references assets that
        belong to another document.
        """
        changes = []

        for ref in doc.image_refs:
            if ref.is_external:
                continue

            # Find which document owns this asset
            other_docs = self.db.find_documents_by_asset_filename(ref.filename)

            for other_doc in other_docs:
                other_path = Path(other_doc['path'])
                if other_path != doc.path:
                    changes.append(DetectedChange(
                        change_type=ChangeType.SPLIT_DETECTED,
                        source_path=other_path,
                        target_path=doc.path,
                        details={
                            'asset': ref.filename,
                            'source_doc': str(other_path),
                            'target_doc': str(doc.path),
                            'action': 'copy_asset'
                        }
                    ))

        return changes

    def _detect_merge(self, deleted_doc_path: Path) -> List[DetectedChange]:
        """Detect if a deleted document is part of a merge.

        A merge is detected when a document is deleted but its assets
        are still referenced by other documents.
        """
        changes = []

        # Get the deleted document's record
        doc_record = self.db.get_document_by_path(deleted_doc_path)
        if not doc_record:
            return changes

        # Get assets that were referenced by this document
        refs = self.db.get_document_references(doc_record['id'])

        for ref in refs:
            asset_filename = ref['filename']

            # Check if any other documents reference this asset
            other_docs = self.db.find_documents_by_asset_filename(asset_filename)
            active_refs = [d for d in other_docs if d['status'] == 'active']

            if active_refs:
                # Asset is still referenced - merge detected
                for active_doc in active_refs:
                    changes.append(DetectedChange(
                        change_type=ChangeType.MERGE_DETECTED,
                        source_path=deleted_doc_path,
                        target_path=Path(active_doc['path']),
                        details={
                            'asset': asset_filename,
                            'preserved_in': active_doc['path'],
                            'action': 'ensure_local_copy'
                        }
                    ))
            else:
                # Asset no longer referenced - mark as orphan
                changes.append(DetectedChange(
                    change_type=ChangeType.ASSET_REMOVED,
                    source_path=deleted_doc_path,
                    details={
                        'asset': asset_filename,
                        'orphan': True
                    }
                ))

        # Mark document as deleted in database
        self.db.mark_document_deleted(deleted_doc_path)

        return changes

    def _get_previous_references(self, doc_id: int) -> Set[str]:
        """Get previous asset references for a document."""
        refs = self.db.get_document_references(doc_id)
        return {ref['filename'] for ref in refs}

    def find_cross_references(self) -> List[DetectedChange]:
        """Find all assets referenced by multiple documents."""
        changes = []

        for asset_record in self.db.get_all_assets('active'):
            refs = self.db.get_asset_references(asset_record['id'])

            if len(refs) > 1:
                doc_paths = [Path(r['doc_path']) for r in refs]
                changes.append(DetectedChange(
                    change_type=ChangeType.CROSS_REFERENCE,
                    source_path=Path(asset_record['path']),
                    details={
                        'asset': asset_record['filename'],
                        'referenced_by': [str(p) for p in doc_paths],
                        'action': 'copy_to_each'
                    }
                ))

        return changes

    def find_orphan_assets(self) -> List[DetectedChange]:
        """Find all assets with no references."""
        changes = []

        for asset_record in self.db.get_all_assets('active'):
            refs = self.db.get_asset_references(asset_record['id'])

            if not refs:
                changes.append(DetectedChange(
                    change_type=ChangeType.ASSET_REMOVED,
                    source_path=Path(asset_record['path']),
                    details={
                        'asset': asset_record['filename'],
                        'orphan': True
                    },
                    action_required=False
                ))

        return changes

    def scan_for_issues(self) -> List[DetectedChange]:
        """Full repository scan for all issues."""
        changes = []

        # Find cross-references
        changes.extend(self.find_cross_references())

        # Find orphans
        changes.extend(self.find_orphan_assets())

        # Check for missing assets
        for doc_record in self.db.get_all_documents('active'):
            doc_path = Path(doc_record['path'])
            if not doc_path.exists():
                continue

            try:
                doc = Document.from_file(doc_path)
                for ref in doc.image_refs:
                    if ref.is_external:
                        continue

                    expected_path = doc_path.parent / 'assets' / ref.filename
                    if not expected_path.exists():
                        changes.append(DetectedChange(
                            change_type=ChangeType.ASSET_REMOVED,
                            source_path=doc_path,
                            details={
                                'asset': ref.filename,
                                'missing': True
                            }
                        ))
            except Exception:
                pass

        return changes
