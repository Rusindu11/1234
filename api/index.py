"""Vercel serverless entrypoint.

Vercel's Python runtime discovers the WSGI ``app`` object in this module.
The Flask application lives in ``webapp/app.py`` so it can also be run locally
with ``python webapp/app.py``.
"""

from __future__ import annotations

import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (REPO_ROOT, os.path.join(REPO_ROOT, "webapp")):
    if path not in sys.path:
        sys.path.insert(0, path)

from webapp.app import app  # noqa: E402,F401  (Vercel looks for ``app``)
