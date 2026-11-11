"""Start the SphereCalib web application:  python -m spherecalib"""

from __future__ import annotations

import argparse
import threading
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser(description="SphereCalib – sphere centre / probe TCP calibration")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--config", default="config.json", help="configuration file")
    ap.add_argument("--results", default="results", help="directory for saved results")
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = ap.parse_args()

    import uvicorn

    from .app import create_app

    app = create_app(args.config, args.results)
    if not args.no_browser:
        host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
        threading.Timer(1.0, webbrowser.open, args=(f"http://{host}:{args.port}/",)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
