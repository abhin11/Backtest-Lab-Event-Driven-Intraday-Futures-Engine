"""One-window local launcher for the built Backtest Lab interface."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import threading
import time
from urllib.request import urlopen
import webbrowser

import uvicorn


def choose_port(preferred: int = 8000) -> int:
    ports = [preferred, *(port for port in range(8000, 8021) if port != preferred)]
    for port in ports:
        if not 1 <= port <= 65535:
            continue
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise RuntimeError("No free local port found between 8000 and 8020")


def open_when_ready(port: int) -> None:
    url = f"http://127.0.0.1:{port}/"
    for _ in range(40):
        try:
            with urlopen(f"{url}api/v1/health", timeout=0.25) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except OSError:
            time.sleep(0.25)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    if not (root / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("Built interface missing. Run Setup Backtest Lab.bat first.")
    try:
        preferred = int(os.environ.get("BACKTEST_LAB_API_PORT", "8000"))
        port = choose_port(preferred)
    except ValueError as error:
        raise SystemExit("BACKTEST_LAB_API_PORT must be a valid port number") from error
    print(f"Backtest Lab is opening at http://127.0.0.1:{port}/")
    print("Keep this window open. Press Ctrl+C to stop.")
    if os.environ.get("BACKTEST_LAB_NO_BROWSER") != "1":
        threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    uvicorn.run("backtester.api:app", host="127.0.0.1", port=port, workers=1)


if __name__ == "__main__":
    main()
