"""Asset model and operations."""

import hashlib
from pathlib import Path
from datetime import datetime
from typing import Optional, Set
from dataclasses import dataclass


@dataclass
class Asset:
    """Represents a file asset (image, PDF, or other attachment)."""

    filename: str
    path: Path
    content_hash: Optional[str] = None
    size: Optional[int] = None

    # Image extensions we support
    IMAGE_EXTENSIONS: Set[str] = frozenset([
        '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.bmp', '.ico', '.tiff'
    ])

    # Attachment extensions (non-image files managed like assets)
    ATTACHMENT_EXTENSIONS: Set[str] = frozenset([
        '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
        '.zip', '.tar', '.gz', '.rar',
        '.mp3', '.mp4', '.avi', '.mov',
        '.txt', '.csv', '.json', '.xml'
    ])

    @classmethod
    def from_file(cls, path: Path) -> 'Asset':
        """Create an Asset from a file path."""
        content_hash = compute_md5(path)
        size = path.stat().st_size
        return cls(
            filename=path.name,
            path=path,
            content_hash=content_hash,
            size=size
        )

    @classmethod
    def is_image(cls, path: Path) -> bool:
        """Check if a path is an image file."""
        return path.suffix.lower() in cls.IMAGE_EXTENSIONS

    @classmethod
    def is_attachment(cls, path: Path) -> bool:
        """Check if a path is an attachment file (non-image asset)."""
        return path.suffix.lower() in cls.ATTACHMENT_EXTENSIONS

    @classmethod
    def is_managed_file(cls, path: Path) -> bool:
        """Check if a path is a managed file (image or attachment)."""
        return cls.is_image(path) or cls.is_attachment(path)

    def compute_hash(self) -> str:
        """Compute MD5 hash of the asset content."""
        if self.content_hash is None:
            self.content_hash = compute_md5(self.path)
        return self.content_hash


def compute_md5(path: Path) -> str:
    """Compute MD5 hash of a file."""
    hash_md5 = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            hash_md5.update(chunk)
    return hash_md5.hexdigest()


def inject_timestamp(filename: str) -> str:
    """Inject timestamp into filename to make it unique.

    Example: image.png -> image.20240208_143022.png
    """
    path = Path(filename)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    new_name = f"{path.stem}.{timestamp}{path.suffix}"
    return new_name


def inject_suffix(filename: str, suffix: int) -> str:
    """Inject numeric suffix into filename.

    Example: image.png -> image-copy-1.png
    """
    path = Path(filename)
    new_name = f"{path.stem}-copy-{suffix}{path.suffix}"
    return new_name
