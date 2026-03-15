"""Healer module for repairing document-asset relationships."""

import os
import shutil
import urllib.parse
from pathlib import Path
from typing import List, Optional, Set, Tuple
from dataclasses import dataclass

from .document import Document, ImageReference, DocReference, DocumentStore
from .asset import Asset, inject_timestamp, compute_md5
from .config import Config
from .downloader import ImageDownloader, should_download_url
from .utils.path_utils import compute_shortest_relative_path, normalize_relative_path, has_redundant_navigation


def encode_image_path(filename: str) -> str:
    """URL-encode a filename for use in markdown image paths.

    Only encodes characters that need to be encoded in URLs (spaces, etc.)
    but keeps common filename characters intact.
    """
    # Quote special characters, but keep safe characters that are common in filenames
    safe_chars = '/_.-'
    return urllib.parse.quote(filename, safe=safe_chars)


def extract_fragment(ref_path: str) -> str:
    """Extract URL fragment from a reference path.
    
    Args:
        ref_path: The reference path (e.g., "./doc.md#section")
        
    Returns:
        The fragment part including #, or empty string if no fragment
        
    Examples:
        >>> extract_fragment("./doc.md#section")
        "#section"
        >>> extract_fragment("./doc.md")
        ""
    """
    if '#' in ref_path:
        return '#' + ref_path.split('#', 1)[1]
    return ''


def preserve_fragment(old_ref: str, new_ref: str) -> str:
    """Preserve URL fragment from old reference when updating to new reference.
    
    Args:
        old_ref: The original reference path
        new_ref: The new reference path
        
    Returns:
        The new reference with fragment preserved from old reference
        
    Examples:
        >>> preserve_fragment("./old.md#section", "../new.md")
        "../new.md#section"
    """
    fragment = extract_fragment(old_ref)
    if fragment:
        return new_ref + fragment
    return new_ref


@dataclass
class RepairResult:
    """Result of a repair operation."""
    success: bool
    message: str
    action_taken: Optional[str] = None


class Healer:
    """Repairs document-asset relationships and handles cross-references."""

    def __init__(self, store: DocumentStore, config: Optional[Config] = None):
        self.store = store
        self.config = config or Config()
        self.repo_root = self.config.repo_root
        self.downloader = ImageDownloader(self.config)
        self.auto_download = getattr(self.config, 'auto_download_external_images', True)

    def heal_all(self) -> dict:
        """Heal all documents in the repository."""
        results = {
            'documents_processed': 0,
            'assets_copied': 0,
            'cross_references_fixed': 0,
            'external_downloaded': 0,
            'doc_links_fixed': 0,
            'errors': []
        }

        # Scan the repository
        self.store.scan()

        for doc in list(self.store.documents.values()):
            try:
                doc_results = self.heal_document(doc.path)
                results['documents_processed'] += 1

                for r in doc_results:
                    if r.action_taken == 'copied':
                        results['assets_copied'] += 1
                    elif r.action_taken == 'cross_reference_fixed':
                        results['cross_references_fixed'] += 1
                    elif r.action_taken == 'downloaded':
                        results['external_downloaded'] += 1
                    elif r.action_taken == 'doc_link_fixed':
                        results['doc_links_fixed'] += 1
            except Exception as e:
                results['errors'].append({
                    'path': str(doc.path),
                    'error': str(e)
                })

        return results

    def heal_document(self, doc_path: Path) -> List[RepairResult]:
        """Heal all missing assets for a document."""
        results = []

        # Get or load document
        doc = self.store.get_document(doc_path)
        if doc is None:
            try:
                doc = Document.from_file(doc_path)
                self.store.add_document(doc)
            except Exception as e:
                return [RepairResult(False, f"Failed to read document: {e}")]

        # Process each image reference
        for ref in doc.image_refs:
            if ref.is_external:
                if self.auto_download:
                    result = self._heal_external_reference(doc, ref)
                    results.append(result)
                continue

            result = self._heal_reference(doc, ref)
            results.append(result)

        # Process each document reference
        for ref in doc.doc_refs:
            if ref.is_external:
                continue
            result = self._heal_doc_reference(doc, ref)
            results.append(result)

        return results

    def _heal_reference(self, doc: Document, ref: ImageReference) -> RepairResult:
        """Heal a single image reference."""
        local_assets_dir = doc.get_local_assets_dir()
        expected_path = local_assets_dir / ref.filename

        # Check if asset already exists locally
        if expected_path.exists():
            # Update store
            if expected_path not in self.store.assets:
                asset = Asset.from_file(expected_path)
                self.store.add_asset(asset)
            return RepairResult(True, f"Asset exists: {ref.filename}", "verified")

        # Asset missing locally - need to find and copy it
        # First, check if the reference resolves to an existing file elsewhere
        source_path = doc.resolve_image_path(ref)

        if source_path and source_path.exists():
            # This is a cross-reference - copy to local assets
            return self._copy_asset_to_local(doc, ref, source_path, local_assets_dir)

        # Try to find the asset by filename anywhere in the repository
        asset = self.store.find_asset_by_filename(ref.filename)
        if asset and asset.path.exists():
            return self._copy_asset_to_local(doc, ref, asset.path, local_assets_dir)

        # Search filesystem as last resort
        all_exts = Asset.IMAGE_EXTENSIONS | Asset.ATTACHMENT_EXTENSIONS
        for found_path in self.repo_root.rglob(ref.filename):
            if found_path.is_file() and found_path.suffix.lower() in all_exts:
                return self._copy_asset_to_local(doc, ref, found_path, local_assets_dir)

        return RepairResult(False, f"Asset not found: {ref.filename}", "missing")

    def _copy_asset_to_local(self, doc: Document, ref: ImageReference,
                              source_path: Path, local_assets_dir: Path) -> RepairResult:
        """Copy an asset to the local assets directory and update reference."""
        local_assets_dir.mkdir(parents=True, exist_ok=True)

        target_path = local_assets_dir / ref.filename

        # Handle name collision
        if target_path.exists():
            source_hash = compute_md5(source_path)
            target_hash = compute_md5(target_path)

            if source_hash == target_hash:
                # Same content, just update the reference
                self._update_markdown_reference(doc, ref.ref_path, ref.filename)
                return RepairResult(
                    True,
                    f"Asset already exists with same content: {ref.filename}",
                    "cross_reference_fixed"
                )
            else:
                # Different content - rename
                new_filename = inject_timestamp(ref.filename)
                target_path = local_assets_dir / new_filename

        # Copy the asset
        try:
            shutil.copy2(source_path, target_path)

            # Add to store
            asset = Asset.from_file(target_path)
            self.store.add_asset(asset)

            # Update markdown reference
            final_filename = target_path.name
            self._update_markdown_reference(doc, ref.ref_path, final_filename)

            action = "cross_reference_fixed" if ref.is_cross_reference else "copied"
            return RepairResult(
                True,
                f"Copied {ref.filename} to local assets as {final_filename}",
                action
            )
        except Exception as e:
            return RepairResult(False, f"Failed to copy asset: {e}", "error")

    def _heal_external_reference(self, doc: Document, ref: ImageReference) -> RepairResult:
        """Download external image and update reference to local path."""
        if not ref.ref_path:
            return RepairResult(False, "Empty external URL", "invalid")

        if not should_download_url(ref.ref_path, self.config):
            return RepairResult(True, f"Skipped download for: {ref.ref_path}", "skipped")

        assets_dir = doc.get_local_assets_dir()

        # Download the image
        result = self.downloader.download_image(
            ref.ref_path,
            assets_dir,
            None  # No doc_id needed anymore
        )

        if not result.success:
            return RepairResult(False, f"Download failed: {result.message}", "download_failed")

        if not result.local_path:
            return RepairResult(True, result.message, "no_action")

        # Add to store
        asset = Asset.from_file(result.local_path)
        self.store.add_asset(asset)

        # Update markdown to reference local file
        self._update_markdown_reference(doc, ref.ref_path, result.filename)

        return RepairResult(
            True,
            f"Downloaded to {result.filename}: {result.message}",
            "downloaded"
        )

    def _update_markdown_reference(self, doc: Document, old_ref: str, new_filename: str) -> None:
        """Update a markdown reference after copying/moving asset."""
        # URL-encode the filename if it contains special characters (spaces, etc.)
        encoded_filename = encode_image_path(new_filename)
        new_ref = f"./assets/{encoded_filename}"

        # Update document content
        doc.update_image_reference(old_ref, new_ref)

        # Save document
        doc.save()

    def _heal_doc_reference(self, doc: Document, ref: DocReference) -> RepairResult:
        """Heal a single inter-document link reference.

        1. Check if the path has redundant navigation segments
        2. Check if target exists at resolved path
        3. If target not found, search for target by filename in repository
        4. Update the link with correct relative path
        """
        # First, check if the current path has redundant navigation segments
        has_redundant = has_redundant_navigation(ref.ref_path)
        
        # Try to resolve the doc reference to an existing path
        resolved_path = doc.resolve_doc_path(ref)
        
        # Check if target exists
        if resolved_path and resolved_path.exists():
            # Target exists - compute the shortest path
            shortest_path = self._compute_relative_doc_path(doc.path, resolved_path)
            normalized_current = normalize_relative_path(ref.ref_path)
            
            # Fix if either:
            # 1. The original path had redundant navigation segments, OR  
            # 2. The normalized current path is different (e.g., wrong path to right file)
            if has_redundant or normalized_current != shortest_path:
                # Preserve any URL fragment from the original reference
                new_ref_with_fragment = preserve_fragment(ref.ref_path, shortest_path)
                doc.update_doc_reference(ref.ref_path, new_ref_with_fragment)
                doc.save()
                return RepairResult(
                    True,
                    f"Normalized doc link: {ref.ref_path} -> {new_ref_with_fragment}",
                    "doc_link_fixed"
                )
            
            # Link is valid and normalized, no fix needed
            return RepairResult(True, f"Doc link valid: {ref.filename}", "verified")

        # Link is broken - search for the target document by filename
        target_path = self.store.find_document_by_filename(ref.filename)

        if target_path is None:
            # Also search filesystem as fallback
            for ext in ['.md', '.markdown']:
                for found_path in self.repo_root.rglob(f'*{ext}'):
                    if found_path.name == ref.filename:
                        target_path = found_path
                        break
                if target_path:
                    break

        if target_path is None:
            return RepairResult(False, f"Target document not found: {ref.filename}", "missing_doc")

        # Compute the correct relative path from source doc to target doc
        new_relative_path = self._compute_relative_doc_path(doc.path, target_path)

        # Preserve any URL fragment from the original reference
        new_ref_with_fragment = preserve_fragment(ref.ref_path, new_relative_path)

        # Update the document reference
        doc.update_doc_reference(ref.ref_path, new_ref_with_fragment)
        doc.save()

        return RepairResult(
            True,
            f"Fixed doc link: {ref.filename} -> {new_ref_with_fragment}",
            "doc_link_fixed"
        )

    def _compute_relative_doc_path(self, from_doc: Path, to_doc: Path) -> str:
        """Compute relative path from one document to another.
        
        Uses compute_shortest_relative_path to ensure the path is normalized
        and contains no redundant segments (e.g., ../../a/b/../../a/b).
        """
        return compute_shortest_relative_path(from_doc, to_doc)

    def check_integrity(self) -> List[dict]:
        """Check repository integrity and return list of issues."""
        issues = []

        # Ensure we have scanned
        if not self.store._scanned:
            self.store.scan()

        # Check 1: Documents referencing non-existent local assets
        for doc in self.store.documents.values():
            for ref in doc.image_refs:
                if ref.is_external:
                    continue

                local_path = doc.get_local_assets_dir() / ref.filename
                if local_path.exists():
                    continue

                # Check if it exists elsewhere (cross-reference)
                resolved = doc.resolve_image_path(ref)
                if resolved and resolved.exists():
                    issues.append({
                        'type': 'cross_reference',
                        'document': str(doc.path),
                        'asset': ref.filename,
                        'current_location': str(resolved),
                        'message': f'Asset referenced from outside: {ref.ref_path}'
                    })
                else:
                    issues.append({
                        'type': 'missing_asset',
                        'document': str(doc.path),
                        'asset': ref.filename,
                        'message': f'Referenced asset missing: {ref.filename}'
                    })

        # Check 2: Find orphan assets using the new scan_for_orphan_assets method
        orphans = self.store.scan_for_orphan_assets()
        for asset in orphans:
            issues.append({
                'type': 'orphan_asset',
                'path': str(asset.path),
                'filename': asset.filename,
                'message': f'Asset has no references: {asset.filename}'
            })

        # Check 3: Documents with broken inter-document links
        for doc in self.store.documents.values():
            for ref in doc.doc_refs:
                if ref.is_external:
                    continue

                # Try to resolve the doc reference
                resolved = doc.resolve_doc_path(ref)

                if resolved and resolved.exists():
                    continue  # Link is valid

                # Link is broken - check if target exists elsewhere
                target_path = self.store.find_document_by_filename(ref.filename)
                if target_path is None:
                    # Target document doesn't exist anywhere
                    issues.append({
                        'type': 'missing_doc',
                        'document': str(doc.path),
                        'target': ref.filename,
                        'message': f'Target document missing: {ref.filename}'
                    })
                else:
                    # Target exists elsewhere - link path is wrong
                    issues.append({
                        'type': 'broken_doc_link',
                        'document': str(doc.path),
                        'target': ref.filename,
                        'current_path': ref.ref_path,
                        'correct_location': str(target_path),
                        'message': f'Doc link broken: {ref.ref_path} -> {ref.filename}'
                    })

        return issues

    def cleanup_orphans(self, move_to: Optional[Path] = None) -> List[str]:
        """Move orphan assets to orphans directory."""
        if move_to is None:
            move_to = self.repo_root / 'orphans'

        move_to.mkdir(parents=True, exist_ok=True)
        moved = []

        # CRITICAL: Must scan first to populate documents and assets!
        if not self.store._scanned:
            print("Warning: Store not scanned, running scan now...")
            self.store.scan()

        # Use the new scan_for_orphan_assets method
        orphans = self.store.scan_for_orphan_assets()

        for asset in orphans:
            if asset.path.exists():
                target = move_to / asset.filename
                # Handle name collision in orphans
                counter = 1
                while target.exists():
                    stem = Path(asset.filename).stem
                    suffix = Path(asset.filename).suffix
                    target = move_to / f"{stem}_{counter}{suffix}"
                    counter += 1

                shutil.move(str(asset.path), str(target))
                moved.append(str(asset.path))
                self.store.remove_asset(asset.path)

        return moved
