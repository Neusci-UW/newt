"""The JavaScript version of Newt: python -m newt.web.js [--port N] [--no-browser] [--daq [DEVICE]]

The same pages as python -m newt.web, with no Python behind them: what the pages ask for is
answered by the JavaScript engine (static/engine/), which static/index.html runs in the
browser. This only hands the browser its files, as any static web server could: the pages
and the engine (static/), the lessons (../lessons) and Help's explanations (helptopics.py,
as JSON). Trials and settings are kept by the browser for this address, so keep the port.

The one thing a browser can't do is talk to the NI DAQ, so --daq also serves the device to
the engine, on the same address (daqbridge.py): Record's Set up then offers the NI DAQ.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import mimetypes
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from .. import helptopics
from . import lessons

STATIC = Path(__file__).parent / "static"
PORT = 8642


class Handler(BaseHTTPRequestHandler):
    bridge = None                       # daqbridge.Bridge, with --daq

    def log_message(self, *a):          # quiet
        pass

    def _send(self, body: bytes, ctype: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")      # a file that changed is the one run
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = unquote(self.path.split("?")[0])
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/static/index.html")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/daq":                                  # the engine's socket to the NI DAQ
            if self.bridge is None:
                return self._send(b"Started without --daq: no NI DAQ here.", "text/plain", 404)
            return self.bridge.serve(self)
        if path == "/static/engine/daq.json":               # is there one? (asked before it's tried)
            return self._send(json.dumps({"bridge": self.bridge is not None}).encode(), "application/json")
        if path == "/static/engine/helptopics.json":
            topics = {k: t for k, t in helptopics.TOPICS.items() if not t.get("retired")}
            return self._send(json.dumps(topics).encode(), "application/json")
        if path.startswith("/static/lessons/"):
            return self._send(*lessons.page(path[len("/static/lessons/"):]))
        if path.startswith("/static/"):
            f = (STATIC / path[len("/static/"):]).resolve()
            if STATIC.resolve() in f.parents and f.is_file():
                # (.js by name: Windows can say text/plain, and the engine's modules need this)
                ctype = "text/javascript" if f.suffix == ".js" else \
                    mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                return self._send(f.read_bytes(), ctype)
        self._send(b"not found", "text/plain", 404)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m newt.web.js",
                                 description="Newt's JavaScript version, in your web browser.")
    ap.add_argument("--port", type=int, default=PORT,
                    help=f"the port to serve on (default {PORT}; the browser keeps trials per address)")
    ap.add_argument("--no-browser", action="store_true", help="only serve (Ctrl+C to quit)")
    ap.add_argument("--daq", nargs="?", const="", metavar="DEVICE",
                    help="serve this computer's NI DAQ (USB-6003) to Newt, for Record's Set up to offer; "
                         "DEVICE names the one to use if it isn't Dev1 or the only one (e.g. --daq Dev2)")
    a = ap.parse_args(argv)
    if a.daq is not None:
        from . import daqbridge             # (only now: it loads numpy and, in the background, NI's driver)
        Handler.bridge = daqbridge.Bridge(a.daq)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    srv.daemon_threads = True
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Newt, the JavaScript version: {url}   (Ctrl+C to quit)", flush=True)
    if Handler.bridge is not None:
        print("With the NI DAQ: pick it in Record's Set up." if importlib.util.find_spec("nidaqmx")
              else f"--daq: {daqbridge.NO_DRIVER} No NI DAQ will be found.", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if Handler.bridge is not None:
            Handler.bridge.close()          # acquiring stops, and the outputs go to 0 V


if __name__ == "__main__":
    main()
