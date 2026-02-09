"""Command-line interface for mdmanager."""

import sys
import argparse
from pathlib import Path
from typing import Optional

from .database import Database
from .config import Config, get_config
from .daemon import start_daemon, stop_daemon, daemon_status, Daemon
from .healer import Healer
from .analyzer import Analyzer
from .document import scan_repository, Document


def cmd_init(args) -> int:
    """Initialize mdmanager configuration and database."""
    config = Config()

    # Save default configuration
    config.save()
    print(f"Configuration created at: {config._default_config_path()}")

    # Initialize database
    db = Database(config)
    print(f"Database initialized at: {config.db_path}")

    # Initial scan
    print("Performing initial repository scan...")
    docs, assets = scan_repository(config.repo_root)
    print(f"Found {len(docs)} documents and {len(assets)} assets")

    for doc in docs:
        db.upsert_document(
            path=doc.path,
            doc_id=doc.doc_id,
            content_hash=doc.content_hash
        )

    for asset in assets:
        db.upsert_asset(
            filename=asset.filename,
            path=asset.path,
            content_hash=asset.content_hash,
            size=asset.size
        )

    print("Initialization complete!")
    return 0


def cmd_start(args) -> int:
    """Start the background daemon."""
    config = get_config()

    if args.foreground:
        # Run in foreground
        daemon = Daemon(config)
        return 0 if daemon.start() else 1
    else:
        # Run in background
        return 0 if start_daemon(config) else 1


def cmd_stop(args) -> int:
    """Stop the background daemon."""
    return 0 if stop_daemon() else 1


def cmd_status(args) -> int:
    """Show daemon status."""
    status = daemon_status()

    if status['running']:
        print(f"Daemon is running (PID: {status['pid']})")
        if status['uptime']:
            hours = status['uptime'] // 3600
            minutes = (status['uptime'] % 3600) // 60
            print(f"Uptime: {hours}h {minutes}m")
    else:
        print("Daemon is not running")

    return 0


def cmd_check(args) -> int:
    """Run one-time integrity check."""
    config = get_config()
    db = Database(config)
    healer = Healer(db, config)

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
    db = Database(config)
    healer = Healer(db, config)

    print("Running repair...")
    results = healer.repair_all()

    print(f"\nDocuments processed: {results['documents_processed']}")
    print(f"Assets copied: {results['assets_copied']}")

    if results['errors']:
        print(f"\nErrors ({len(results['errors'])}):")
        for error in results['errors']:
            print(f"  - {error['path']}: {error['error']}")

    return 0


def cmd_stats(args) -> int:
    """Show repository statistics."""
    config = get_config()
    db = Database(config)

    stats = db.get_stats()

    print("Repository Statistics:")
    print(f"  Active documents: {stats['active_documents']}")
    print(f"  Deleted documents: {stats['deleted_documents']}")
    print(f"  Active assets: {stats['active_assets']}")
    print(f"  Orphan assets: {stats['orphan_assets']}")
    print(f"  Total references: {stats['total_references']}")
    print(f"  Shared assets (cross-references): {stats['shared_assets']}")

    return 0


def cmd_cleanup(args) -> int:
    """Move orphan assets to orphans directory."""
    config = get_config()
    db = Database(config)
    healer = Healer(db, config)

    print("Cleaning up orphan assets...")
    moved = healer.cleanup_orphans()

    if moved:
        print(f"Moved {len(moved)} orphan assets to orphans/")
        for path in moved:
            print(f"  - {path}")
    else:
        print("No orphan assets found")

    return 0


def cmd_scan(args) -> int:
    """Force a full repository scan."""
    config = get_config()
    db = Database(config)
    analyzer = Analyzer(db, config)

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
    db = Database(config)
    healer = Healer(db, config)

    # Find all documents with external references
    print("Scanning for external image references...")
    external_refs = []

    for doc_path in config.repo_root.rglob('*.md'):
        try:
            doc = Document.from_file(doc_path)
            for ref in doc.image_refs:
                if ref.is_external:
                    external_refs.append((doc, ref))
        except Exception as e:
            print(f"Warning: Failed to parse {doc_path}: {e}")

    if not external_refs:
        print("No external image references found.")
        return 0

    print(f"\nFound {len(external_refs)} external image references:")

    # Get or create document records
    doc_records = {}
    for doc, ref in external_refs:
        if doc.path not in doc_records:
            doc_record = db.get_document_by_path(doc.path)
            if doc_record:
                doc_id = doc_record['id']
            else:
                doc_id = db.upsert_document(
                    path=doc.path,
                    doc_id=doc.doc_id,
                    content_hash=doc.content_hash
                )
            doc_records[doc.path] = doc_id

    # Download each external image
    downloaded = 0
    failed = 0
    skipped = 0

    for doc, ref in external_refs:
        doc_id = doc_records[doc.path]
        result = healer._heal_external_reference(doc, doc_id, ref)

        if result.action_taken == 'downloaded':
            print(f"  ✓ {ref.ref_path[:60]}... -> {result.message}")
            downloaded += 1
        elif result.action_taken == 'existing':
            print(f"  • {ref.ref_path[:60]}... (already exists)")
            skipped += 1
        elif result.action_taken == 'skipped':
            print(f"  ○ {ref.ref_path[:60]}... (skipped)")
            skipped += 1
        else:
            print(f"  ✗ {ref.ref_path[:60]}... -> {result.message}")
            failed += 1

    print(f"\nResults:")
    print(f"  Downloaded: {downloaded}")
    print(f"  Already exists: {skipped}")
    print(f"  Failed: {failed}")

    return 0


def main(argv: Optional[list] = None) -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        prog='mdmanager',
        description='Markdown Document Management System'
    )

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # init
    init_parser = subparsers.add_parser('init', help='Initialize mdmanager')

    # start
    start_parser = subparsers.add_parser('start', help='Start background daemon')
    start_parser.add_argument(
        '-f', '--foreground',
        action='store_true',
        help='Run in foreground (don\'t daemonize)'
    )

    # stop
    stop_parser = subparsers.add_parser('stop', help='Stop background daemon')

    # status
    status_parser = subparsers.add_parser('status', help='Show daemon status')

    # check
    check_parser = subparsers.add_parser('check', help='Run integrity check')

    # repair
    repair_parser = subparsers.add_parser('repair', help='Force repair all issues')

    # stats
    stats_parser = subparsers.add_parser('stats', help='Show repository statistics')

    # cleanup-orphans
    cleanup_parser = subparsers.add_parser(
        'cleanup-orphans',
        help='Move orphan assets to orphans directory'
    )

    # scan
    scan_parser = subparsers.add_parser('scan', help='Force full repository scan')

    # download-external
    download_parser = subparsers.add_parser(
        'download-external',
        help='Download all external images to local storage'
    )

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 1

    commands = {
        'init': cmd_init,
        'start': cmd_start,
        'stop': cmd_stop,
        'status': cmd_status,
        'check': cmd_check,
        'repair': cmd_repair,
        'stats': cmd_stats,
        'cleanup-orphans': cmd_cleanup,
        'scan': cmd_scan,
        'download-external': cmd_download_external,
    }

    return commands[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
