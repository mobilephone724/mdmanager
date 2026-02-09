"""Configuration management for mdmanager."""

import os
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Set


@dataclass
class Config:
    """Configuration for mdmanager."""

    # Repository settings
    repo_root: Path = field(default_factory=lambda: Path.cwd())

    # File patterns
    image_extensions: Set[str] = field(default_factory=lambda: {
        '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.bmp', '.ico', '.tiff'
    })
    markdown_extensions: Set[str] = field(default_factory=lambda: {'.md', '.markdown'})

    # Attachment extensions (PDFs, docs, etc. managed like images)
    attachment_extensions: Set[str] = field(default_factory=lambda: {
        '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
        '.zip', '.tar', '.gz', '.rar',
        '.mp3', '.mp4', '.avi', '.mov',
        '.txt', '.csv', '.json', '.xml'
    })

    # Ignore patterns (gitignore-style)
    ignore_patterns: List[str] = field(default_factory=lambda: [
        '.git/**',
        '.gitignore',
        '.obsidian/**',
        '.claude/**',
        '.vscode/**',
        '__pycache__/**',
        '*.pyc',
        '.DS_Store',
        'orphans/**',
        'node_modules/**',
        '.venv/**',
        'venv/**',
        'build/**',
        'dist/**',
    ])

    # External image download settings
    auto_download_external_images: bool = True
    download_timeout: int = 30  # seconds
    max_download_size: int = 10 * 1024 * 1024  # 10MB
    blocked_domains: List[str] = field(default_factory=list)
    allowed_domains: Optional[List[str]] = None

    def __post_init__(self):
        # Ensure all extension sets are lowercase
        self.image_extensions = {e.lower() for e in self.image_extensions}
        self.markdown_extensions = {e.lower() for e in self.markdown_extensions}
        self.attachment_extensions = {e.lower() for e in self.attachment_extensions}

    def is_image(self, path: Path) -> bool:
        """Check if a path is an image file based on extension."""
        return path.suffix.lower() in self.image_extensions

    def is_attachment(self, path: Path) -> bool:
        """Check if a path is an attachment file based on extension."""
        return path.suffix.lower() in self.attachment_extensions

    def is_managed_file(self, path: Path) -> bool:
        """Check if a path is a managed file (image or attachment)."""
        return self.is_image(path) or self.is_attachment(path)

    def is_markdown(self, path: Path) -> bool:
        """Check if a path is a markdown file based on extension."""
        return path.suffix.lower() in self.markdown_extensions

    def get_all_asset_extensions(self) -> Set[str]:
        """Get all asset extensions (images + attachments)."""
        return self.image_extensions | self.attachment_extensions


def get_config() -> Config:
    """Get global configuration instance."""
    return Config()
