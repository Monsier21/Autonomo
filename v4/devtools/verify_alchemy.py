"""Проверка алхимии перед выкладкой: эталонные кадры сумки (tests/data/golden) + тесты правил.
Запуск: python3 devtools/verify_alchemy.py   (код возврата 0 - можно выкладывать)
Новый сбой в игре -> кадр shots/alch_plan_*.png в tests/data/golden/bag_<время>.png + запись в expected.json."""
import os
import subprocess
import sys

base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.exit(subprocess.call([sys.executable, "-m", "pytest", "-q", "tests/test_golden_bags.py", "tests/test_alchemy.py",
                          "tests/test_collector.py", "tests/test_l2m_shop.py"], cwd=base))
