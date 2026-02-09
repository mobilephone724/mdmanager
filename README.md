# mdmanager - Markdown Document Management System

[![Python Version](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

A background daemon for managing markdown documents and their assets, ensuring 1:1 document-asset relationships, automatic healing, and external image downloading.

## Features

- **1:1 Document-Asset Relationship** - Each image is referenced by only one markdown document
- **Per-Document Asset Directory** - Every markdown doc has its own `assets/` subdirectory
- **Auto Path Update on Split/Merge** - When documents are split or merged, images are automatically copied to appropriate asset directories
- **Auto-Download External Images** - Automatically download online images to local storage and update markdown references
- **Background Operation** - System runs continuously so any editor can be used
- **Global Unique Image Names** - All image names are unique across the entire repository
- **MD5 Content Verification** - Same name = same content verification
- **Auto Self-Check & Repair** - Detect and resolve image name conflicts automatically
- **Asset Garbage Collection** - Identify orphan assets that are no longer referenced

## Installation

```bash
pip install mdmanager
```

Or install from source:

```bash
git clone https://github.com/yourusername/mdmanager.git
cd mdmanager
pip install -e .
```

## Quick Start

```bash
# Navigate to your markdown repository
cd /path/to/your/notes

# Initialize mdmanager
mdmanager init

# Start the background daemon
mdmanager start

# Check repository integrity
mdmanager check

# Repair any issues
mdmanager repair
```

## Naming Conventions

mdmanager works with markdown documents that follow these naming conventions:

### Documents
Format: `${4-digit-id}-${title}.md`

Examples:
- `0016-hashjoin.md`
- `0023-database-indexing.md`
- `0100-project-ideas.md`

### Assets
Format: `${doc-id}-${seq-num}-${name}.${timestamp}.{ext}`

Examples:
- `0016-001-parallel_one-pass_hash_join.2024_02_12_1707674700.svg`
- `0023-001-btree-diagram.2024_02_12_1707700000.png`

### Asset References
In markdown, reference assets using relative paths:
- Same directory: `![](./assets/filename.png)`
- Parent directory: `![Alt](../assets/filename.png)`

## CLI Commands

| Command | Description |
|---------|-------------|
| `mdmanager init` | Initialize database and configuration |
| `mdmanager start` | Start background daemon |
| `mdmanager start --foreground` | Start in foreground (for debugging) |
| `mdmanager stop` | Stop background daemon |
| `mdmanager status` | Show daemon status |
| `mdmanager check` | Run one-time integrity check |
| `mdmanager repair` | Force repair all issues |
| `mdmanager stats` | Show repository statistics |
| `mdmanager cleanup-orphans` | Move orphan assets to orphans/ directory |
| `mdmanager scan` | Force full repository scan |
| `mdmanager download-external` | Download all external images to local storage |

## Configuration

Configuration is stored in `~/.config/mdmanager/config.yaml`:

```yaml
# Repository settings
repo_root: /path/to/your/notes

# File patterns
image_extensions:
  - .png
  - .jpg
  - .jpeg
  - .gif
  - .svg
  - .webp

# Ignore patterns (gitignore-style)
ignore_patterns:
  - .git/**
  - .gitignore
  - .obsidian/**
  - .vscode/**
  - __pycache__/**
  - '*.pyc'
  - .DS_Store
  - orphans/**

# Daemon settings
debounce_ms: 500
full_scan_interval: 300

# External image download settings
auto_download_external_images: true
download_timeout: 30
max_download_size: 10485760  # 10MB
blocked_domains: []
allowed_domains: []
```

## How It Works

### Document Split Detection

When you copy content from `doc_A.md` to new `doc_B.md`:

1. File watcher detects `doc_B.md` creation
2. Analyzer detects that `doc_B` references assets from `doc_A`
3. Action engine copies assets to `doc_B`'s `assets/` directory
4. Both documents now have independent copies

### Document Merge Detection

When you delete `doc_B.md` after merging into `doc_A.md`:

1. File watcher detects `doc_B.md` deletion
2. Analyzer checks if `doc_B`'s assets are still needed
3. Assets still referenced by `doc_A` are preserved
4. Unused assets are marked as orphans

### External Image Download

When a document references external images (http/https URLs):

1. System detects external URL in markdown
2. Downloads image to document's `assets/` directory
3. Updates markdown reference to point to local file
4. Stores URL mapping to avoid duplicate downloads

To download all external images in existing documents:

```bash
mdmanager download-external
```

### Conflict Resolution

If two documents have assets with the same name but different content:

1. System detects MD5 mismatch
2. Incoming file is renamed with timestamp suffix
3. References are updated automatically

## Database

SQLite database stored at `~/.local/share/mdmanager/state.db`:

- `documents` - All markdown documents with metadata
- `assets` - All image assets with content hashes
- `asset_references` - Many-to-many relationship table
- `url_mappings` - Maps external URLs to downloaded local assets
- `events` - Audit log of all actions

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    mdmanager                            │
├─────────────────────────────────────────────────────────┤
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │ File Watcher │  │   Analyzer   │  │   Healer     │  │
│  │   (watchdog) │→ │    Engine    │→ │   (Repair)   │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  │
│         ↓                 ↓                    ↓        │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │ Event Queue  │  │ State Index  │  │   Downloader │  │
│  │              │  │  (SQLite)    │  │   (HTTP)     │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  │
│                                                      │
│  ┌──────────────────────────────────────────────────┐ │
│  │              Background Daemon                    │ │
│  └──────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────┘
```

## Development

```bash
# Clone the repository
git clone https://github.com/yourusername/mdmanager.git
cd mdmanager

# Install in development mode
pip install -e ".[dev]"

# Run tests
pytest

# Run tests with coverage
pytest --cov=mdmanager

# Format code
black mdmanager tests

# Type checking
mypy mdmanager
```

## Requirements

- Python 3.9 or higher
- watchdog >= 3.0.0
- pyyaml >= 6.0

## License

MIT License - see [LICENSE](LICENSE) file for details.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## Acknowledgments

- Inspired by the need to manage large markdown-based knowledge bases
- Built for use with any markdown editor (Obsidian, VS Code, Vim, etc.)
