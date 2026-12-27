"""Process-wide cache for immutable reference resources: never patient, owner or session data.

A value is built once per (key, file state). The file state is the (name, mtime_ns, size) of the
files a resource is built from, so replacing a dataset, manifest or corpus file rebuilds it on the
next request without a restart, while an unchanged file is never re-read or re-hashed. Concurrent
first callers for one key wait for a single build. Build failures are cached for the same file
state, so a missing or mismatched file is not re-read on every request.
"""
from collections import OrderedDict
from copy import copy
import os
from pathlib import Path
import threading


def file_state(paths):
    """Cheap change detector: stat only (no hashing). Directories contribute their direct files."""
    state = []
    for raw in paths:
        path = Path(raw)
        try:
            if path.is_dir():
                with os.scandir(path) as entries:
                    for entry in entries:
                        if entry.is_file():
                            info = entry.stat()
                            state.append((entry.path, info.st_mtime_ns, info.st_size))
            else:
                info = path.stat()
                state.append((str(path), info.st_mtime_ns, info.st_size))
        except OSError:
            state.append((str(path), None, None))
    return tuple(sorted(state))


def _bare(error):
    """The same error without traceback, context or cause."""
    try:
        fresh = copy(error)
    except Exception:  # An exception class that cannot be copied.
        fresh = ValueError(str(error))
    fresh.__traceback__ = fresh.__context__ = fresh.__cause__ = None
    return fresh


class FileStateCache:
    """Small LRU of immutable values keyed by name; rebuilt only when their source files change."""

    def __init__(self, maxsize=4):
        self.maxsize = maxsize
        self._entries = OrderedDict()  # key -> (state, value, failed)
        self._lock = threading.Lock()
        self._building = {}  # key -> lock held while that key is built
        self.builds = 0

    def get(self, key, files, build, *, errors=(OSError, ValueError, KeyError)):
        state = file_state(files)
        hit = self._lookup(key, state)
        if hit is not None:
            return self._unwrap(hit)
        with self._lock:
            key_lock = self._building.setdefault(key, threading.Lock())
        with key_lock:  # Other keys are not serialized behind this build.
            hit = self._lookup(key, state)
            if hit is not None:
                return self._unwrap(hit)
            try:
                entry = (state, build(), False)
            except errors as error:
                entry = (state, _bare(error), True)  # No traceback: its frames hold the caller's request data.
            with self._lock:
                self.builds += 1
                self._entries[key] = entry
                self._entries.move_to_end(key)
                while len(self._entries) > self.maxsize:
                    self._entries.popitem(last=False)
        return self._unwrap(entry)

    def _lookup(self, key, state):
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry[0] != state:
                return None
            self._entries.move_to_end(key)
            return entry

    @staticmethod
    def _unwrap(entry):
        if entry[2]:
            raise _bare(entry[1])  # A new exception each time: raising the stored one would attach frames to it.
        return entry[1]

    def clear(self):
        with self._lock:
            self._entries.clear()
            self._building.clear()


class ImmutableCache:
    """Small LRU of immutable values whose key already identifies their content (for example a hash-named build).

    Same patient-free rule as FileStateCache. One caller builds a key while the others wait for it, and other
    keys are not blocked. A failed build is raised to its own caller and never stored, so nothing keeps a
    request's traceback alive and the next request tries again.
    """

    def __init__(self, maxsize=2):
        self.maxsize = maxsize
        self._entries = OrderedDict()
        self._lock = threading.Lock()
        self._building = {}  # key -> [lock, number of callers using it]
        self.builds = 0

    def get(self, key, build):
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                return self._entries[key]
            slot = self._building.setdefault(key, [threading.Lock(), 0])
            slot[1] += 1
        try:
            with slot[0]:
                with self._lock:
                    if key in self._entries:
                        self._entries.move_to_end(key)
                        return self._entries[key]
                value = build()
                with self._lock:
                    self.builds += 1
                    self._entries[key] = value
                    while len(self._entries) > self.maxsize:
                        self._entries.popitem(last=False)
                return value
        finally:
            with self._lock:
                slot[1] -= 1
                if not slot[1] and self._building.get(key) is slot:
                    del self._building[key]

    def __len__(self):
        with self._lock:
            return len(self._entries)

    def clear(self):
        with self._lock:
            self._entries.clear()
