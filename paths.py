"""Resolves the app's two relevant directories — works both in normal
`python main.py` dev runs and inside a PyInstaller-frozen .exe.

BASE_DIR: where editable, client-owned files live (config.yaml, .env,
docs/). In dev that's the project folder; in a frozen .exe it must be the
folder containing the .exe itself (sys.executable's parent) — NOT the
PyInstaller temp extraction folder, which is wiped after the process exits
and isn't writable/editable by the client anyway.

RESOURCE_DIR: where bundled, read-only assets live (index.html, schema.sql)
that were packed into the .exe via --add-data. In a frozen .exe these
extract into sys._MEIPASS at startup; in dev they're just next to the code.
"""

import sys
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def _resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).parent


BASE_DIR = _base_dir()
RESOURCE_DIR = _resource_dir()
