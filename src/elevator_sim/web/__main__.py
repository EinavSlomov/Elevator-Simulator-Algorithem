"""Uvicorn CLI entrypoint for launching the 3D Smart Elevator web simulator."""

from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser
from collections.abc import Sequence

import uvicorn

_BROWSER_WAIT_S = 60.0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="elevator-sim-web",
        description="Launch the FastAPI + Three.js 3D Smart Elevator Simulator server.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000).")
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the browser when the server is ready; uses a free port if --port is taken.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable Uvicorn auto-reload for development.",
    )
    return parser


def pick_port(host: str, preferred: int) -> int:
    """Return ``preferred`` if it can be bound, otherwise a free port chosen by the OS."""
    for candidate in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, candidate))
            except OSError:
                continue
            return int(sock.getsockname()[1])
    return preferred


def open_browser_when_ready(host: str, port: int, timeout_s: float = _BROWSER_WAIT_S) -> bool:
    """Open the default browser once the server accepts connections."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                pass
        except OSError:
            time.sleep(0.2)
            continue
        webbrowser.open(f"http://{host}:{port}")
        return True
    return False


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(list(argv) if argv is not None else None)
    port = args.port
    if args.open:
        port = pick_port(args.host, args.port)
        threading.Thread(
            target=open_browser_when_ready, args=(args.host, port), daemon=True
        ).start()
    uvicorn.run(
        "elevator_sim.web.app:create_app",
        factory=True,
        host=args.host,
        port=port,
        reload=args.reload,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
