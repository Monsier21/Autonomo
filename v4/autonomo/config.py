"""User configuration: accounts and settings live outside the code.

- `config/accounts.yaml`  - the user's accounts (git-ignored); shape: config/accounts.example.yaml
- secrets (tokens, launcher e-mails) - environment / .env, referenced as ${NAME}; never stored in yaml or code.
"""
from __future__ import annotations

import os
import re
from typing import List

from .contracts import Account

_ENV = re.compile(r"\$\{([A-Z0-9_]+)\}")


def _expand(v):
    if isinstance(v, str):
        return _ENV.sub(lambda m: os.environ.get(m.group(1), ""), v)
    if isinstance(v, dict):
        return {k: _expand(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_expand(x) for x in v]
    return v


def load_yaml(path: str) -> dict:
    import yaml
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return _expand(yaml.safe_load(f) or {})


def load_accounts(path: str) -> List[Account]:
    data = load_yaml(path)
    out = []
    for game, rows in (data.get("games") or {}).items():
        for r in rows or []:
            r = dict(r)
            out.append(Account(game=game, nick=str(r.pop("nick")), launcher=str(r.pop("launcher", "")),
                               profile=str(r.pop("profile", "")), enabled=bool(r.pop("enabled", True)), extra=r))
    return out
