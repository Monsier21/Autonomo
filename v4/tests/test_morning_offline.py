"""01.12 утро: wake_offline снял офлайн у 11 аккаунтов, но L2M Thyone/Hanniba/Brinisbar не открылись (видеопамять).
Отметка потерялась, хотя игровой офлайн у них шёл. Теперь после цикла у неоткрывшихся отметка возвращается."""
import ast
import os
import time
import types
from autonomo.i18n import T

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent.py")


class Reg:
    def __init__(self):
        self.off = {("l2m", "A"): time.time() + 5 * 3600, ("l2m", "B"): time.time() + 5 * 3600,
                    ("l2m", "C"): time.time() + 100}
        self.set_calls = []

    def is_off(self, g, n):
        return (g, n) in self.off

    def offline(self, g):
        return {n: u for (gg, n), u in self.off.items() if gg == g}

    def set_offline(self, g, n, hours, reason=""):
        self.set_calls.append((g, n, hours))
        if hours:
            self.off[(g, n)] = time.time() + hours * 3600
        else:
            self.off.pop((g, n), None)


def _agent(open_nicks):
    src = open(PATH, encoding="utf-8").read()
    cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "Agent")
    body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ("wake_offline", "restore_unopened_offline")]
    ns = {"T": T, "time": time}
    exec(compile(ast.fix_missing_locations(ast.Module([ast.ClassDef("A", [], [], body, [])], [])), PATH, "exec"), ns)
    a = ns["A"]()
    a.registry = Reg()
    a.logs, a.notes = [], []
    a.log = lambda m, **k: a.logs.append(m)
    a.notify = a.notes.append
    a.offline = types.SimpleNamespace(
        accounts=lambda: [("l2m", "A", 1), ("l2m", "B", 2), ("l2m", "C", 3)], seen={},
        present=lambda g, n, slot: n in open_nicks)
    return a


def test_unopened_accounts_get_offline_mark_back_after_cycle():
    a = _agent(open_nicks={"A"})                        # открылся только A
    a.wake_offline("утренний запуск")
    assert not a.registry.off                            # офлайн снят у всех
    back = a.restore_unopened_offline()
    assert back == ["l2m B"]                             # B не открылся и срок большой - отметка вернулась
    assert ("l2m", "B") in a.registry.off and ("l2m", "A") not in a.registry.off
    assert ("l2m", "C") not in a.registry.off            # у C срок почти вышел - возвращать нечего
    assert "l2m B" in a.notes[-1]


def test_restore_without_wake_does_nothing():
    a = _agent(open_nicks=set())
    assert a.restore_unopened_offline() == [] and not a.registry.set_calls


def test_windows_state_reports_open_and_closed_known_accounts():
    src = open(PATH, encoding="utf-8").read()
    cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "Agent")
    body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "windows_state"]
    ns = {"T": T}
    exec(compile(ast.fix_missing_locations(ast.Module([ast.ClassDef("A", [], [], body, [])], [])), PATH, "exec"), ns)
    a = ns["A"]()
    a.offline = types.SimpleNamespace(accounts=lambda: [("l2m", "A", 1), ("l2m", "B", 2), ("rf", "C", 1)],
                                      present=lambda g, n, sl: {"A": True, "B": False, "C": None}[n])
    assert a.windows_state() == {"l2m|A": True, "l2m|B": False}        # неизвестное (None) не сообщаем
