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
    .add_local_dir(str(REPO_ROOT / "filinglens"), remote_path="/app/filinglens", ignore=["**/__pycache__", "**/*.pyc"])
    .add_local_dir(str(REPO_ROOT / "reports"), remote_path="/app/reports", ignore=["**/__pycache__", "**/*.pyc", "**/*_screenshot.png"])
    .add_local_dir(str(REPO_ROOT / "samples"), remote_path="/app/samples", ignore=["**/__pycache__", "**/*.pyc", "**/*_screenshot.png"])
    .add_local_dir(str(REPO_ROOT / "artifacts"), remote_path="/app/artifacts", ignore=["**/__pycache__", "**/*.pyc", "**/*_screenshot.png"])
)

# Optional VLM credentials: attach the "filinglens-vlm" Modal secret only when it exists,
# so the deterministic deployment works without any secret configured.
_optional_secrets = []
if os.environ.get("FILINGLENS_MODAL_VLM_SECRET", "1") != "0":
    try:
        _candidate = modal.Secret.from_name("filinglens-vlm")
        _candidate.hydrate()
        _optional_secrets.append(_candidate)
    except Exception:
        _optional_secrets = []


@app.function(
    image=image,
    secrets=_optional_secrets,
    cpu=1.0,
    memory=1024,
    timeout=300,
    min_containers=0,
    scaledown_window=60,
)
@modal.asgi_app()
def web():
    """Return the FilingLens FastAPI ASGI application."""
    import sys

    if "/app" not in sys.path:
        sys.path.insert(0, "/app")

    from filinglens.app import app as fastapi_app

    return fastapi_app
