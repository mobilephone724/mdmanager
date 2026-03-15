"""Document model and operations."""

import re
import urllib.parse
from pathlib import Path
from typing import List, Optional, Set, Tuple, Dict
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
    is_cross_reference: bool = False  # True if ref is like "../assets/..."
    resolved_path: Optional[Path] = None  # Resolved absolute path if found


@dataclass
class DocReference:
    """Represents a link to another markdown document."""
    filename: str          # e.g., "other.md"
    ref_path: str          # e.g., "./other.md" or "../folder/other.md"
    link_text: str = ""    # The link text/display text
    is_external: bool = False  # True for http/https links
    resolved_path: Optional[Path] = None  # Absolute path if found


@dataclass
class Document:
    """Represents a markdown document."""

    path: Path
    content: str
    content_hash: Optional[str] = None
    image_refs: List[ImageReference] = field(default_factory=list)
    doc_refs: List['DocReference'] = field(default_factory=list)

    # Regex for matching image references
    IMG_REGEX = re.compile(
        r'!\[(.*?)\]\((.+?)\)',
        re.IGNORECASE
    )

    # Regex for matching markdown links [text](path)
    LINK_REGEX = re.compile(
        r'\[([^\]]+)\]\(([^)]+)\)',
        re.IGNORECASE
    )

    @classmethod
    def from_file(cls, path: Path) -> 'Document':
        """Load a document from a file."""
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()

        doc = cls(
            path=path,
            content=content
        )
        doc.content_hash = doc._compute_content_hash()
        doc.image_refs = doc._parse_image_references()
        doc.doc_refs = doc._parse_doc_references()
        return doc

    def _compute_content_hash(self) -> str:
        """Compute MD5 hash of document content."""
        return hashlib.md5(self.content.encode('utf-8')).hexdigest()

    def _parse_image_references(self) -> List[ImageReference]:
        """Parse all image references from markdown content."""
        refs = []

        all_extensions = Asset.IMAGE_EXTENSIONS | Asset.ATTACHMENT_EXTENSIONS

        for match in self.IMG_REGEX.finditer(self.content):
            alt_text = match.group(1)
            ref_path = match.group(2)

            if ref_path.startswith(('http://', 'https://')):
                refs.append(ImageReference(
                    filename='',
                    alt_text=alt_text,
                    ref_path=ref_path,
                    is_external=True
                ))
                continue

            filename = self._extract_filename_from_ref(ref_path, all_extensions)
            if filename:
                is_cross = ref_path.startswith('../') or self._is_cross_reference(ref_path)
                refs.append(ImageReference(
                    filename=filename,
                    alt_text=alt_text,
                    ref_path=ref_path,
                    is_external=False,
                    is_cross_reference=is_cross
                ))

        # Check markdown links for attachments
        for match in self.LINK_REGEX.finditer(self.content):
            link_text = match.group(1)
            ref_path = match.group(2)

            if ref_path.startswith(('http://', 'https://')):
                continue

            filename = self._extract_filename_from_ref(ref_path, Asset.ATTACHMENT_EXTENSIONS)
            if filename and not any(r.filename == filename for r in refs):
                is_cross = ref_path.startswith('../') or self._is_cross_reference(ref_path)
                refs.append(ImageReference(
                    filename=filename,
                    alt_text=link_text,
                    ref_path=ref_path,
                    is_external=False,
                    is_cross_reference=is_cross
                ))

        return refs

    def _parse_doc_references(self) -> List['DocReference']:
        """Parse all inter-document links from markdown content."""
        refs = []
        md_extensions = {'.md', '.markdown'}

        for match in self.LINK_REGEX.finditer(self.content):
            link_text = match.group(1)
            ref_path = match.group(2)

            # Skip external links
            if ref_path.startswith(('http://', 'https://')):
                continue

            # Check if it's a markdown file
            decoded_path = urllib.parse.unquote(ref_path)
            
            # Remove URL fragment (e.g., #section) if present
            path_without_fragment = decoded_path.split('#')[0]
            path_obj = Path(path_without_fragment)

            if path_obj.suffix.lower() in md_extensions:
                filename = path_obj.name
                refs.append(DocReference(
                    filename=filename,
                    ref_path=ref_path,
                    link_text=link_text,
                    is_external=False
                ))

        return refs

    def _extract_filename_from_ref(self, ref_path: str, valid_extensions: Set[str]) -> Optional[str]:
        """Extract filename from a reference path, handling URL encoding."""
        decoded_path = urllib.parse.unquote(ref_path)
        path_obj = Path(decoded_path)
        if path_obj.name:
            ext = path_obj.suffix.lower()
            if ext in valid_extensions:
                return path_obj.name
        return None

    def _is_cross_reference(self, ref_path: str) -> bool:
        """Check if reference points outside the document's directory."""
        if ref_path.startswith('../'):
            return True

        path_obj = Path(ref_path)
        try:
            doc_dir = self.path.parent
            resolved = (doc_dir / path_obj).resolve()
            try:
                resolved.relative_to(doc_dir)
                return False
            except ValueError:
                return True
        except Exception:
            return False

    def get_local_image_refs(self) -> List[ImageReference]:
        """Get only local (non-external) image references."""
        return [ref for ref in self.image_refs if not ref.is_external]

    def get_local_assets_dir(self) -> Path:
        """Get the local assets directory for this document (./assets)."""
        return self.path.parent / 'assets'

    def resolve_image_path(self, ref: ImageReference) -> Optional[Path]:
        """Resolve an image reference to an absolute path."""
        if ref.is_external:
            return None

        ref_path = urllib.parse.unquote(ref.ref_path)
        doc_dir = self.path.parent

        try:
            resolved = (doc_dir / ref_path).resolve()
            if resolved.exists():
                return resolved
        except Exception:
            pass

        return None

    def resolve_doc_path(self, ref: 'DocReference') -> Optional[Path]:
        """Resolve a document reference to an absolute path."""
        if ref.is_external:
            return None

        ref_path = urllib.parse.unquote(ref.ref_path)
        doc_dir = self.path.parent

        try:
            # Remove URL fragment if present before resolving
            path_without_fragment = ref_path.split('#')[0]
            resolved = (doc_dir / path_without_fragment).resolve()
            if resolved.exists():
                return resolved
        except Exception:
            pass

        return None

    def update_doc_reference(self, old_ref: str, new_ref: str) -> None:
        """Update a document reference in the content using regex to target only links."""
        # Escape special regex characters in old_ref for pattern matching
        escaped_ref = re.escape(old_ref)

        # Create regex pattern to match markdown links with this specific ref_path
        # Pattern: [text](old_ref) or [text](old_ref "title")
        pattern = r'\[([^\]]*)\]\(' + escaped_ref + r'(?:\s+"[^"]*")?\)'

        def replace_link(match):
            link_text = match.group(1)
            return f'[{link_text}]({new_ref})'

        # Replace only within markdown links
        self.content = re.sub(pattern, replace_link, self.content)
        self.doc_refs = self._parse_doc_references()
        self.content_hash = self._compute_content_hash()

    def get_missing_assets(self) -> List[ImageReference]:
        """Get list of referenced assets that don't exist locally."""
        missing = []

        for ref in self.image_refs:
            if ref.is_external:
                continue

            decoded_filename = urllib.parse.unquote(ref.filename)
            local_path = self.get_local_assets_dir() / decoded_filename
            if local_path.exists():
                continue

            resolved = self.resolve_image_path(ref)
            if not resolved:
                missing.append(ref)

        return missing

    def update_image_reference(self, old_ref: str, new_ref: str) -> None:
        """Update an image reference in the content."""
        self.content = self.content.replace(old_ref, new_ref)
        self.image_refs = self._parse_image_references()
        self.content_hash = self._compute_content_hash()

    def save(self, path: Optional[Path] = None) -> None:
        """Save the document to a file."""
        target_path = path or self.path
        temp_path = target_path.with_suffix('.tmp')
        with open(temp_path, 'w', encoding='utf-8') as f:
            f.write(self.content)
        temp_path.rename(target_path)


@dataclass
class DocumentChange:
    """Represents a change detected in a document."""

    doc_path: Path
    change_type: str
    added_refs: List[ImageReference] = field(default_factory=list)
    removed_refs: List[ImageReference] = field(default_factory=list)


class DocumentStore:
    """In-memory storage for documents and assets."""

    def __init__(self, repo_root: Optional[Path] = None):
        self.repo_root = repo_root or Path.cwd()
        self.documents: Dict[Path, Document] = {}
        self.assets: Dict[Path, Asset] = {}
        self._scanned = False

    def _is_ignored(self, path: Path) -> bool:
        """Check if a path should be ignored based on ignore patterns."""
        try:
            rel_path = path.relative_to(self.repo_root)
        except ValueError:
            return False

        rel_str = str(rel_path)

        # Check against ignore patterns
        for pattern in ['.git', '.gitignore', '.obsidian', '.claude', '.vscode',
                        '__pycache__', '*.pyc', '.DS_Store', 'orphans',
                        'node_modules', '.venv', 'venv', 'build', 'dist']:
            if pattern.endswith('/**'):
                if rel_str.startswith(pattern[:-3]):
                    return True
            elif pattern.startswith('*'):
                if rel_str.endswith(pattern[1:]):
                    return True
            elif pattern in rel_str:
                return True

        return False

    def scan(self) -> Tuple[List[Document], List[Asset]]:
        """Scan repository and load all documents and assets."""
        self.documents.clear()
        self.assets.clear()

        for ext in {'.md', '.markdown'}:
            for doc_path in self.repo_root.rglob(f'*{ext}'):
                if self._is_ignored(doc_path):
                    continue
                try:
                    doc = Document.from_file(doc_path)
                    self.documents[doc_path] = doc
                except Exception as e:
                    print(f"Warning: Failed to parse {doc_path}: {e}")

        all_asset_exts = Asset.IMAGE_EXTENSIONS | Asset.ATTACHMENT_EXTENSIONS
        for img_path in self.repo_root.rglob('*'):
            if self._is_ignored(img_path):
                continue
            if img_path.is_file() and img_path.suffix.lower() in all_asset_exts:
                try:
                    asset = Asset.from_file(img_path)
                    self.assets[img_path] = asset
                except Exception as e:
                    print(f"Warning: Failed to process {img_path}: {e}")

        self._scanned = True
        return list(self.documents.values()), list(self.assets.values())

    def find_asset_by_filename(self, filename: str) -> Optional[Asset]:
        """Find an asset by filename across all directories."""
        for path, asset in self.assets.items():
            if asset.filename == filename:
                return asset
        return None

    def find_assets_by_filename(self, filename: str) -> List[Asset]:
        """Find all assets with the given filename."""
        return [asset for asset in self.assets.values() if asset.filename == filename]

    def find_document_by_filename(self, filename: str) -> Optional[Path]:
        """Find a markdown document by filename across all directories."""
        for doc_path in self.documents.keys():
            if doc_path.name == filename:
                return doc_path
        return None

    def get_document(self, path: Path) -> Optional[Document]:
        """Get a document by path."""
        return self.documents.get(path)

    def add_document(self, doc: Document) -> None:
        """Add or update a document."""
        self.documents[doc.path] = doc

    def add_asset(self, asset: Asset) -> None:
        """Add or update an asset."""
        self.assets[asset.path] = asset

    def remove_document(self, path: Path) -> None:
        """Remove a document."""
        if path in self.documents:
            del self.documents[path]

    def remove_asset(self, path: Path) -> None:
        """Remove an asset."""
        if path in self.assets:
            del self.assets[path]

    def scan_for_orphan_assets(self) -> List[Asset]:
        """Find all assets that are not referenced by any document.

        After repair, the original files in other directories become orphans
        because documents now reference local copies.
        """
        orphans: List[Asset] = []

        # Build set of all referenced file paths (resolved to absolute paths)
        referenced_paths: Set[Path] = set()

        for doc in self.documents.values():
            for ref in doc.image_refs:
                if ref.is_external:
                    continue
                # Resolve the reference to an absolute path
                resolved = doc.resolve_image_path(ref)
                if resolved:
                    referenced_paths.add(resolved.resolve())

        # Check each asset - is its specific path referenced?
        for asset_path, asset in list(self.assets.items()):
            asset_abs = asset_path.resolve()
            if asset_abs not in referenced_paths:
                # Double-check the file exists
                if asset_path.exists():
                    orphans.append(asset)

        # Also scan filesystem for assets that might not be tracked
        # Skip the orphans directory
        all_asset_exts = Asset.IMAGE_EXTENSIONS | Asset.ATTACHMENT_EXTENSIONS
        for assets_dir in self.repo_root.rglob('assets'):
            if assets_dir.is_dir() and not self._is_ignored(assets_dir):
                for file_path in assets_dir.iterdir():
                    if file_path.is_file() and file_path.suffix.lower() in all_asset_exts:
                        resolved_path = file_path.resolve()
                        # Check if already tracked or in orphans
                        already_known = any(
                            a.path.resolve() == resolved_path
                            for a in list(self.assets.values()) + orphans
                        )
                        if not already_known and resolved_path not in referenced_paths:
                            try:
                                orphan_asset = Asset.from_file(file_path)
                                orphans.append(orphan_asset)
                                self.assets[file_path] = orphan_asset
                            except Exception:
                                pass

        return orphans


def find_all_documents(repo_root: Path, extensions: Optional[Set[str]] = None) -> List[Path]:
    """Find all markdown documents in a repository."""
    if extensions is None:
        extensions = {'.md', '.markdown'}

    docs = []
    for ext in extensions:
        docs.extend(repo_root.rglob(f'*{ext}'))

    return sorted(docs)


def scan_repository(repo_root: Path) -> Tuple[List[Document], List[Asset]]:
    """Scan repository and return all documents and assets."""
    store = DocumentStore(repo_root)
    return store.scan()
