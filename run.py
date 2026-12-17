#!/usr/bin/env python3
"""Standalone launcher: backend + Streamlit frontend, one command, no Docker.

Usage:
    python3 run.py            # backend :8000, frontend :8501, opens browser
    python3 run.py --no-browser
    python3 run.py --backend-only

What it does:
1. Creates models/ and data_store/ if missing.
2. Starts Uvicorn (FastAPI) as a subprocess, polls /api/v1/health until
   it succeeds (never a fixed sleep as a pass).
3. Starts Streamlit as a subprocess (unless --backend-only).
4. Opens the frontend in the default browser (unless --no-browser).
5. On Ctrl-C, terminates both subprocesses cleanly.

No model is required to start: without a GGUF the chatbot runs in
grounded extractive mode and reports that honestly in the UI.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def wait_health(url: str, timeout: int = 60) -> bool:
    import ssl

    # Self-signed certs (scripts/make_cert.sh) must not block the health
    # poll: this is a local liveness check, not a trust decision.
    ctx = ssl._create_unverified_context() if url.startswith("https://") else None
    for _ in range(timeout):
        try:
            with urllib.request.urlopen(url, timeout=2, context=ctx) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(1)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Llama RAG Chatbot — standalone launcher")
    parser.add_argument("--backend-only", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--backend-port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, default=8501)
    parser.add_argument("--ssl-cert", default=None, help="PEM cert for HTTPS backend (see scripts/make_cert.sh)")
    parser.add_argument("--ssl-key", default=None, help="PEM key for HTTPS backend")
    args = parser.parse_args()

    (ROOT / "models").mkdir(exist_ok=True)
    (ROOT / "data_store").mkdir(exist_ok=True)
    env = {"BACKEND_URL": f"http://localhost:{args.backend_port}"}
    import os

    backend_env = {**os.environ, **env}
    scheme = "http"
    uvicorn_cmd = [
        sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
        "--port", str(args.backend_port),
    ]
    if args.ssl_cert and args.ssl_key:
        scheme = "https"
        uvicorn_cmd += ["--ssl-certfile", args.ssl_cert, "--ssl-keyfile", args.ssl_key]
        env["BACKEND_URL"] = f"https://localhost:{args.backend_port}"
        backend_env = {**os.environ, **env}
    backend = subprocess.Popen(uvicorn_cmd, cwd=ROOT, env=backend_env)
    frontend = None
    try:
        print(f"Starting backend on {scheme}://127.0.0.1:{args.backend_port} …", flush=True)
        if not wait_health(f"{scheme}://127.0.0.1:{args.backend_port}/api/v1/health"):
            print("ERROR: backend did not become healthy in 60s. See its log above.")
            return 1
        print("Backend healthy.", flush=True)
        if args.backend_only:
            print("Backend-only mode. Press Ctrl-C to stop.")
            backend.wait()
            return 0
        frontend = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", "frontend/app.py",
             "--server.port", str(args.frontend_port), "--server.address", "127.0.0.1"],
            cwd=ROOT, env={**os.environ, **env},
        )
        url = f"http://localhost:{args.frontend_port}"
        print(f"Frontend: {url}  (Ctrl-C to stop both)", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        frontend.wait()
        return 0
    except KeyboardInterrupt:
        print("\nStopping…", flush=True)
        return 0
    finally:
        for proc in (frontend, backend):
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
