"""Locate the cg-idm repository (the folder holding cgidm/) and make it importable.

Search order: $CGIDM_ROOT, the current directory and its parents, this script's parents.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def root() -> Path:
    starts = [os.environ.get("CGIDM_ROOT"), Path.cwd(), Path(__file__).resolve()]
    for s in filter(None, starts):
        for p in [Path(s), *Path(s).parents]:
            if (p / "cgidm" / "pipeline.py").exists():
                return p
    sys.exit("cg-idm repo not found: run from inside it or set CGIDM_ROOT")


ROOT = root()
for p in (ROOT, ROOT / "eval"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def load_json(path: str) -> dict:
    """Read JSON from a file path, or '-' for stdin."""
    text = sys.stdin.read() if path == "-" else Path(path).read_text()
    return json.loads(text)
