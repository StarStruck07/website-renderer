"""Serve the built site at http://localhost:8000/practice"""
import functools, http.server, socketserver, webbrowser
from pathlib import Path

SITE = Path(__file__).parent / "site"
PORT = 8000

class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

if __name__ == "__main__":
    if not SITE.exists():
        raise SystemExit("run: python build_site.py  first")
    handler = functools.partial(H, directory=str(SITE))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("", PORT), handler) as httpd:
        url = f"http://localhost:{PORT}/practice/"
        print(f"serving {SITE}\n  -> {url}\nCtrl-C to stop")
        try: webbrowser.open(url)
        except Exception: pass
        httpd.serve_forever()
