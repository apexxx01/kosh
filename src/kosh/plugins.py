"""Load plug-in files: `kosh serve --plugin my_format.py`.

A plug-in is an ordinary Python file that imports a registry and registers into it:

    from kosh.registry import extractors
    @extractors.register(".rtf", label="Rich Text")
    def extract_rtf(path, raw): ...

Plug-ins run with your permissions, like any script you run, so they are only loaded
from files you name explicitly; nothing is picked up automatically from a folder.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from typing import List

from . import APP_NAME


class PluginError(ValueError):
    pass


def load_plugin(path: str):
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path) or not path.endswith(".py"):
        raise PluginError(f"Plug-in not found: {path} (give the path to a .py file).")
    name = "kosh_plugin_" + hashlib.sha1(path.encode()).hexdigest()[:10]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise PluginError(f"{APP_NAME} couldn't load {path} as a Python file.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as e:  # a broken plug-in must not take the app down with a traceback
        sys.modules.pop(name, None)
        raise PluginError(f"Plug-in {os.path.basename(path)} failed to load: {type(e).__name__}: {e}") from None
    return module


def load_all(paths: List[str]) -> List[str]:
    return [load_plugin(p).__name__ for p in paths or []]
