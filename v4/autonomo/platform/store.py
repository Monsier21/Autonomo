"""Reliable storage of agent state in JSON files.

Why: every module used to write its file via open(..., "w") + json.dump.
A power cut or a crash in the middle of a write left a truncated file, and two
threads could write the same file at once.

What the module gives:
  * atomic_write_json — write to a temporary file next to it, fsync, os.replace:
    the reader sees either the old version whole or the new one whole;
  * read_json — reading that does not fail on an empty or broken file;
  * JsonStore — an object over one file: a lock (threads + a lock file
    between processes), schema version and migrations, update() "read-modify-write".

The module does nothing by itself: it does not touch existing files until the owner module
explicitly switches to it. The schema version is kept in dicts under the "_schema" key;
a file without the key counts as version 0, so old files are read as they are.
"""
import json
import os
import tempfile
import threading
import time

from . import safedel

SCHEMA_KEY = "_schema"

_thread_locks = {}
_thread_locks_guard = threading.Lock()


def _thread_lock(path):
    key = os.path.abspath(path)
    with _thread_locks_guard:
        lk = _thread_locks.get(key)
        if lk is None:
            lk = _thread_locks[key] = threading.RLock()
        return lk


def atomic_write_json(path, data, indent=None, ensure_ascii=False):
    """Writes data to path atomically. Raises if it fails;
        the old file stays untouched."""
    path = os.path.abspath(path)
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=ensure_ascii, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            safedel.remove_file(tmp, d, "временный файл неудавшейся записи", audit=False)
        except OSError:
            pass
        raise


def read_json(path, default=None):
    """Reads JSON; if the file is missing, empty or broken, returns default."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class _FileLock:
    """Inter-process lock via file creation (O_EXCL). A stuck lock
        older than stale seconds is considered abandoned and is removed."""

    def __init__(self, path, timeout=10.0, stale=30.0):
        self.path = path + ".lock"
        self.timeout = timeout
        self.stale = stale
        self.fd = None

    def acquire(self):
        t0 = time.time()
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > self.stale:
                        safedel.remove_file(self.path, os.path.dirname(self.path), "брошенный замок", audit=False)
                        continue
                except OSError:
                    continue
                if time.time() - t0 > self.timeout:
                    raise TimeoutError("замок занят: " + self.path)
                time.sleep(0.05)

    def release(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None
                try:
                    safedel.remove_file(self.path, os.path.dirname(self.path), "замок снят", audit=False)
                except OSError:
                    pass


class JsonStore:
    """State of one file.

        version    — current schema version (for dicts).
        migrations — {from_version: function(data) -> data}; applied as a chain.
        default    — factory of the default value (dict by default).
        """

    def __init__(self, path, version=1, migrations=None, default=dict, indent=1):
        self.path = path
        self.version = version
        self.migrations = migrations or {}
        self.default = default
        self.indent = indent

    def _migrate(self, data):
        if not isinstance(data, dict):
            return data
        v = data.get(SCHEMA_KEY, 0)
        while v < self.version:
            fn = self.migrations.get(v)
            if fn is not None:
                data = fn(data)
            v += 1
            data[SCHEMA_KEY] = v
        return data

    def load(self):
        data = read_json(self.path, None)
        if data is None:
            return self.default()
        return self._migrate(data)

    def save(self, data):
        if isinstance(data, dict):
            data = dict(data)
            data[SCHEMA_KEY] = self.version
        with _thread_lock(self.path):
            lk = _FileLock(self.path)
            lk.acquire()
            try:
                atomic_write_json(self.path, data, indent=self.indent)
            finally:
                lk.release()

    def update(self, fn):
        """Reads, calls fn(data) (it may change in place or return a new one),
                writes. All under one lock."""
        with _thread_lock(self.path):
            lk = _FileLock(self.path)
            lk.acquire()
            try:
                data = self.load()
                res = fn(data)
                if res is not None:
                    data = res
                if isinstance(data, dict):
                    data = dict(data)
                    data[SCHEMA_KEY] = self.version
                atomic_write_json(self.path, data, indent=self.indent)
                return data
            finally:
                lk.release()
