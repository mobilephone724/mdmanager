"""Background daemon for mdmanager."""

import os
import sys
import signal
import atexit
import time
from pathlib import Path
from typing import Optional
from datetime import datetime
import threading

from .database import Database
from .watcher import FileWatcher, DebouncedEvent
from .analyzer import Analyzer, DetectedChange
from .actions import ActionEngine
from .config import Config


class Daemon:
    """Background daemon that watches and heals markdown documents."""

    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config()
        self.db = Database(self.config)
        self.watcher = FileWatcher(self.config)
        self.analyzer = Analyzer(self.db, self.config)
        self.actions = ActionEngine(self.db, self.config)

        self.running = False
        self._stop_event = threading.Event()
        self._last_full_scan = 0

    def start(self) -> bool:
        """Start the daemon."""
        # Check if already running
        if self._is_running():
            print("Daemon is already running")
            return False

        # Write PID file
        self._write_pid()

        # Setup signal handlers
        signal.signal(signal.SIGTERM, self._signal_handler)
        signal.signal(signal.SIGINT, self._signal_handler)

        # Register cleanup
        atexit.register(self._cleanup)

        self.running = True
        self.db.log_event('daemon_started', {'pid': os.getpid()})

        # Start the file watcher
        self.watcher.start(self._on_file_event)

        print(f"Daemon started (PID: {os.getpid()})")
        print(f"Watching: {self.config.repo_root}")

        # Main loop
        try:
            while self.running and not self._stop_event.is_set():
                # Periodic full scan
                now = time.time()
                if now - self._last_full_scan > self.config.full_scan_interval:
                    self._full_scan()
                    self._last_full_scan = now

                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

        return True

    def stop(self) -> None:
        """Stop the daemon."""
        if not self.running:
            return

        self.running = False
        self._stop_event.set()

        # Stop the watcher
        self.watcher.stop()

        self.db.log_event('daemon_stopped', {'pid': os.getpid()})
        print("Daemon stopped")

        self._cleanup()

    def _on_file_event(self, event: DebouncedEvent) -> None:
        """Handle a file system event."""
        # Determine change type
        change_type = event.event_type

        # Analyze the change
        changes = self.analyzer.analyze_file_change(event.src_path, change_type)

        for change in changes:
            if change.action_required:
                result = self.actions.execute(change)
                if result.changes_made:
                    self.db.log_event('action_executed', {
                        'change_type': change.change_type.value,
                        'source': str(change.source_path),
                        'message': result.message
                    })

    def _full_scan(self) -> None:
        """Perform a full repository scan."""
        self.db.log_event('full_scan_started')

        # Find all issues
        issues = self.analyzer.scan_for_issues()

        for issue in issues:
            if issue.action_required:
                result = self.actions.execute(issue)
                if result.changes_made:
                    self.db.log_event('issue_resolved', {
                        'change_type': issue.change_type.value,
                        'source': str(issue.source_path),
                        'message': result.message
                    })

        self.db.log_event('full_scan_completed', {
            'issues_found': len(issues)
        })

    def _is_running(self) -> bool:
        """Check if daemon is already running."""
        if not self.config.pid_path.exists():
            return False

        try:
            with open(self.config.pid_path, 'r') as f:
                pid = int(f.read().strip())

            # Check if process exists
            os.kill(pid, 0)
            return True
        except (ValueError, OSError, ProcessLookupError):
            # Stale PID file
            self.config.pid_path.unlink(missing_ok=True)
            return False

    def _write_pid(self) -> None:
        """Write PID file."""
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        with open(self.config.pid_path, 'w') as f:
            f.write(str(os.getpid()))

    def _cleanup(self) -> None:
        """Cleanup on exit."""
        if self.config.pid_path.exists():
            try:
                with open(self.config.pid_path, 'r') as f:
                    pid = int(f.read().strip())
                if pid == os.getpid():
                    self.config.pid_path.unlink(missing_ok=True)
            except (ValueError, OSError):
                pass

    def _signal_handler(self, signum, frame) -> None:
        """Handle signals."""
        self.stop()
        sys.exit(0)


def start_daemon(config: Optional[Config] = None) -> bool:
    """Start the daemon in the background."""
    config = config or Config()

    # Fork to background (Unix-like systems)
    if hasattr(os, 'fork'):
        pid = os.fork()
        if pid > 0:
            # Parent process
            print(f"Daemon started in background (PID: {pid})")
            return True

        # Child process
        os.setsid()
        # Second fork to prevent reacquiring terminal
        pid = os.fork()
        if pid > 0:
            os._exit(0)

        # Redirect standard file descriptors
        sys.stdout.flush()
        sys.stderr.flush()

        with open('/dev/null', 'r') as f:
            os.dup2(f.fileno(), sys.stdin.fileno())
        with open('/dev/null', 'a+') as f:
            os.dup2(f.fileno(), sys.stdout.fileno())
            os.dup2(f.fileno(), sys.stderr.fileno())

    # Start the daemon
    daemon = Daemon(config)
    return daemon.start()


def stop_daemon(config: Optional[Config] = None) -> bool:
    """Stop the running daemon."""
    config = config or Config()

    if not config.pid_path.exists():
        print("Daemon is not running")
        return False

    try:
        with open(config.pid_path, 'r') as f:
            pid = int(f.read().strip())

        os.kill(pid, signal.SIGTERM)
        print(f"Daemon stopped (PID: {pid})")
        return True
    except (ValueError, ProcessLookupError):
        print("Daemon is not running (stale PID file)")
        config.pid_path.unlink(missing_ok=True)
        return False
    except PermissionError:
        print("Permission denied to stop daemon")
        return False


def daemon_status(config: Optional[Config] = None) -> dict:
    """Get daemon status."""
    config = config or Config()

    status = {
        'running': False,
        'pid': None,
        'uptime': None
    }

    if config.pid_path.exists():
        try:
            with open(config.pid_path, 'r') as f:
                pid = int(f.read().strip())

            os.kill(pid, 0)
            status['running'] = True
            status['pid'] = pid

            # Try to get uptime from database
            db = Database(config)
            events = db.get_recent_events(1, 'daemon_started')
            if events:
                started = events[0]['timestamp']
                status['uptime'] = int(time.time()) - started
        except (ValueError, OSError, ProcessLookupError):
            pass

    return status
