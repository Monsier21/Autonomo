"""30.11: Pause/F12 останавливал только текущий шаг, а очередь и автозапуски (умная очередь, сторож) стартовали дальше."""
import ast
import os
import queue
import threading
import time
import types

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent.py")


def _agent(hold_file):
    """agent.py тянет модули Windows - берём из исходника только stop_all/submit и AUTO_SRC."""
    src = open(PATH, encoding="utf-8").read()
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Agent")
    from autonomo.i18n import T
    ns = {"T": T, "time": time, "_queue": queue, "json": __import__("json"), "win": types.SimpleNamespace(idle_seconds=lambda: 0)}
    body = [n for n in cls.body if (isinstance(n, ast.FunctionDef) and n.name in ("stop_all", "submit", "_set_hold", "_load_hold"))
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("AUTO_SRC", "USER_CHECKS", "AWAY_SEC") for t in n.targets))]
    mod = ast.Module([ast.ClassDef("A", [], [], body, [])], [])
    exec(compile(ast.fix_missing_locations(mod), PATH, "exec"), ns)
    a = ns["A"]()
    a.HOLD_FILE = hold_file
    a.q = queue.Queue()
    a.busy = ""
    a.pick_jobs = [1]
    a.offline_jobs = [1]
    a.log = type("L", (), {"__call__": lambda self, m, **k: None, "stop_flag": threading.Event()})()
    return a


def test_stop_clears_queue_and_blocks_auto_submits(tmp_path):
    a = _agent(str(tmp_path / 'stop_hold.json'))
    a.q.put(("check", "сторож", None))
    a.q.put(("collect", "вручную", None))
    a.stop_all()
    assert a.q.empty() and not a.pick_jobs and not a.offline_jobs
    a.submit("collect_pick", "умная очередь: долг сбора")
    a.submit("collect", "утренний автозапуск")
    assert a.q.empty()                                   # автозапуски не стартуют
    a.submit("collect", "вручную")
    a.submit("collect_pick", "по кнопке из приложения", "app")
    assert a.q.qsize() == 2                              # ручные - можно сразу


def test_busy_run_gets_stop_flag_and_hold_expires(tmp_path):
    a = _agent(str(tmp_path / 'stop_hold.json'))
    a.busy = "collect"
    a.stop_all()
    assert a.log.stop_flag.is_set()
    a._hold_until = time.time() - 1
    a.submit("collect_pick", "умная очередь: долг сбора")
    assert a.q.qsize() == 1


def test_hold_survives_agent_restart(tmp_path):
    """30.11 21:50: деплой перезапустил агента - запрет автозапуска (в памяти) пропал, Vampir стартовал через 6 с."""
    a = _agent(str(tmp_path / "stop_hold.json"))
    a.stop_all()
    b = _agent(str(tmp_path / "stop_hold.json"))          # «перезапуск»: новый объект читает файл
    b._hold_until = b._load_hold()
    b.submit("collect_pick", "умная очередь: долг сбора")
    assert b.q.empty()
