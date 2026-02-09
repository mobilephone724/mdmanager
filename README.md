# mdmanager - Markdown Document Management System

[![Python Version](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

A lightweight tool for managing markdown documents and their image assets, ensuring all images are stored locally and referenced correctly.

## Features

- **Works with Any Markdown Files** - No naming conventions required, works with any `.md` files
- **Cross-Reference Repair** - Detects images referenced from other directories and copies them locally
- **External Image Download** - Automatically downloads online images to local storage
- **In-Memory Operation** - No database files, everything stays in memory for fast startup/shutdown
- **File Watching** - Monitor file changes in real-time and auto-repair issues
- **Orphan Detection** - Identify and clean up unused assets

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

# Initialize mdmanager (scans all markdown files)
mdmanager init

# Check repository integrity
mdmanager check

# Repair any issues (downloads external images, fixes cross-references)
mdmanager repair

# Watch for file changes and auto-repair
mdmanager watch
```

## How It Works

### Directory Structure

Each markdown file should have its own `assets/` subdirectory for images:

```
notes/
├── readme.md
├── assets/
│   └── diagram.png
topics/
├── python.md
└── assets/
    └── logo.png
```

### Cross-Reference Repair

When a markdown file references an image from another directory:

```markdown
<!-- Before: Image in parent directory -->
![shared](../other/assets/shared.png)
```

Running `mdmanager repair` will:
1. Copy `shared.png` to the document's local `assets/` folder
2. Update the markdown reference:

```markdown
<!-- After: Image copied locally -->
![shared](./assets/shared.png)
```

### External Image Download

When a markdown references an external URL:

```markdown
<!-- Before: External image -->
![logo](https://example.com/logo.png)
```

Running `mdmanager repair` will:
1. Download the image to the document's `assets/` folder
2. Update the markdown reference:

```markdown
<!-- After: Local image -->
![logo](./assets/logo.20240209_143022.png)
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `mdmanager init` | Scan repository and initialize |
| `mdmanager check` | Run integrity check |
| `mdmanager repair` | Repair all issues (cross-refs, external images) |
| `mdmanager stats` | Show repository statistics |
| `mdmanager cleanup-orphans` | Move orphan assets to orphans/ directory |
| `mdmanager scan` | Force full repository scan |
| `mdmanager download-external` | Download all external images |
| `mdmanager watch` | Watch for file changes and auto-repair |

## Example Session

```bash
# Create a demo repository
mkdir -p notes/assets shared/assets
echo '# My Notes

![local](./assets/local.png)
![shared](../shared/assets/shared.png)
![python](https://www.python.org/static/community_logos/python-logo.png)
' > notes/readme.md

# Initialize
cd notes/..
mdmanager init
# Found 1 documents and 2 assets

# Check for issues
mdmanager check
# Found 1 issues:
# Cross Reference (1):
#   - notes/readme.md: shared.png

# Repair issues
mdmanager repair
# Documents processed: 1
# Cross-references fixed: 1
# External images downloaded: 1

# Verify
mdmanager check
# No issues found. Repository is healthy!

# Watch for changes
mdmanager watch
# Watching: /path/to/notes
# Press Ctrl+C to stop
```

## Configuration

Configuration is optional. Default settings work for most cases.

Create `~/.config/mdmanager/config.yaml` to customize:

```yaml
# Supported image extensions
image_extensions:
  - .png
  - .jpg
  - .jpeg
  - .gif
  - .svg
  - .webp
  - .bmp
  - .ico
  - .tiff

# Supported markdown extensions
markdown_extensions:
  - .md
  - .markdown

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
  - node_modules/**

# External image download settings
auto_download_external_images: true
download_timeout: 30
max_download_size: 10485760  # 10MB
blocked_domains: []          # Domains to skip
allowed_domains: []          # If set, only download from these
```

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    mdmanager                            │
├─────────────────────────────────────────────────────────┤
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │ File Watcher │  │   Analyzer   │  │    Healer    │  │
│  │   (watchdog) │→ │    Engine    │→ │   (Repair)   │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  │
│         ↓                 ↓                    ↓        │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │ In-Memory    │  │ Cross-Ref    │  │   Downloader │  │
│  │ DocumentStore│  │ Detection    │  │   (HTTP)     │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  │
└─────────────────────────────────────────────────────────┘
```

### Design Principles

1. **No Database** - Everything stored in memory, no SQLite files to manage
2. **Fast Startup** - Scan on demand, no persistent state to load
3. **Simple Operation** - One-shot commands, no background daemon management
4. **Universal Compatibility** - Works with any markdown files, no naming conventions

## Requirements

- Python 3.9 or higher
- watchdog >= 3.0.0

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

## License

MIT License - see [LICENSE](LICENSE) file for details.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request
