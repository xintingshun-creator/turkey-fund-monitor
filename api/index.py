"""Vercel serverless entry point for Turkey Fund Monitor.

Vercel's Python runtime imports this module and calls the WSGI ``app`` object.
All HTTP traffic (pages, /api/*, /static/*) is routed here by vercel.json.
The app runs in READ-ONLY mode on Vercel: it serves the committed SQLite
database; data updates happen off-platform via GitHub Actions.
"""
import os
import sys
from pathlib import Path

# Ensure the project root (where config.py / app / templates / static live) is
# importable regardless of Vercel's working directory.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Vercel sets VERCEL=1; make read-only explicit even if the platform flag changes.
os.environ.setdefault("VERCEL", "1")

from app.web import app  # noqa: E402

# Vercel expects the WSGI callable under the name `app`.
__all__ = ["app"]
