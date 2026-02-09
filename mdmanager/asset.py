"""Asset model and operations."""

import hashlib
import re
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Set
from dataclasses import dataclass


@dataclass
class Asset:
    """Represents an image asset."""

    filename: str
    path: Path
    content_hash: Optional[str] = None
    size: Optional[int] = None

    # Image extensions we support
    IMAGE_EXTENSIONS: Set[str] = frozenset([
        '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp'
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


def extract_doc_id_from_asset(filename: str) -> Optional[str]:
    """Extract document ID from asset filename.

    Asset format: ${doc-id}-${seq-num}-${name}.${timestamp}.{ext}
    Example: 0016-001-parallel_one-pass_hash_join.2024_02_12_1707674700.svg
             -> 0016
    """
    # Match 4-digit document ID at start of filename
    match = re.match(r'^(\d{4})-', filename)
    return match.group(1) if match else None


def generate_asset_filename(doc_id: str, seq_num: int, name: str, ext: str) -> str:
    """Generate a new asset filename following the naming convention.

    Format: ${doc-id}-${seq-num}-${name}.${timestamp}.{ext}
    """
    timestamp = int(datetime.now().timestamp())
    timestamp_str = datetime.now().strftime("%Y_%m_%d_%H%M%S")
    return f"{doc_id}-{seq_num:03d}-{name}.{timestamp_str}{ext}"
