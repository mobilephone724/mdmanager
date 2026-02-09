"""Downloader module for fetching external images to local storage."""

import hashlib
import mimetypes
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import urlparse, unquote
import urllib.request

from .asset import Asset, inject_timestamp
from .config import Config


@dataclass
class DownloadResult:
    """Result of a download operation."""
    success: bool
    local_path: Optional[Path] = None
    filename: Optional[str] = None
    original_url: str = ""
    message: str = ""
    content_hash: Optional[str] = None


class ImageDownloader:
    """Downloads external images to local storage."""

    # Common user agent to avoid being blocked
    USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

    # Timeout for download operations (seconds)
    TIMEOUT = 30

    # Maximum file size (10MB)
    MAX_SIZE = 10 * 1024 * 1024

    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config()
        self.downloaded_hashes: set = set()  # Track downloaded content to avoid duplicates
        # Use config values or defaults
        self.timeout = getattr(self.config, 'download_timeout', 30)
        self.max_size = getattr(self.config, 'max_download_size', 10 * 1024 * 1024)

    def download_image(self, url: str, target_dir: Path, doc_id: Optional[str] = None) -> DownloadResult:
        """Download an image from URL to local directory.

        Args:
            url: The external URL to download from
            target_dir: Local directory to save the file
            doc_id: Optional document ID for naming

        Returns:
            DownloadResult with success status and local path info
        """
        if not self._is_valid_url(url):
            return DownloadResult(False, original_url=url, message=f"Invalid URL: {url}")

        try:
            # Create request with headers
            req = urllib.request.Request(
                url,
                headers={
                    'User-Agent': self.USER_AGENT,
                    'Accept': 'image/*,*/*;q=0.8',
                }
            )

            # Download with timeout
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                # Check content type
                content_type = response.headers.get('Content-Type', '')
                if not content_type.startswith('image/'):
                    return DownloadResult(
                        False,
                        original_url=url,
                        message=f"Not an image (Content-Type: {content_type})"
                    )

                # Check content length
                content_length = response.headers.get('Content-Length')
                if content_length and int(content_length) > self.max_size:
                    return DownloadResult(
                        False,
                        original_url=url,
                        message=f"File too large: {content_length} bytes"
                    )

                # Read content
                data = response.read()
                if len(data) > self.max_size:
                    return DownloadResult(
                        False,
                        original_url=url,
                        message=f"File too large after download: {len(data)} bytes"
                    )

                # Compute hash for deduplication
                content_hash = hashlib.md5(data).hexdigest()
                if content_hash in self.downloaded_hashes:
                    return DownloadResult(
                        True,
                        original_url=url,
                        message="Duplicate content (already downloaded in this session)"
                    )

                # Generate filename
                filename = self._generate_filename(url, content_type, doc_id, target_dir)

                # Ensure target directory exists
                target_dir.mkdir(parents=True, exist_ok=True)
                local_path = target_dir / filename

                # Handle name collision
                if local_path.exists():
                    existing_hash = self._compute_file_hash(local_path)
                    if existing_hash == content_hash:
                        return DownloadResult(
                            True,
                            local_path=local_path,
                            filename=filename,
                            original_url=url,
                            message="File already exists with same content",
                            content_hash=content_hash
                        )
                    # Different content - rename
                    filename = inject_timestamp(filename)
                    local_path = target_dir / filename

                # Write file
                with open(local_path, 'wb') as f:
                    f.write(data)

                self.downloaded_hashes.add(content_hash)

                return DownloadResult(
                    True,
                    local_path=local_path,
                    filename=filename,
                    original_url=url,
                    message=f"Downloaded {len(data)} bytes",
                    content_hash=content_hash
                )

        except urllib.error.HTTPError as e:
            return DownloadResult(
                False,
                original_url=url,
                message=f"HTTP Error {e.code}: {e.reason}"
            )
        except urllib.error.URLError as e:
            return DownloadResult(
                False,
                original_url=url,
                message=f"URL Error: {e.reason}"
            )
        except TimeoutError:
            return DownloadResult(
                False,
                original_url=url,
                message=f"Download timed out after {self.timeout}s"
            )
        except Exception as e:
            return DownloadResult(
                False,
                original_url=url,
                message=f"Error: {str(e)}"
            )

    def _is_valid_url(self, url: str) -> bool:
        """Check if URL is valid and supported."""
        try:
            parsed = urlparse(url)
            return parsed.scheme in ('http', 'https') and bool(parsed.netloc)
        except Exception:
            return False

    def _generate_filename(self, url: str, content_type: str, doc_id: Optional[str], target_dir: Path) -> str:
        """Generate a filename for the downloaded image.

        Strategy:
        1. Try to extract filename from URL
        2. Use content-type to determine extension
        3. Generate a name with timestamp if needed
        """
        parsed = urlparse(url)
        path = unquote(parsed.path)

        # Try to get filename from URL
        original_name = Path(path).name

        # Get extension from content type or original name
        ext = self._get_extension(content_type, original_name)

        # Clean up the filename
        if original_name and '.' in original_name:
            # Use original name but sanitize it
            base = Path(original_name).stem
            base = self._sanitize_filename(base)
            # Limit length
            if len(base) > 50:
                base = base[:50]
        else:
            # Generate from URL hash
            base = f"img_{hashlib.md5(url.encode()).hexdigest()[:8]}"

        # Add timestamp for uniqueness
        timestamp = time.strftime("%Y%m%d_%H%M%S")

        if doc_id:
            filename = f"{doc_id}-{base}.{timestamp}{ext}"
        else:
            filename = f"{base}.{timestamp}{ext}"

        return filename

    def _get_extension(self, content_type: str, original_name: str) -> str:
        """Determine file extension from content type or original name."""
        # Try content type first
        ext = mimetypes.guess_extension(content_type.split(';')[0])
        if ext:
            return ext

        # Try original name
        if original_name and '.' in original_name:
            return Path(original_name).suffix

        # Default to .png
        return '.png'

    def _sanitize_filename(self, name: str) -> str:
        """Sanitize filename by removing/replacing invalid characters."""
        # Replace spaces and special chars
        name = re.sub(r'[^\w\-_.]', '_', name)
        # Remove multiple underscores
        name = re.sub(r'_+', '_', name)
        # Strip leading/trailing underscores
        name = name.strip('_')
        return name or "image"

    def _compute_file_hash(self, path: Path) -> str:
        """Compute MD5 hash of a file."""
        hash_md5 = hashlib.md5()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()


def should_download_url(url: str, config: Optional[Config] = None) -> bool:
    """Check if a URL should be downloaded based on configuration.

    This allows filtering of certain domains or patterns.
    """
    cfg = config or Config()

    # Get blocked domains from config (if any)
    blocked_domains = getattr(cfg, 'blocked_domains', [])
    allowed_domains = getattr(cfg, 'allowed_domains', [])

    try:
        parsed = urlparse(url)

        # Must have http or https scheme
        if parsed.scheme not in ('http', 'https'):
            return False

        # Must have a domain
        if not parsed.netloc:
            return False

        domain = parsed.netloc.lower()

        # Check blocked domains
        for blocked in blocked_domains:
            if blocked in domain:
                return False

        # Check allowed domains (if specified, only allow those)
        if allowed_domains:
            return any(allowed in domain for allowed in allowed_domains)

        return True
    except Exception:
        return False
