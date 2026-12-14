"""Vercel serverless entry point for Turkey Fund Monitor (V2, nine funds).

Vercel's Python runtime imports this module and looks for a top-level WSGI
callable named ``app``. All traffic (pages, /api/*, /static/*) is routed here
by vercel.json.

The app runs READ-ONLY on Vercel: C.READ_ONLY becomes true because Vercel sets
VERCEL=1. In that mode app/db.py opens the committed data/monitor.db with
mode=ro&immutable=1 (no WAL/SHM sidecar files, no writes), and all mutating
HTTP methods are refused with 405. Data updates happen off-platform in GitHub
Actions, which writes the database, commits it, and lets Vercel redeploy.
"""
import os
import sys
from pathlib import Path

# The project root (config.py, app/, templates/, static/) must be importable
# regardless of Vercel's working directory.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Make read-only explicit even if the platform flag naming ever changes.
os.environ.setdefault("VERCEL", "1")

from app.web import app  # noqa: E402

__all__ = ["app"]
