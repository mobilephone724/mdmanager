#!/usr/bin/env python3
"""Debug script to check orphan detection."""

import sys
from pathlib import Path

# Add the mdmanager package to path
sys.path.insert(0, '/Users/yby/code/mdmanager')

from mdmanager.document import DocumentStore
from mdmanager.healer import Healer
from mdmanager.config import Config

# Change to test directory
test_dir = Path('/Users/yby/code/mdmanager/test_attachments')
if not test_dir.exists():
    print(f"Test directory not found: {test_dir}")
    print("Creating test files...")
    test_dir.mkdir(parents=True, exist_ok=True)
    (test_dir / 'notes' / 'assets').mkdir(parents=True, exist_ok=True)
    (test_dir / 'shared' / 'assets').mkdir(parents=True, exist_ok=True)

    # Create test files
    (test_dir / 'notes' / 'readme.md').write_text('''# My Notes

Here is a diagram:
![diagram](./assets/diagram.png)

And a shared PDF document:
[Shared Doc](../shared/assets/report.pdf)

And a shared image:
![shared](../shared/assets/shared.png)
''')

    (test_dir / 'shared' / 'resources.md').write_text('''# Shared Resources

This is the report PDF.
[Report](./assets/report.pdf)
''')

    (test_dir / 'notes' / 'assets' / 'diagram.png').write_text('PNG')
    (test_dir / 'notes' / 'assets' / 'orphan.png').write_text('PNG - orphan')
    (test_dir / 'shared' / 'assets' / 'report.pdf').write_text('PDF content')
    (test_dir / 'shared' / 'assets' / 'shared.png').write_text('PNG')
    (test_dir / 'shared' / 'assets' / 'old_report.pdf').write_text('PDF - orphan')

    print("Test files created.")

# Initialize
config = Config(repo_root=test_dir)
store = DocumentStore(test_dir)

print("=" * 60)
print("STEP 1: Scanning repository...")
print("=" * 60)
docs, assets = store.scan()

print(f"\nFound {len(docs)} documents:")
for doc in docs:
    print(f"  - {doc.path.relative_to(test_dir)}")
    print(f"    References ({len(doc.image_refs)}):")
    for ref in doc.image_refs:
        print(f"      - '{ref.filename}' (from '{ref.ref_path}')")

print(f"\nFound {len(assets)} assets:")
for asset in assets:
    print(f"  - {asset.filename} at {asset.path.relative_to(test_dir)}")

print("\n" + "=" * 60)
print("STEP 2: Checking for orphans...")
print("=" * 60)

# Build set of referenced filenames
referenced_filenames = set()
for doc in store.documents.values():
    for ref in doc.image_refs:
        if not ref.is_external:
            referenced_filenames.add(ref.filename)

print(f"\nReferenced filenames: {referenced_filenames}")

# Check each asset
orphans = []
for asset_path, asset in store.assets.items():
    is_ref = asset.filename in referenced_filenames
    print(f"\nAsset: {asset.filename}")
    print(f"  Path: {asset_path}")
    print(f"  Referenced: {is_ref}")
    if not is_ref:
        orphans.append(asset)

print("\n" + "=" * 60)
print(f"STEP 3: Results - {len(orphans)} orphans found")
print("=" * 60)
for orphan in orphans:
    print(f"  - {orphan.filename} at {orphan.path}")

print("\n" + "=" * 60)
print("STEP 4: Running store.scan_for_orphan_assets()...")
print("=" * 60)
orphans2 = store.scan_for_orphan_assets()
print(f"Found {len(orphans2)} orphans via scan_for_orphan_assets():")
for orphan in orphans2:
    print(f"  - {orphan.filename}")

print("\n" + "=" * 60)
print("EXPECTED:")
print("  Referenced: diagram.png, report.pdf, shared.png")
print("  Orphans: orphan.png, old_report.pdf")
print("=" * 60)
