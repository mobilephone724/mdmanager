"""Document model and operations."""

import re
import urllib.parse
from pathlib import Path
from typing import List, Optional, Set, Tuple
from dataclasses import dataclass, field
import hashlib

from .asset import Asset


@dataclass
class ImageReference:
    """Represents an image reference in a markdown document."""

    filename: str
    alt_text: str
    ref_path: str  # Path as written in markdown
    is_external: bool = False


@dataclass
class Document:
    """Represents a markdown document."""

    path: Path
    content: str
    doc_id: Optional[str] = None
    content_hash: Optional[str] = None
    image_refs: List[ImageReference] = field(default_factory=list)

    # Regex for matching image references
    # Matches: ![alt](./assets/filename.ext) or ![alt](../assets/filename.ext)
    IMG_REGEX = re.compile(
        r'!\[(.*?)\]\((.+?)\)',
        re.IGNORECASE
    )

    # Asset path patterns
    ASSET_PATTERNS = [
        re.compile(r'^\.\/assets\/(.+)$', re.IGNORECASE),
        re.compile(r'^\.\.\/assets\/(.+)$', re.IGNORECASE),
        re.compile(r'^assets\/(.+)$', re.IGNORECASE),
    ]

    @classmethod
    def from_file(cls, path: Path) -> 'Document':
        """Load a document from a file."""
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()

        doc = cls(
            path=path,
            content=content
        )
        doc.doc_id = doc._extract_doc_id()
        doc.content_hash = doc._compute_content_hash()
        doc.image_refs = doc._parse_image_references()
        return doc

    def _extract_doc_id(self) -> Optional[str]:
        """Extract document ID from filename.

        Format: ${4-digit-id}-${title}.md
        Example: 0016-hashjoin.md -> 0016
        """
        match = re.match(r'^(\d{4})-', self.path.name)
        return match.group(1) if match else None

    def _compute_content_hash(self) -> str:
        """Compute MD5 hash of document content."""
        return hashlib.md5(self.content.encode('utf-8')).hexdigest()

    def _parse_image_references(self) -> List[ImageReference]:
        """Parse all image references from markdown content."""
        refs = []
        for match in self.IMG_REGEX.finditer(self.content):
            alt_text = match.group(1)
            ref_path = match.group(2)

            # Check if external URL
            if ref_path.startswith(('http://', 'https://')):
                refs.append(ImageReference(
                    filename='',  # External URLs don't have local filenames
                    alt_text=alt_text,
                    ref_path=ref_path,
                    is_external=True
                ))
                continue

            # Try to extract filename from asset path patterns
            filename = self._extract_filename_from_ref(ref_path)
            if filename:
                refs.append(ImageReference(
                    filename=filename,
                    alt_text=alt_text,
                    ref_path=ref_path,
                    is_external=False
                ))

        return refs

    def _extract_filename_from_ref(self, ref_path: str) -> Optional[str]:
        """Extract filename from a reference path, handling URL encoding."""
        # URL decode the path (handle %20, etc.)
        decoded_path = urllib.parse.unquote(ref_path)

        for pattern in self.ASSET_PATTERNS:
            match = pattern.match(decoded_path)
            if match:
                return match.group(1)
        return None

    def get_local_image_refs(self) -> List[ImageReference]:
        """Get only local (non-external) image references."""
        return [ref for ref in self.image_refs if not ref.is_external]

    def get_assets_dir(self) -> Path:
        """Get the assets directory for this document."""
        return self.path.parent / 'assets'

    def get_missing_assets(self) -> List[ImageReference]:
        """Get list of referenced assets that don't exist locally."""
        missing = []
        assets_dir = self.get_assets_dir()

        for ref in self.image_refs:
            if ref.is_external:
                continue

            # Handle URL-encoded filename
            decoded_filename = urllib.parse.unquote(ref.filename)
            expected_path = assets_dir / decoded_filename
            if not expected_path.exists():
                missing.append(ref)

        return missing

    def update_image_reference(self, old_ref: str, new_ref: str) -> str:
        """Update an image reference in the content.

        Returns the updated content.
        """
        # Replace only the path part, keeping the alt text
        pattern = re.escape(old_ref)
        return re.sub(pattern, new_ref, self.content)

    def save(self, path: Optional[Path] = None) -> None:
        """Save the document to a file."""
        target_path = path or self.path
        # Atomic write: write to temp file then rename
        temp_path = target_path.with_suffix('.tmp')
        with open(temp_path, 'w', encoding='utf-8') as f:
            f.write(self.content)
        temp_path.rename(target_path)


@dataclass
class DocumentChange:
    """Represents a change detected in a document."""

    doc_path: Path
    change_type: str  # 'created', 'modified', 'deleted', 'renamed'
    old_doc_id: Optional[str] = None
    new_doc_id: Optional[str] = None
    added_refs: List[ImageReference] = field(default_factory=list)
    removed_refs: List[ImageReference] = field(default_factory=list)


def find_all_documents(repo_root: Path, extensions: Optional[Set[str]] = None) -> List[Path]:
    """Find all markdown documents in a repository."""
    if extensions is None:
        extensions = {'.md'}

    docs = []
    for ext in extensions:
        docs.extend(repo_root.rglob(f'*{ext}'))

    return sorted(docs)


def scan_repository(repo_root: Path) -> Tuple[List[Document], List[Asset]]:
    """Scan repository and return all documents and assets."""
    docs = []
    assets = []

    # Find all documents
    for doc_path in find_all_documents(repo_root):
        try:
            doc = Document.from_file(doc_path)
            docs.append(doc)
        except Exception as e:
            print(f"Warning: Failed to parse {doc_path}: {e}")

    # Find all assets (images)
    for img_path in repo_root.rglob('*'):
        if Asset.is_image(img_path):
            try:
                asset = Asset.from_file(img_path)
                assets.append(asset)
            except Exception as e:
                print(f"Warning: Failed to process {img_path}: {e}")

    return docs, assets
