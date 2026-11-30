"""Ручной запуск без трея (для отладки): python run.py full|check|rf|vampir|l2m"""
import sys

from agent import BASE, Agent, single_instance  # noqa: F401

if __name__ == "__main__":
    kind = sys.argv[1] if len(sys.argv) > 1 else "check"
    if not single_instance():
        print("Агент v3 уже запущен - используйте меню в трее.")
        sys.exit(1)
    a = Agent()
    if kind == "check":
        print(a.runner.check_all("вручную (run.py)"))
    else:
        print(a.runner.full_cycle(only=None if kind == "full" else kind, source="вручную (run.py)"))
