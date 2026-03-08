"""Command-line interface for mdmanager."""

import sys
import argparse
from pathlib import Path
from typing import Optional

from .document import DocumentStore
from .asset import Asset
from .config import Config, get_config
from .daemon import Daemon
from .healer import Healer
from .analyzer import Analyzer


def cmd_init(args) -> int:
    """Initialize mdmanager for the current directory."""
    config = Config()
    store = DocumentStore(config.repo_root)

    print(f"Initializing mdmanager in: {config.repo_root}")

    # Initial scan
    print("Performing initial repository scan...")
    docs, assets = store.scan()
    print(f"Found {len(docs)} documents and {len(assets)} assets")

    print("Initialization complete!")
    return 0


def cmd_check(args) -> int:
    """Run one-time integrity check."""
    config = get_config()
    store = DocumentStore(config.repo_root)
    healer = Healer(store, config)

    print("Running integrity check...")
    issues = healer.check_integrity()

    if not issues:
        print("No issues found. Repository is healthy!")
        return 0

    print(f"\nFound {len(issues)} issues:")

    # Group issues by type
    by_type = {}
    for issue in issues:
        issue_type = issue['type']
        if issue_type not in by_type:
            by_type[issue_type] = []
        by_type[issue_type].append(issue)

    for issue_type, items in by_type.items():
        print(f"\n{issue_type.replace('_', ' ').title()} ({len(items)}):")
        for item in items:
            if 'document' in item:
                print(f"  - {item['document']}: {item.get('asset', item.get('message', ''))}")
            else:
                print(f"  - {item.get('path', '')}: {item.get('message', '')}")

    return 1 if issues else 0


def cmd_repair(args) -> int:
    """Force repair all issues."""
    config = get_config()
    store = DocumentStore(config.repo_root)
    healer = Healer(store, config)

    print("Running repair...")
    results = healer.heal_all()

    print(f"\nDocuments processed: {results['documents_processed']}")
    print(f"Assets copied: {results['assets_copied']}")
    print(f"Cross-references fixed: {results['cross_references_fixed']}")
    print(f"Doc links fixed: {results['doc_links_fixed']}")
    print(f"External images downloaded: {results['external_downloaded']}")

    if results['errors']:
        print(f"\nErrors ({len(results['errors'])}):")
        for error in results['errors']:
            print(f"  - {error['path']}: {error['error']}")

    return 0


def cmd_stats(args) -> int:
    """Show repository statistics."""
    config = get_config()
    store = DocumentStore(config.repo_root)

    # Scan to get current stats
    store.scan()

    # Count images vs attachments
    image_count = sum(1 for a in store.assets.values() if Asset.is_image(a.path))
    attachment_count = sum(1 for a in store.assets.values() if Asset.is_attachment(a.path))

    # Find orphan assets using the proper method
    orphans = store.scan_for_orphan_assets()
    orphan_count = len(orphans)

    # Count referenced assets (total - orphans)
    referenced_count = len(store.assets) - orphan_count

    print("Repository Statistics:")
    print(f"  Documents: {len(store.documents)}")
    print(f"  Total assets: {len(store.assets)}")
    print(f"    Images: {image_count}")
    print(f"    Attachments (PDFs, etc.): {attachment_count}")
    print(f"  Referenced assets: {referenced_count}")
    print(f"  Orphan assets: {orphan_count}")

    return 0


def cmd_cleanup(args) -> int:
    """Move orphan assets to orphans directory."""
    config = get_config()
    store = DocumentStore(config.repo_root)
    healer = Healer(store, config)

    # IMPORTANT: Must scan first to populate documents and assets!
    print("Scanning repository...")
    store.scan()

    # Debug: show what we found
    print(f"\nDocuments found: {len(store.documents)}")
    for doc_path, doc in store.documents.items():
        print(f"  - {doc_path}")
        for ref in doc.image_refs:
            print(f"      refs: {ref.filename}")

    print(f"\nAssets found: {len(store.assets)}")
    for asset_path, asset in store.assets.items():
        print(f"  - {asset.filename}")

    # Find and move orphans
    print("\nChecking for orphans...")
    orphans = store.scan_for_orphan_assets()

    print(f"\nFound {len(orphans)} orphan assets:")
    for orphan in orphans:
        print(f"  - {orphan.filename}")

    if orphans:
        print("\nMoving orphans to orphans/ directory...")
        # Don't call healer.cleanup_orphans() as it would scan again
        # Instead do the move directly
        import shutil
        move_to = config.repo_root / 'orphans'
        move_to.mkdir(parents=True, exist_ok=True)
        moved = []

        for asset in orphans:
            if asset.path.exists():
                target = move_to / asset.filename
                # Handle name collision
                counter = 1
                while target.exists():
                    stem = Path(asset.filename).stem
                    suffix = Path(asset.filename).suffix
                    target = move_to / f"{stem}_{counter}{suffix}"
                    counter += 1

                shutil.move(str(asset.path), str(target))
                moved.append(str(asset.path))
                print(f"  Moved: {asset.filename}")

        print(f"\nMoved {len(moved)} orphan assets to orphans/")
    else:
        print("\nNo orphan assets to move.")

    return 0


def cmd_scan(args) -> int:
    """Force a full repository scan."""
    config = get_config()
    store = DocumentStore(config.repo_root)
    analyzer = Analyzer(store, config)

    print("Running full repository scan...")
    issues = analyzer.scan_for_issues()

    print(f"\nFound {len(issues)} issues:")

    for issue in issues:
        print(f"  - {issue.change_type.value}: {issue.source_path}")
        if issue.details:
            print(f"    Details: {issue.details}")

    return 0


def cmd_download_external(args) -> int:
    """Download all external images in existing documents."""
    config = get_config()
    store = DocumentStore(config.repo_root)
    healer = Healer(store, config)

    # Find all documents with external references
    print("Scanning for external image references...")
    store.scan()

    external_refs = []
    for doc in store.documents.values():
        for ref in doc.image_refs:
            if ref.is_external:
                external_refs.append((doc, ref))

    if not external_refs:
        print("No external image references found.")
        return 0

    print(f"\nFound {len(external_refs)} external image references:")

    # Download each external image
    downloaded = 0
    failed = 0
    skipped = 0

    for doc, ref in external_refs:
        result = healer._heal_external_reference(doc, ref)

        if result.action_taken == 'downloaded':
            print(f"  ✓ {ref.ref_path[:60]}... -> {result.message}")
            downloaded += 1
        elif result.action_taken == 'skipped':
            print(f"  ○ {ref.ref_path[:60]}... (skipped)")
            skipped += 1
        else:
            print(f"  ✗ {ref.ref_path[:60]}... -> {result.message}")
            failed += 1

    print(f"\nResults:")
    print(f"  Downloaded: {downloaded}")
    print(f"  Skipped: {skipped}")
    print(f"  Failed: {failed}")

    return 0


def cmd_watch(args) -> int:
    """Run the file watcher in foreground mode."""
    config = get_config()
    store = DocumentStore(config.repo_root)
    daemon = Daemon(config, store)

    print(f"Starting file watcher (foreground mode)...")
    print(f"Watching: {config.repo_root}")
    print("Press Ctrl+C to stop")

    return 0 if daemon.start() else 1


def main(argv: Optional[list] = None) -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        prog='mdmanager',
        description='Markdown Document Management System'
    )

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # init
    subparsers.add_parser('init', help='Initialize mdmanager')

    # check
    subparsers.add_parser('check', help='Run integrity check')

    # repair
    subparsers.add_parser('repair', help='Repair all issues')

    # stats
    subparsers.add_parser('stats', help='Show repository statistics')

    # cleanup-orphans
    subparsers.add_parser(
        'cleanup-orphans',
        help='Move orphan assets to orphans directory'
    )

    # scan
    subparsers.add_parser('scan', help='Force full repository scan')

    # download-external
    subparsers.add_parser(
        'download-external',
        help='Download all external images to local storage'
    )

    # watch
    subparsers.add_parser(
        'watch',
        help='Run file watcher in foreground mode'
    )

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 1

    commands = {
        'init': cmd_init,
        'check': cmd_check,
        'repair': cmd_repair,
        'stats': cmd_stats,
        'cleanup-orphans': cmd_cleanup,
        'scan': cmd_scan,
        'download-external': cmd_download_external,
        'watch': cmd_watch,
    }

    return commands[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
