#!/usr/bin/env python3
r"""
Start Arani API server on port 8765.

This runs alongside arani.py CLI, sharing the same LLM and orchestrator.
The API exposes Arani capabilities to the desktop UI.

Usage:
    python run_api.py          # Start API only
    .\Start-Arani.ps1          # Start API + UI + CLI
"""

import os
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "api.app:app",
        host="127.0.0.1",
        port=int(os.environ.get("ARANI_PORT", "8765")),
        reload=False,
        log_level="info",
    )
