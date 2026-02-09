"""Background daemon for mdmanager - simplified for in-memory mode."""

import signal
import sys
import time
from pathlib import Path
from typing import Optional

from .document import DocumentStore
from .watcher import FileWatcher, DebouncedEvent
from .analyzer import Analyzer
from .actions import ActionEngine
from .config import Config


class Daemon:
    """Foreground daemon that watches and heals markdown documents."""

    def __init__(self, config: Optional[Config] = None, store: Optional[DocumentStore] = None):
        self.config = config or Config()
        self.store = store or DocumentStore(self.config.repo_root)
        self.watcher = FileWatcher(self.config)
        self.analyzer = Analyzer(self.store, self.config)
        self.actions = ActionEngine(self.store, self.config)

        self.running = False

    def start(self) -> bool:
        """Start the daemon."""
        # Setup signal handlers
        signal.signal(signal.SIGTERM, self._signal_handler)
        signal.signal(signal.SIGINT, self._signal_handler)

        self.running = True

        # Start the file watcher
        self.watcher.start(self._on_file_event)

        print(f"Daemon started")
        print(f"Watching: {self.config.repo_root}")

        # Main loop
        try:
            while self.running:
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

        # Stop the watcher
        self.watcher.stop()

        print("Daemon stopped")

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
                    print(f"  {result.message}")

    def _signal_handler(self, signum, frame) -> None:
        """Handle signals."""
        self.stop()
        sys.exit(0)
