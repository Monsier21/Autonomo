"""Замок «Claude правит файлы»: пока он включён, деплоер не применяет обновления (даже из трея).
python3 edit_lock.py on [минут=60] | off. Сам истекает через заданное время - забытый замок не вечен."""
import json
import os
import sys
import time

P = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".deploy", "editing.json")
on = len(sys.argv) > 1 and sys.argv[1] == "on"
mins = float(sys.argv[2]) if on and len(sys.argv) > 2 else 60
os.makedirs(os.path.dirname(P), exist_ok=True)
with open(P, "w", encoding="utf-8") as f:
    json.dump({"until": time.time() + mins * 60 if on else 0}, f)
print(f"замок включён на {int(mins)} мин" if on else "замок снят")
