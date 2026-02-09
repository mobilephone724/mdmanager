"""File system watcher for monitoring markdown and asset changes."""

import time
from pathlib import Path
from typing import Callable, Optional, Set, Dict, List
from dataclasses import dataclass, field
from datetime import datetime
from queue import Queue, Empty
from threading import Thread, Lock
import fnmatch

from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler, FileSystemEvent

from .config import Config


@dataclass
class DebouncedEvent:
    """A file system event with debouncing information."""
    event_type: str  # 'created', 'modified', 'deleted', 'moved'
    src_path: Path
    dest_path: Optional[Path] = None
    timestamp: float = field(default_factory=time.time)
    count: int = 1


class EventDebouncer:
    """Debounces file system events to avoid rapid-fire processing."""

    def __init__(self, debounce_ms: int = 500):
        self.debounce_ms = debounce_ms / 1000.0  # Convert to seconds
        self.pending: Dict[Path, DebouncedEvent] = {}
        self.lock = Lock()

    def add_event(self, event_type: str, src_path: Path, dest_path: Optional[Path] = None) -> None:
        """Add an event to the debouncer."""
        with self.lock:
            key = src_path

            if key in self.pending:
                # Update existing event
                existing = self.pending[key]
                existing.event_type = event_type
                existing.dest_path = dest_path
                existing.timestamp = time.time()
                existing.count += 1
            else:
                # New event
                self.pending[key] = DebouncedEvent(
                    event_type=event_type,
                    src_path=src_path,
                    dest_path=dest_path
                )

    def get_ready_events(self) -> List[DebouncedEvent]:
        """Get events that have settled (no changes for debounce period)."""
        ready = []
        now = time.time()

        with self.lock:
            for key, event in list(self.pending.items()):
                if now - event.timestamp >= self.debounce_ms:
                    ready.append(event)
                    del self.pending[key]

        return ready


class MarkdownEventHandler(FileSystemEventHandler):
    """Handles file system events for markdown documents and assets."""

    def __init__(self, debouncer: EventDebouncer, config: Optional[Config] = None):
        self.debouncer = debouncer
        self.config = config or Config()

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._should_watch(event.src_path):
            self.debouncer.add_event('created', Path(event.src_path))

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._should_watch(event.src_path):
            self.debouncer.add_event('modified', Path(event.src_path))

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._should_watch(event.src_path):
            self.debouncer.add_event('deleted', Path(event.src_path))

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._should_watch(event.src_path):
            self.debouncer.add_event('moved', Path(event.src_path), Path(event.dest_path))

    def _should_watch(self, path: str) -> bool:
        """Check if a path should be watched based on ignore patterns."""
        path_obj = Path(path)
        try:
            rel_path = path_obj.relative_to(self.config.repo_root)
        except ValueError:
            return False

        rel_path_str = str(rel_path)

        for pattern in self.config.ignore_patterns:
            if fnmatch.fnmatch(rel_path_str, pattern):
                return False
            # Handle ** patterns
            if '**' in pattern:
                parts = pattern.split('/**')
                if rel_path_str.startswith(parts[0]):
                    remainder = rel_path_str[len(parts[0]):].lstrip('/')
                    if fnmatch.fnmatch(remainder, parts[1].lstrip('/')):
                        return False

        # Check extensions using config methods
        if self.config.is_managed_file(path_obj):
            return True
        if self.config.is_markdown(path_obj):
            return True

        return False


class FileWatcher:
    """Watches file system for changes to markdown documents and assets."""

    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config()
        self.debouncer = EventDebouncer(500)  # 500ms debounce
        self.event_handler = MarkdownEventHandler(self.debouncer, self.config)
        self.observer: Optional[Observer] = None
        self.running = False
        self._callback: Optional[Callable[[DebouncedEvent], None]] = None
        self._processing_thread: Optional[Thread] = None

    def start(self, callback: Callable[[DebouncedEvent], None]) -> None:
        """Start watching for file changes."""
        if self.running:
            return

        self._callback = callback
        self.running = True

        # Start the observer
        self.observer = Observer()
        self.observer.schedule(
            self.event_handler,
            str(self.config.repo_root),
            recursive=True
        )
        self.observer.start()

        # Start the processing thread
        self._processing_thread = Thread(target=self._process_events)
        self._processing_thread.daemon = True
        self._processing_thread.start()

    def stop(self) -> None:
        """Stop watching for file changes."""
        self.running = False

        if self._processing_thread:
            self._processing_thread.join(timeout=2.0)

        if self.observer:
            self.observer.stop()
            self.observer.join()
            self.observer = None

    def _process_events(self) -> None:
        """Process debounced events."""
        while self.running:
            events = self.debouncer.get_ready_events()

            for event in events:
                if self._callback:
                    try:
                        self._callback(event)
                    except Exception as e:
                        print(f"Error processing event {event}: {e}")

            time.sleep(0.1)  # Small sleep to avoid busy-waiting

    def flush(self) -> List[DebouncedEvent]:
        """Force flush all pending events."""
        # Wait for debounce period
        time.sleep(0.6)
        return self.debouncer.get_ready_events()
