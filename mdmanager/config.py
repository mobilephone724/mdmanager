"""Configuration management for mdmanager."""

import os
import yaml
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import List, Optional


@dataclass
class Config:
    """Configuration for mdmanager."""

    # Repository settings
    repo_root: Path = field(default_factory=lambda: Path.cwd())

    # File patterns
    image_extensions: List[str] = field(default_factory=lambda: [
        '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp'
    ])
    markdown_extensions: List[str] = field(default_factory=lambda: ['.md'])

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
    ])

    # Daemon settings
    debounce_ms: int = 500
    full_scan_interval: int = 300  # seconds

    # Database settings
    data_dir: Path = field(default_factory=lambda: Path.home() / '.local' / 'share' / 'mdmanager')
    db_name: str = 'state.db'
    log_name: str = 'mdmanager.log'
    pid_name: str = 'mdmanager.pid'

    # Conflict resolution
    conflict_strategy: str = 'timestamp'  # 'timestamp', 'suffix', 'keep_both'

    # External image download settings
    auto_download_external_images: bool = True
    download_timeout: int = 30  # seconds
    max_download_size: int = 10 * 1024 * 1024  # 10MB
    blocked_domains: list = None  # Domains to skip downloading from
    allowed_domains: list = None  # If set, only download from these domains

    def __post_init__(self):
        # Initialize mutable defaults
        if self.blocked_domains is None:
            self.blocked_domains = []
        if self.allowed_domains is None:
            self.allowed_domains = []

    @property
    def db_path(self) -> Path:
        return self.data_dir / self.db_name

    @property
    def log_path(self) -> Path:
        return self.data_dir / self.log_name

    @property
    def pid_path(self) -> Path:
        return self.data_dir / self.pid_name

    @classmethod
    def load(cls, path: Optional[Path] = None) -> 'Config':
        """Load configuration from file."""
        if path is None:
            path = cls._default_config_path()

        if path.exists():
            with open(path, 'r') as f:
                data = yaml.safe_load(f)
            # Convert path strings to Path objects
            if 'repo_root' in data:
                data['repo_root'] = Path(data['repo_root']).expanduser().resolve()
            if 'data_dir' in data:
                data['data_dir'] = Path(data['data_dir']).expanduser()
            return cls(**data)

        return cls()

    def save(self, path: Optional[Path] = None) -> None:
        """Save configuration to file."""
        if path is None:
            path = self._default_config_path()

        path.parent.mkdir(parents=True, exist_ok=True)

        data = asdict(self)
        # Convert Path objects to strings
        data['repo_root'] = str(data['repo_root'])
        data['data_dir'] = str(data['data_dir'])

        with open(path, 'w') as f:
            yaml.dump(data, f, default_flow_style=False)

    @staticmethod
    def _default_config_path() -> Path:
        """Get default configuration file path."""
        config_dir = Path.home() / '.config' / 'mdmanager'
        config_dir.mkdir(parents=True, exist_ok=True)
        return config_dir / 'config.yaml'


def get_config() -> Config:
    """Get global configuration instance."""
    return Config.load()
