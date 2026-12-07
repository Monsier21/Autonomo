"""The only place where the agent deletes anything.

Rules (LESSONS R14):
  1. Only what the agent created itself and what is recreated may be deleted: snapshots, temporary files, old versions
     of the code for rollback. User files (settings, training, state) are never deleted.
  2. Every call must name a within folder: the target must lie STRICTLY inside it (after realpath).
     Leaving the folder (.., links, an empty string instead of a path) - a refusal, not a deletion.
  3. within cannot be a drive root, a home folder or too "high" a folder (fewer than 3 levels).
  4. The target cannot be a protected path or its parent (agent folder, app, home folder).
  5. Symbolic links to folders are not deleted recursively.
  6. Every deletion is written to deleted_log.txt (who, what, how much, why); temporary files/locks - without a record.
  7. In config.ini [safety] delete = off - nothing is deleted (only a "skipped" record in the journal).
Direct os.remove / os.unlink / shutil.rmtree outside this module are forbidden by the linter (tests/test_lessons.py).
"""
import os
import shutil
import time

MIN_DEPTH = 3

_audit_path = None
_protected = []
_enabled = True
_on_refuse = None


def configure(audit_path=None, protected=(), enabled=True, on_refuse=None):
    global _audit_path, _protected, _enabled, _on_refuse
    _audit_path = audit_path
    _protected = [_norm(p) for p in protected if p]
    _enabled = enabled
    _on_refuse = on_refuse


def is_enabled():
    return _enabled


def _norm(p):
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _parts(p):
    return [x for x in _norm(p).replace("\\", "/").split("/") if x and not x.endswith(":")]


def inside(path, root):
    """path strictly inside root (root itself does not count)."""
    try:
        rp, rr = _norm(path), _norm(root)
        return rp != rr and os.path.commonpath([rp, rr]) == rr
    except (ValueError, OSError):
        return False


def _refuse(why, path):
    if _on_refuse:
        try:
            _on_refuse(f"удаление отклонено ({why}): {path}")
        except (OSError, ValueError, TypeError):
            pass
    _audit("REFUSED", path, 0, why)
    return False


def _audit(kind, path, size, why):
    if not _audit_path:
        return
    try:
        with open(_audit_path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{kind}\t{path}\t{size}\t{why}\n")
    except OSError:
        pass


def _check(path, within):
    """None - allowed; otherwise a string with the reason for refusal."""
    if not path or not within:
        return "пустой путь"
    if len(_parts(within)) < MIN_DEPTH:
        return "папка within слишком высокая"
    home = _norm(os.path.expanduser("~"))
    if _norm(within) == home:
        return "within - домашняя папка"
    if not inside(path, within):
        return "вне папки within"
    np_ = _norm(path)
    for pr in _protected:
        if np_ == pr or (os.path.commonpath([np_, pr]) == np_ if _same_drive(np_, pr) else False):
            return "защищённый путь"
    return None


def _same_drive(a, b):
    return os.path.splitdrive(a)[0] == os.path.splitdrive(b)[0]


def remove_file(path, within, why="", audit=True):
    """Delete a file (or link) inside within. True - deleted. An OS error is propagated, like os.remove."""
    r = _check(path, within)
    if r:
        return _refuse(r, path)
    if os.path.isdir(path) and not os.path.islink(path):
        return _refuse("это папка, нужен remove_tree", path)
    if not _enabled:
        return _refuse("удаление выключено в config.ini [safety]", path)
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    os.remove(path)
    if audit:
        _audit("file", path, size, why)
    return True


def remove_tree(path, within, why="", ignore_errors=False):
    """Delete a whole folder inside within. Links to folders - refused."""
    r = _check(path, within)
    if r:
        return _refuse(r, path)
    if os.path.islink(path):
        return _refuse("символическая ссылка на папку", path)
    if not os.path.isdir(path):
        return False
    if not _enabled:
        return _refuse("удаление выключено в config.ini [safety]", path)
    size = 0
    for root, _d, files in os.walk(path):
        for f in files:
            try:
                size += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    shutil.rmtree(path, ignore_errors=ignore_errors)
    _audit("tree", path, size, why)
    return True


def remove_empty_dir(path, within, why=""):
    """Delete an empty folder inside within (a non-empty one - OSError, like os.rmdir)."""
    r = _check(path, within)
    if r:
        return _refuse(r, path)
    if not _enabled:
        return _refuse("удаление выключено в config.ini [safety]", path)
    os.rmdir(path)
    _audit("emptydir", path, 0, why)
    return True
