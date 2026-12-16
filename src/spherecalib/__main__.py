"""Start the SphereCalib web application:  python -m spherecalib"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path


def _data_dir() -> Path:
    """Where config.json and results/ live by default.

    From source: the current working directory (unchanged behaviour).
    As a frozen executable: the folder containing the .exe if it is writable
    (portable use), otherwise %APPDATA%\\SphereCalib (e.g. under Program Files).
    """
    if not getattr(sys, "frozen", False):
        return Path.cwd()
    exe_dir = Path(sys.executable).resolve().parent
    try:
        probe = exe_dir / ".write-test"
        probe.write_text("")
        probe.unlink()
        return exe_dir
    except OSError:
        base = Path(os.environ.get("APPDATA") or Path.home())
        return base / "SphereCalib"


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _pick_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        if _port_free(host, port):
            return port
    raise SystemExit(f"No free port found in {preferred}-{preferred + 19} on {host}")


def main() -> None:
    data = _data_dir()
    ap = argparse.ArgumentParser(description="SphereCalib – sphere centre / probe TCP calibration")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8000,
                    help="port (default 8000; the next free port is used if it is taken)")
    ap.add_argument("--config", default=str(data / "config.json"), help="configuration file")
    ap.add_argument("--results", default=str(data / "results"), help="directory for saved results")
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = ap.parse_args()

    import uvicorn

    from spherecalib.app import create_app

    port = _pick_port(args.host, args.port)
    if port != args.port:
        print(f"Port {args.port} is in use, using {port} instead.", flush=True)
    print(f"Config:  {Path(args.config).resolve()}", flush=True)
    print(f"Results: {Path(args.results).resolve()}", flush=True)

    app = create_app(args.config, args.results)
    if not args.no_browser:
        host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
        threading.Timer(1.0, webbrowser.open, args=(f"http://{host}:{port}/",)).start()
    uvicorn.run(app, host=args.host, port=port, log_level="info")


if __name__ == "__main__":
    main()
