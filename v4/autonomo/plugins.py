"""Plugin registry: game plugins are discovered from folders listed in the user config.

Public repo ships only `plugins/demo`; private game plugins live elsewhere and are added by path:

    plugins:
      paths: ["plugins", "D:/my-private-plugins"]

Each plugin folder contains `plugin.py` with a module-level `PLUGIN` (a GamePlugin instance).
A broken plugin is reported and skipped - it never stops the other games.
"""
from __future__ import annotations

import importlib.util
import os
from typing import Callable, Dict, List, Optional

from .contracts import GamePlugin


def discover(paths: List[str], log: Optional[Callable[..., None]] = None) -> Dict[str, GamePlugin]:
    found: Dict[str, GamePlugin] = {}
    for root in paths:
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            entry = os.path.join(root, name, "plugin.py")
            if not os.path.isfile(entry):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"autonomo_plugin_{name}", entry)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                plugin = getattr(mod, "PLUGIN", None)
                if not isinstance(plugin, GamePlugin):
                    raise TypeError("plugin.py must define PLUGIN = <GamePlugin instance>")
                if plugin.id in found:
                    raise ValueError(f"duplicate plugin id '{plugin.id}'")
                found[plugin.id] = plugin
            except Exception as e:  # one bad plugin must not break the others
                if log:
                    log(f"plugin '{name}' skipped: {e!r}", level="warn")
    return found


_CACHE: Dict[str, Dict[str, GamePlugin]] = {}
DEFAULT_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins")


def get(game: str, root: str = DEFAULT_ROOT, log: Optional[Callable[..., None]] = None) -> Optional[GamePlugin]:
    """Plugin of one game (discovered once per process and cached). None - no such plugin."""
    if root not in _CACHE:
        _CACHE[root] = discover([root], log=log)
    return _CACHE[root].get(game)
