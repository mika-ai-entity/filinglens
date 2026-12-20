"""Modal ASGI cloud deployment for FilingLens.

Deploys the full FastAPI application (live any-ticker SEC EDGAR XBRL engine,
PDF slide upload auditor, CV chart Lie Factor inspector, and optional Nemotron-3.5-Super-VL
multimodal extraction) to a public HTTPS endpoint.

Deploy:
    pip install modal
    modal setup
    # Optional: configure Nebius Token Factory or OpenAI-compatible VLM credentials
    modal secret create filinglens-vlm NEBIUS_API_KEY=<your-key>
    modal deploy deploy/modal_app.py
"""

from __future__ import annotations

import os
from pathlib import Path

import modal

REPO_ROOT = Path(__file__).resolve().parent.parent

app = modal.App("filinglens")

image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("poppler-utils")
    .pip_install_from_requirements(str(REPO_ROOT / "requirements.txt"))
    .env(
        {
            "FILINGLENS_CACHE_DIR": "/tmp/filinglens-cache",
            "SEC_USER_AGENT": os.environ.get("SEC_USER_AGENT", "FilingLens research@filinglens.org"),
            "PYTHONPATH": "/app",
        }
    )
    .add_local_dir(str(REPO_ROOT / "filinglens"), remote_path="/app/filinglens")
    .add_local_dir(str(REPO_ROOT / "reports"), remote_path="/app/reports")
    .add_local_dir(str(REPO_ROOT / "samples"), remote_path="/app/samples")
    .add_local_dir(str(REPO_ROOT / "artifacts"), remote_path="/app/artifacts")
)

_optional_secrets = []
try:
    _optional_secrets.append(modal.Secret.from_name("filinglens-vlm"))
except Exception:
    pass


@app.function(
    image=image,
    secrets=_optional_secrets,
    cpu=2.0,
    memory=2048,
    timeout=300,
    scaledown_window=300,
)
@modal.asgi_app()
def web():
    """Return the FilingLens FastAPI ASGI application."""
    import sys

    if "/app" not in sys.path:
        sys.path.insert(0, "/app")

    from filinglens.app import app as fastapi_app

    return fastapi_app
