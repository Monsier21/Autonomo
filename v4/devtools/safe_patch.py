"""Безопасная правка живого файла сервера (backend запущен с node --watch и подхватывает файл при сохранении).
Использование (в VM Claude): python3 safe_patch.py <файл> <патч.json>, патч - [[старый текст, новый], ...].
Каждая замена должна встретиться ровно один раз. Новая версия пишется рядом как .next.<файл> и проверяется
(node --check для .js, py_compile для .py). Боевой файл НЕ трогается: его подменит деплоер на ПК (копия базы ->
повторная проверка в контейнере -> переименование -> проверка ключевых адресов -> откат при сбое).
После всех правок: devtools/edit_lock.py off и запрос деплоя с backend=true."""
import json
import os
import subprocess
import sys


def main(target, patch_path):
    tmp0 = os.path.join(os.path.dirname(os.path.abspath(target)), ".next." + os.path.basename(target))
    src = tmp0 if os.path.exists(tmp0) else target          # несколько правок подряд - поверх подготовленной
    with open(src, encoding="utf-8") as f:
        s = f.read()
    with open(patch_path, encoding="utf-8") as f:
        pairs = json.load(f)
    for i, (a, b) in enumerate(pairs, 1):
        n = s.count(a)
        if n != 1:
            sys.exit(f"замена {i}: найдено {n} раз (нужно ровно 1) - файл не тронут")
        s = s.replace(a, b)
    tmp = os.path.join(os.path.dirname(os.path.abspath(target)), ".next." + os.path.basename(target))
    # сначала проверка во временном файле вне папки сервера - при ошибке рядом с сервером ничего не остаётся
    ext = os.path.splitext(target)[1]
    chk_file = "/tmp/safe_patch_check" + ext
    with open(chk_file, "w", encoding="utf-8") as f:
        f.write(s)
    chk = ["node", "--check", chk_file] if ext == ".js" else [sys.executable, "-m", "py_compile", chk_file] \
        if ext == ".py" else None
    if chk:
        r = subprocess.run(chk, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("проверка не прошла - ничего не подготовлено:\n" + (r.stderr or r.stdout)[-800:])
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(s)
    print(f"ok: {len(pairs)} замен, подготовлено {tmp} (применит деплоер)")


if __name__ == "__main__":
    main(*sys.argv[1:3])
