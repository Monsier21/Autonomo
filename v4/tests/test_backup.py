"""Бэкап: без пароля не отправляет, раз в сутки, повтор после неудачи не чаще раза в час."""
import configparser
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.backup import Backup, latest_dump  # noqa: E402


def make(tmp_path, **opts):
    cp = configparser.ConfigParser()
    cp.read_string("[backup]\n" + "\n".join(f"{k} = {v}" for k, v in {"time": "00:00", "dir": str(tmp_path), **opts}.items()))
    said = []
    b = Backup(cp, str(tmp_path), None, lambda *a, **k: None, lambda k, t, u: said.append((k, u)))
    return b, said


def test_no_password_no_send(tmp_path):
    b, said = make(tmp_path, password="")
    assert b.due() and b.run() is False and said == [("backup_pwd", False)]
    assert not b.due()                              # повтор не раньше чем через час


def test_password_with_percent_is_read_raw(tmp_path):
    b, _ = make(tmp_path, password="ab%cd%ef12")
    assert b.opt("password") == "ab%cd%ef12"


def test_latest_dump(tmp_path):
    (tmp_path / "a.sql").write_text("1")
    os.utime(tmp_path / "a.sql", (1, 1))
    (tmp_path / "b.sql").write_text("2")
    assert latest_dump(str(tmp_path)).endswith("b.sql")


def test_disabled(tmp_path):
    b, _ = make(tmp_path, enabled="off", password="12345678")
    assert not b.due()
