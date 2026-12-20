"""Repository-relative paths with a fallback to the bundled public sample inputs.

Local working copies may keep decks under ``data/`` and the SEC cache under
``cache/``. Fresh clones use the committed ``samples/`` copies instead, so the
offline demo and the test suite run without extra downloads.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"


def data_path(rel: str) -> Path:
    """Resolve ``data/<rel>``; fall back to ``samples/<rel>`` when absent."""
    primary = ROOT / "data" / rel
    if primary.exists():
        return primary
    bundled = SAMPLES / rel
    return bundled if bundled.exists() else primary


def default_cache_dir() -> Path:
    """Return the SEC cache dir, overridable via FILINGLENS_CACHE_DIR.

    When the local cache is empty, seed it from the bundled SEC EDGAR snapshots
    in ``samples/sec_cache`` so audits and tests work offline.
    """
    env = os.environ.get("FILINGLENS_CACHE_DIR")
    cache = Path(env) if env else ROOT / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    bundled = SAMPLES / "sec_cache"
    if bundled.is_dir():
        # Seed any bundled snapshot missing from the local cache (never overwrite a
        # refreshed local copy), so newly added issuers work offline even when an
        # older cache/ directory already exists.
        for src in bundled.iterdir():
            if src.is_file() and not (cache / src.name).exists():
                shutil.copy2(src, cache / src.name)
    return cache


def rel_to_root(path: str | Path) -> str:
    """Render a path relative to the repository root when it lives inside it."""
    p = Path(path)
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)
