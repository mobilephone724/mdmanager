"""Action engine for executing repairs and handling cross-reference scenarios."""

import shutil
from pathlib import Path
from typing import Optional, List
from dataclasses import dataclass

from .document import Document, DocumentStore
from .asset import Asset, compute_md5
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

    def __init__(self, store: DocumentStore, config: Optional[Config] = None):
        self.store = store
        self.config = config or Config()
        self.healer = Healer(store, config)

    def execute(self, change: DetectedChange) -> ActionResult:
        """Execute the appropriate action for a detected change."""
        handlers = {
            ChangeType.CROSS_REFERENCE_FOUND: self._handle_cross_reference,
            ChangeType.MISSING_ASSET: self._handle_missing_asset,
            ChangeType.DOCUMENT_CREATED: self._handle_document_created,
            ChangeType.DOCUMENT_MODIFIED: self._handle_document_modified,
            ChangeType.DOCUMENT_DELETED: self._handle_document_deleted,
        }

        handler = handlers.get(change.change_type)
        if handler:
            return handler(change)

        return ActionResult(False, f"No handler for {change.change_type}")

    def _handle_cross_reference(self, change: DetectedChange) -> ActionResult:
        """Handle cross-reference: copy asset to local document directory."""
        source_path = change.source_path
        target_doc_path = change.target_path
        asset_filename = change.details.get('asset')
        ref_path = change.details.get('ref_path')

        if not target_doc_path or not asset_filename:
            return ActionResult(False, "Missing target or asset in cross-reference details")

        if not source_path.exists():
            return ActionResult(False, f"Source asset not found: {source_path}")

        # Load document
        doc = self.store.get_document(target_doc_path)
        if doc is None:
            try:
                doc = Document.from_file(target_doc_path)
                self.store.add_document(doc)
            except Exception as e:
                return ActionResult(False, f"Failed to load document: {e}")

        # Find the image reference
        target_ref = None
        for ref in doc.image_refs:
            if ref.filename == asset_filename:
                target_ref = ref
                break

        if target_ref is None:
            return ActionResult(False, f"Reference not found in document: {asset_filename}")

        # Copy asset to local directory
        result = self.healer._copy_asset_to_local(
            doc, target_ref, source_path, doc.get_local_assets_dir()
        )

        return ActionResult(
            result.success,
            result.message,
            result.action_taken in ('copied', 'cross_reference_fixed')
        )

    def _handle_missing_asset(self, change: DetectedChange) -> ActionResult:
        """Handle missing asset - try to find it in the repository."""
        doc_path = change.source_path
        asset_filename = change.details.get('asset')

        if not asset_filename:
            return ActionResult(False, "Missing asset filename")

        # Try to find the asset anywhere in the repository
        for found_path in self.config.repo_root.rglob(asset_filename):
            if found_path.is_file() and Asset.is_image(found_path):
                # Load document
                doc = self.store.get_document(doc_path)
                if doc is None:
                    try:
                        doc = Document.from_file(doc_path)
                        self.store.add_document(doc)
                    except Exception as e:
                        return ActionResult(False, f"Failed to load document: {e}")

                # Find the reference
                target_ref = None
                for ref in doc.image_refs:
                    if ref.filename == asset_filename:
                        target_ref = ref
                        break

                if target_ref:
                    result = self.healer._copy_asset_to_local(
                        doc, target_ref, found_path, doc.get_local_assets_dir()
                    )
                    return ActionResult(
                        result.success,
                        result.message,
                        result.action_taken in ('copied', 'cross_reference_fixed')
                    )

        return ActionResult(False, f"Could not find asset: {asset_filename}")

    def _handle_document_created(self, change: DetectedChange) -> ActionResult:
        """Handle new document creation."""
        doc_path = change.source_path

        # Run healer on the new document
        results = self.healer.heal_document(doc_path)

        copied = sum(1 for r in results if r.action_taken in ('copied', 'cross_reference_fixed'))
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

        copied = sum(1 for r in results if r.action_taken in ('copied', 'cross_reference_fixed'))
        if copied > 0:
            return ActionResult(
                True,
                f"Healed modified document, copied {copied} assets",
                changes_made=True
            )

        return ActionResult(True, "Document already healthy")

    def _handle_document_deleted(self, change: DetectedChange) -> ActionResult:
        """Handle document deletion."""
        doc_path = change.source_path
        self.store.remove_document(doc_path)
        return ActionResult(True, "Document removed from store")
