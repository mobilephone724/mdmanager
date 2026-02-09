"""Healer module for repairing document-asset relationships."""

import shutil
from pathlib import Path
from typing import List, Optional, Set, Tuple
from dataclasses import dataclass

from .database import Database
from .document import Document, ImageReference
from .asset import Asset, inject_timestamp, inject_suffix, compute_md5
from .config import Config
from .downloader import ImageDownloader, should_download_url


@dataclass
class RepairResult:
    """Result of a repair operation."""
    success: bool
    message: str
    action_taken: Optional[str] = None


class Healer:
    """Repairs document-asset relationships and handles conflicts."""

    def __init__(self, database: Database, config: Optional[Config] = None):
        self.db = database
        self.config = config or Config()
        self.repo_root = self.config.repo_root
        self.downloader = ImageDownloader(self.config)
        # Check if auto-download is enabled (default: True)
        self.auto_download = getattr(self.config, 'auto_download_external_images', True)

    def heal_document(self, doc_path: Path) -> List[RepairResult]:
        """Heal all missing assets for a document.

        This is the main entry point for healing a single document.
        """
        results = []

        try:
            doc = Document.from_file(doc_path)
        except Exception as e:
            return [RepairResult(False, f"Failed to read document: {e}")]

        # Get or create document record
        doc_record = self.db.get_document_by_path(doc_path)
        if doc_record:
            doc_id = doc_record['id']
        else:
            doc_id = self.db.upsert_document(
                path=doc_path,
                doc_id=doc.doc_id,
                content_hash=doc.content_hash
            )

        # Clear old references (we'll rebuild them)
        self.db.delete_all_document_references(doc_id)

        # Process each image reference
        for ref in doc.image_refs:
            if ref.is_external:
                # Handle external URL - download if enabled
                if self.auto_download:
                    result = self._heal_external_reference(doc, doc_id, ref)
                    results.append(result)
                continue

            result = self._heal_reference(doc, doc_id, ref)
            results.append(result)

        # Update document in database
        self.db.upsert_document(
            path=doc_path,
            doc_id=doc.doc_id,
            content_hash=doc.content_hash
        )

        return results

    def _heal_reference(self, doc: Document, doc_id: int, ref: ImageReference) -> RepairResult:
        """Heal a single image reference."""
        assets_dir = doc.get_assets_dir()
        expected_path = assets_dir / ref.filename

        # Check if asset already exists locally
        if expected_path.exists():
            # Verify it's in our database
            asset_record = self.db.get_asset_by_filename(ref.filename)
            if asset_record:
                self.db.create_reference(doc_id, asset_record['id'], ref.ref_path)
            else:
                # Add to database
                content_hash = compute_md5(expected_path)
                asset_id = self.db.upsert_asset(
                    filename=ref.filename,
                    path=expected_path,
                    content_hash=content_hash,
                    size=expected_path.stat().st_size
                )
                self.db.create_reference(doc_id, asset_id, ref.ref_path)

            return RepairResult(True, f"Asset exists: {ref.filename}", "verified")

        # Asset missing - search global pool
        source = self._find_asset_in_pool(ref.filename)

        if source:
            # Copy asset to local directory
            result = self._copy_asset_with_conflict_resolution(source, expected_path)

            if result.success:
                # Add to database
                content_hash = compute_md5(expected_path)
                asset_id = self.db.upsert_asset(
                    filename=expected_path.name,
                    path=expected_path,
                    content_hash=content_hash,
                    size=expected_path.stat().st_size
                )
                self.db.create_reference(doc_id, asset_id, ref.ref_path)

                # Update markdown if filename changed
                if expected_path.name != ref.filename:
                    self._update_markdown_reference(doc.path, ref.ref_path, expected_path.name)

            return result
        else:
            return RepairResult(False, f"Asset not found in pool: {ref.filename}", "missing")

    def _heal_external_reference(self, doc: Document, doc_id: int, ref: ImageReference) -> RepairResult:
        """Download external image and update reference to local path."""
        if not ref.ref_path:
            return RepairResult(False, "Empty external URL", "invalid")

        # Check if we should download this URL
        if not should_download_url(ref.ref_path, self.config):
            return RepairResult(True, f"Skipped download for: {ref.ref_path}", "skipped")

        assets_dir = doc.get_assets_dir()

        # Check if already downloaded (by URL in database)
        existing = self._find_downloaded_by_url(ref.ref_path)
        if existing:
            # Already downloaded - ensure local reference exists
            local_path = Path(existing['path'])
            if local_path.exists():
                # Update reference to local
                self._update_markdown_reference(doc.path, ref.ref_path, local_path.name)
                self.db.create_reference(doc_id, existing['id'], f"./assets/{local_path.name}")
                return RepairResult(True, f"Using existing download: {local_path.name}", "existing")

        # Download the image
        result = self.downloader.download_image(
            ref.ref_path,
            assets_dir,
            doc.doc_id
        )

        if not result.success:
            return RepairResult(False, f"Download failed: {result.message}", "download_failed")

        if not result.local_path:
            return RepairResult(True, result.message, "no_action")

        # Add to database
        asset_id = self.db.upsert_asset(
            filename=result.filename,
            path=result.local_path,
            content_hash=result.content_hash,
            size=result.local_path.stat().st_size
        )

        # Store URL mapping for future lookups
        self.db.store_url_mapping(ref.ref_path, asset_id)

        # Create reference
        self.db.create_reference(doc_id, asset_id, f"./assets/{result.filename}")

        # Update markdown to reference local file
        self._update_markdown_reference(doc.path, ref.ref_path, result.filename)

        return RepairResult(
            True,
            f"Downloaded to {result.filename}: {result.message}",
            "downloaded"
        )

    def _find_downloaded_by_url(self, url: str) -> Optional[dict]:
        """Find an asset by its original URL."""
        # Check in database by URL hash
        try:
            with self.db._connect() as conn:
                cursor = conn.execute(
                    """SELECT a.* FROM assets a
                       JOIN url_mappings u ON a.id = u.asset_id
                       WHERE u.url = ?""",
                    (url,)
                )
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception:
            return None

    def _find_asset_in_pool(self, filename: str) -> Optional[Path]:
        """Search for an asset in the global pool."""
        # First check database
        asset_record = self.db.get_asset_by_filename(filename)
        if asset_record:
            path = Path(asset_record['path'])
            if path.exists():
                return path

        # Search filesystem
        for ext in self.config.image_extensions:
            pattern = f"**/{filename}"
            matches = list(self.repo_root.glob(pattern))
            if matches:
                return matches[0]

        return None

    def _copy_asset_with_conflict_resolution(self, source: Path, target: Path) -> RepairResult:
        """Copy an asset with conflict resolution."""
        # Ensure assets directory exists
        target.parent.mkdir(parents=True, exist_ok=True)

        if not target.exists():
            # No conflict - simple copy
            shutil.copy2(source, target)
            return RepairResult(
                True,
                f"Copied {source.name} to {target.parent}",
                "copied"
            )

        # Target exists - check if same content
        source_hash = compute_md5(source)
        target_hash = compute_md5(target)

        if source_hash == target_hash:
            # Same content, no need to copy
            return RepairResult(
                True,
                f"Asset already exists with same content: {target.name}",
                "already_exists"
            )

        # Different content - resolve conflict
        return self._resolve_conflict(source, target, source_hash, target_hash)

    def _resolve_conflict(self, source: Path, target: Path,
                          source_hash: str, target_hash: str) -> RepairResult:
        """Resolve a naming conflict."""
        strategy = self.config.conflict_strategy

        if strategy == 'timestamp':
            new_name = inject_timestamp(source.name)
        elif strategy == 'suffix':
            # Find next available suffix
            counter = 1
            new_name = inject_suffix(source.name, counter)
            while (target.parent / new_name).exists():
                counter += 1
                new_name = inject_suffix(source.name, counter)
        else:
            # keep_both - use timestamp by default
            new_name = inject_timestamp(source.name)

        new_target = target.parent / new_name
        shutil.copy2(source, new_target)

        return RepairResult(
            True,
            f"Conflict resolved: renamed to {new_name}",
            f"renamed_to_{new_name}"
        )

    def _update_markdown_reference(self, doc_path: Path, old_ref: str, new_filename: str) -> None:
        """Update a markdown reference after rename."""
        # Determine new reference path
        if old_ref.startswith('../'):
            new_ref = f"../assets/{new_filename}"
        else:
            new_ref = f"./assets/{new_filename}"

        # Read and update content
        with open(doc_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # Replace the specific reference
        content = content.replace(old_ref, new_ref)

        # Write back atomically
        temp_path = doc_path.with_suffix('.tmp')
        with open(temp_path, 'w', encoding='utf-8') as f:
            f.write(content)
        temp_path.rename(doc_path)

    def check_integrity(self) -> List[dict]:
        """Check repository integrity and return list of issues."""
        issues = []

        # Check 1: Documents referencing non-existent assets
        for doc_record in self.db.get_all_documents('active'):
            doc_path = Path(doc_record['path'])
            if not doc_path.exists():
                issues.append({
                    'type': 'missing_document',
                    'path': str(doc_path),
                    'message': 'Document in DB but file does not exist'
                })
                continue

            try:
                doc = Document.from_file(doc_path)
                for ref in doc.image_refs:
                    if ref.is_external:
                        continue

                    expected_path = doc_path.parent / 'assets' / ref.filename
                    if not expected_path.exists():
                        issues.append({
                            'type': 'missing_asset',
                            'document': str(doc_path),
                            'asset': ref.filename,
                            'message': f'Referenced asset missing: {ref.filename}'
                        })
            except Exception as e:
                issues.append({
                    'type': 'parse_error',
                    'path': str(doc_path),
                    'message': str(e)
                })

        # Check 2: Assets with no references (orphans)
        for asset_record in self.db.get_all_assets('active'):
            refs = self.db.get_asset_references(asset_record['id'])
            if not refs:
                issues.append({
                    'type': 'orphan_asset',
                    'path': asset_record['path'],
                    'filename': asset_record['filename'],
                    'message': f'Asset has no references: {asset_record["filename"]}'
                })

        # Check 3: Assets referenced by multiple documents (cross-reference)
        for asset_record in self.db.get_all_assets('active'):
            refs = self.db.get_asset_references(asset_record['id'])
            if len(refs) > 1:
                doc_paths = [r['doc_path'] for r in refs]
                issues.append({
                    'type': 'cross_reference',
                    'asset': asset_record['filename'],
                    'documents': doc_paths,
                    'message': f'Asset referenced by multiple documents: {doc_paths}'
                })

        # Check 4: Same filename, different content (name collision)
        filename_map = {}
        for asset_record in self.db.get_all_assets('active'):
            filename = asset_record['filename']
            if filename in filename_map:
                # Check if same content
                existing = filename_map[filename]
                if existing['content_hash'] != asset_record['content_hash']:
                    issues.append({
                        'type': 'name_collision',
                        'filename': filename,
                        'paths': [existing['path'], asset_record['path']],
                        'message': f'Same name, different content: {filename}'
                    })
            else:
                filename_map[filename] = asset_record

        return issues

    def repair_all(self) -> dict:
        """Repair all documents in the repository."""
        results = {
            'documents_processed': 0,
            'assets_copied': 0,
            'errors': []
        }

        for doc_path in self.repo_root.rglob('*.md'):
            try:
                repair_results = self.heal_document(doc_path)
                results['documents_processed'] += 1

                for r in repair_results:
                    if r.action_taken == 'copied':
                        results['assets_copied'] += 1
            except Exception as e:
                results['errors'].append({
                    'path': str(doc_path),
                    'error': str(e)
                })

        return results

    def cleanup_orphans(self, move_to: Optional[Path] = None) -> List[str]:
        """Move orphan assets to orphans directory."""
        if move_to is None:
            move_to = self.repo_root / 'orphans'

        move_to.mkdir(parents=True, exist_ok=True)
        moved = []

        for asset_record in self.db.get_orphan_assets():
            asset_path = Path(asset_record['path'])
            if asset_path.exists():
                target = move_to / asset_record['filename']
                # Handle name collision in orphans
                counter = 1
                while target.exists():
                    stem = Path(asset_record['filename']).stem
                    suffix = Path(asset_record['filename']).suffix
                    target = move_to / f"{stem}_{counter}{suffix}"
                    counter += 1

                shutil.move(str(asset_path), str(target))
                moved.append(str(asset_path))

                # Update database
                self.db.mark_asset_orphan(asset_record['id'])

        return moved
