"""Transition-period state sync between the stable agent (v3) and Autonomo (v4).

Only one agent runs at a time. To keep both on the same memory (learned approvals, shop/packs marks, offline timers,
days already collected), v4:
  * on start: pulls every state file from v3 that is newer than its own copy;
  * while running: pushes its changed state files back to v3 every PUSH_EVERY seconds (and on stop).
So switching back to v3 (shortcut or morning autostart) continues from where v4 stopped. No v3 code changes.
Files are copied atomically (temp file + replace). Code, logs, snapshots are never synced.
"""
from __future__ import annotations

from autonomo.i18n import T  # noqa: E402
import glob
import os
import shutil
import threading
import time

PUSH_EVERY = 30
STATE_GLOBS = ("*.json", "*.ini", "*.txt", os.path.join("training", "items", "**", "*"))
NEVER = {"deploy_request.json", "tester.json", "config.example.json", "requirements.txt", "README.txt",
         "v3_log.txt", "v3_log_old.txt", "v3_crash.txt", "agent_log.txt", "agent_log_old.txt", "agent_crash.txt", "last_run.txt", "config.example.ini", "config.ini"}   # v4 has its own settings


def state_files(root: str):
    for pat in STATE_GLOBS:
        for p in glob.glob(os.path.join(root, pat), recursive=True):
            if os.path.isfile(p) and os.path.basename(p) not in NEVER and "__pycache__" not in p:
                yield os.path.relpath(p, root)


def _copy(src: str, dst: str):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".sync_tmp"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def sync(src_root: str, dst_root: str, only_newer: bool = True) -> list:
    """Copy state files src -> dst (newer only). Returns copied relative paths."""
    done = []
    for rel in state_files(src_root):
        s, d = os.path.join(src_root, rel), os.path.join(dst_root, rel)
        try:
            if only_newer and os.path.exists(d) and os.path.getmtime(d) >= os.path.getmtime(s):
                continue
            _copy(s, d)
            done.append(rel)
        except OSError:
            pass
    return done


class StateSync:
    def __init__(self, mine: str, other: str, log=None):
        self.mine, self.other, self.log = mine, other, log
        self._stop = threading.Event()

    def start(self):
        if not os.path.isdir(self.other):
            return False
        got = sync(self.other, self.mine)
        if self.log:
            self.log(T("statesync.sync_with_v3_fresh_memory", v=len(got)))
        threading.Thread(target=self._loop, daemon=True, name="statesync").start()
        return True

    def push(self):
        return sync(self.mine, self.other)

    def _loop(self):
        while not self._stop.wait(PUSH_EVERY):
            try:
                self.push()
            except Exception as e:  # sync must never break the agent
                if self.log:
                    self.log(T("statesync.sync_with_v3_failed", e=e), level="warn")

    def stop(self):
        self._stop.set()
        try:
            self.push()
        except OSError:
            pass
