"""Action engine for executing repairs and handling split/merge scenarios."""

import shutil
from pathlib import Path
from typing import Optional, List
from dataclasses import dataclass

from .database import Database
from .document import Document
from .asset import Asset, compute_md5, inject_timestamp
from .analyzer import DetectedChange, ChangeType
from .healer import Healer
from .config import Config


@dataclass
class ActionResult:
    """Result of an action execution."""
    success: bool
    message: str
    changes_made: bool = False


class ActionEngine:
    """Executes actions based on detected changes."""

    def __init__(self, database: Database, config: Optional[Config] = None):
        self.db = database
        self.config = config or Config()
        self.healer = Healer(database, config)

    def execute(self, change: DetectedChange) -> ActionResult:
        """Execute the appropriate action for a detected change."""
        handlers = {
            ChangeType.SPLIT_DETECTED: self._handle_split,
            ChangeType.MERGE_DETECTED: self._handle_merge,
            ChangeType.CROSS_REFERENCE: self._handle_cross_reference,
            ChangeType.DOCUMENT_CREATED: self._handle_document_created,
            ChangeType.DOCUMENT_MODIFIED: self._handle_document_modified,
            ChangeType.DOCUMENT_RENAMED: self._handle_document_renamed,
            ChangeType.ASSET_ADDED: self._handle_asset_added,
            ChangeType.ASSET_REMOVED: self._handle_asset_removed,
        }

        handler = handlers.get(change.change_type)
        if handler:
            return handler(change)

        return ActionResult(False, f"No handler for {change.change_type}")

    def _handle_split(self, change: DetectedChange) -> ActionResult:
        """Handle document split: copy asset to new document."""
        source_doc_path = change.source_path
        target_doc_path = change.target_path
        asset_filename = change.details.get('asset')

        if not target_doc_path or not asset_filename:
            return ActionResult(False, "Missing target or asset in split details")

        # Find the source asset
        source_asset_path = self._find_asset_path(asset_filename, source_doc_path)
        if not source_asset_path:
            return ActionResult(False, f"Source asset not found: {asset_filename}")

        # Determine target location
        target_assets_dir = target_doc_path.parent / 'assets'
        target_asset_path = target_assets_dir / asset_filename

        # Copy asset
        target_assets_dir.mkdir(parents=True, exist_ok=True)

        if target_asset_path.exists():
            # Check if same content
            source_hash = compute_md5(source_asset_path)
            target_hash = compute_md5(target_asset_path)
            if source_hash == target_hash:
                return ActionResult(True, f"Asset already exists: {asset_filename}")

            # Different content - rename
            new_name = inject_timestamp(asset_filename)
            target_asset_path = target_assets_dir / new_name

        shutil.copy2(source_asset_path, target_asset_path)

        # Update database
        content_hash = compute_md5(target_asset_path)
        asset_id = self.db.upsert_asset(
            filename=target_asset_path.name,
            path=target_asset_path,
            content_hash=content_hash,
            size=target_asset_path.stat().st_size
        )

        # Update document reference if filename changed
        if target_asset_path.name != asset_filename:
            self._update_document_reference(target_doc_path, asset_filename, target_asset_path.name)

        self.db.log_event('split_handled', {
            'source_doc': str(source_doc_path),
            'target_doc': str(target_doc_path),
            'asset': asset_filename
        })

        return ActionResult(
            True,
            f"Copied {asset_filename} to {target_doc_path.name}",
            changes_made=True
        )

    def _handle_merge(self, change: DetectedChange) -> ActionResult:
        """Handle document merge: ensure assets are preserved."""
        deleted_doc_path = change.source_path
        preserved_doc_path = change.target_path
        asset_filename = change.details.get('asset')

        if not preserved_doc_path or not asset_filename:
            return ActionResult(False, "Missing preserved doc or asset in merge details")

        # Check if asset already exists in preserved document
        preserved_assets_dir = preserved_doc_path.parent / 'assets'
        preserved_asset_path = preserved_assets_dir / asset_filename

        if preserved_asset_path.exists():
            return ActionResult(True, f"Asset already preserved: {asset_filename}")

        # Find asset in deleted document's location
        deleted_assets_dir = deleted_doc_path.parent / 'assets'
        source_asset_path = deleted_assets_dir / asset_filename

        if not source_asset_path.exists():
            # Try to find elsewhere
            source_asset_path = self._find_asset_path(asset_filename)

        if source_asset_path and source_asset_path.exists():
            preserved_assets_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_asset_path, preserved_asset_path)

            # Update database
            content_hash = compute_md5(preserved_asset_path)
            asset_id = self.db.upsert_asset(
                filename=preserved_asset_path.name,
                path=preserved_asset_path,
                content_hash=content_hash,
                size=preserved_asset_path.stat().st_size
            )

            self.db.log_event('merge_handled', {
                'deleted_doc': str(deleted_doc_path),
                'preserved_doc': str(preserved_doc_path),
                'asset': asset_filename
            })

            return ActionResult(
                True,
                f"Preserved {asset_filename} in {preserved_doc_path.name}",
                changes_made=True
            )

        return ActionResult(False, f"Could not find asset to preserve: {asset_filename}")

    def _handle_cross_reference(self, change: DetectedChange) -> ActionResult:
        """Handle asset referenced by multiple documents.

        Strategy: Copy asset to each document's assets directory
        and update references to be local.
        """
        asset_path = change.source_path
        referenced_by = change.details.get('referenced_by', [])

        if len(referenced_by) <= 1:
            return ActionResult(True, "No cross-reference to resolve")

        results = []
        for doc_path_str in referenced_by:
            doc_path = Path(doc_path_str)
            if not doc_path.exists():
                continue

            # Ensure asset exists locally
            local_assets_dir = doc_path.parent / 'assets'
            local_asset_path = local_assets_dir / asset_path.name

            if not local_asset_path.exists():
                local_assets_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(asset_path, local_asset_path)

                # Update database
                content_hash = compute_md5(local_asset_path)
                self.db.upsert_asset(
                    filename=local_asset_path.name,
                    path=local_asset_path,
                    content_hash=content_hash,
                    size=local_asset_path.stat().st_size
                )

                results.append(f"Copied to {doc_path.name}")

        if results:
            return ActionResult(
                True,
                f"Resolved cross-reference: {', '.join(results)}",
                changes_made=True
            )

        return ActionResult(True, "All documents already have local copy")

    def _handle_document_created(self, change: DetectedChange) -> ActionResult:
        """Handle new document creation."""
        doc_path = change.source_path

        # Run healer on the new document
        results = self.healer.heal_document(doc_path)

        copied = sum(1 for r in results if r.action_taken == 'copied')
        if copied > 0:
            return ActionResult(
                True,
                f"Healed new document, copied {copied} assets",
                changes_made=True
            )

        return ActionResult(True, "New document processed")

    def _handle_document_modified(self, change: DetectedChange) -> ActionResult:
        """Handle document modification."""
        doc_path = change.source_path

        # Run healer to ensure all assets are present
        results = self.healer.heal_document(doc_path)

        copied = sum(1 for r in results if r.action_taken == 'copied')
        if copied > 0:
            return ActionResult(
                True,
                f"Healed modified document, copied {copied} assets",
                changes_made=True
            )

        return ActionResult(True, "Document already healthy")

    def _handle_document_renamed(self, change: DetectedChange) -> ActionResult:
        """Handle document rename (ID change)."""
        doc_path = change.source_path
        old_doc_id = change.details.get('old_doc_id')
        new_doc_id = change.details.get('new_doc_id')

        if not old_doc_id or not new_doc_id:
            return ActionResult(False, "Missing doc_id in rename details")

        # Find assets that need renaming
        doc_record = self.db.get_document_by_path(doc_path)
        if not doc_record:
            return ActionResult(False, "Document not in database")

        refs = self.db.get_document_references(doc_record['id'])
        renamed = []

        for ref in refs:
            old_filename = ref['filename']
            # Check if asset starts with old doc_id
            if old_filename.startswith(old_doc_id):
                new_filename = old_filename.replace(old_doc_id, new_doc_id, 1)

                old_path = Path(ref['path'])
                new_path = old_path.parent / new_filename

                if old_path.exists():
                    old_path.rename(new_path)
                    renamed.append((old_filename, new_filename))

                    # Update database
                    content_hash = compute_md5(new_path)
                    self.db.upsert_asset(
                        filename=new_filename,
                        path=new_path,
                        content_hash=content_hash,
                        size=new_path.stat().st_size
                    )

                    # Update markdown reference
                    self._update_document_reference(doc_path, old_filename, new_filename)

        if renamed:
            return ActionResult(
                True,
                f"Renamed {len(renamed)} assets",
                changes_made=True
            )

        return ActionResult(True, "No assets needed renaming")

    def _handle_asset_added(self, change: DetectedChange) -> ActionResult:
        """Handle new asset creation."""
        asset_path = change.source_path

        # Add to database
        try:
            asset = Asset.from_file(asset_path)
            self.db.upsert_asset(
                filename=asset.filename,
                path=asset_path,
                content_hash=asset.content_hash,
                size=asset.size
            )
            return ActionResult(True, f"Indexed new asset: {asset.filename}")
        except Exception as e:
            return ActionResult(False, f"Failed to index asset: {e}")

    def _handle_asset_removed(self, change: DetectedChange) -> ActionResult:
        """Handle asset removal or orphan detection."""
        asset_filename = change.details.get('asset')
        is_orphan = change.details.get('orphan', False)

        if is_orphan and asset_filename:
            # Mark as orphan in database
            asset_record = self.db.get_asset_by_filename(asset_filename)
            if asset_record:
                self.db.mark_asset_orphan(asset_record['id'])
                return ActionResult(True, f"Marked as orphan: {asset_filename}")

        return ActionResult(True, "Asset removal noted")

    def _find_asset_path(self, filename: str, preferred_dir: Optional[Path] = None) -> Optional[Path]:
        """Find an asset path, preferring a specific directory."""
        # First check preferred directory
        if preferred_dir:
            preferred_path = preferred_dir.parent / 'assets' / filename
            if preferred_path.exists():
                return preferred_path

        # Check database
        asset_record = self.db.get_asset_by_filename(filename)
        if asset_record:
            path = Path(asset_record['path'])
            if path.exists():
                return path

        # Search filesystem
        for ext in self.config.image_extensions:
            pattern = f"**/{filename}"
            matches = list(self.config.repo_root.glob(pattern))
            if matches:
                return matches[0]

        return None

    def _update_document_reference(self, doc_path: Path, old_filename: str, new_filename: str) -> None:
        """Update a filename reference in a document."""
        with open(doc_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # Update both ./assets/ and ../assets/ patterns
        content = content.replace(f'./assets/{old_filename}', f'./assets/{new_filename}')
        content = content.replace(f'../assets/{old_filename}', f'../assets/{new_filename}')

        # Write atomically
        temp_path = doc_path.with_suffix('.tmp')
        with open(temp_path, 'w', encoding='utf-8') as f:
            f.write(content)
        temp_path.rename(doc_path)
