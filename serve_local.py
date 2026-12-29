#!/usr/bin/env python3
"""Local static server for frontend/ with Vercel-style clean URLs.

python serve_local.py [port]   (default 8000)

/blog          -> blog.html
/rashi-sharma  -> rashi-sharma.html
/blog-post     -> _blog-post.html
/anything      -> anything.html if it exists
"""
import os
import sys
import socketserver
from http.server import SimpleHTTPRequestHandler, HTTPServer

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")

CLEAN = {
    "/blog": "/blog.html",
    "/rashi-sharma": "/rashi-sharma.html",
    "/blog-post": "/_blog-post.html",
    "/admin": "/admin/index.html",
}


class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True


class CleanUrlHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        path = path.split("?", 1)[0].split("#", 1)[0]
        if path in CLEAN:
            path = CLEAN[path]
        elif not path.endswith("/") and not os.path.splitext(path)[1]:
            candidate = path + ".html"
            if os.path.isfile(os.path.join(ROOT, candidate.lstrip("/"))):
                path = candidate
        return super().translate_path(path)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):
        if "404" in (fmt % args):
            super().log_message(fmt, *args)


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    os.chdir(ROOT)
    server = ThreadingHTTPServer(("127.0.0.1", port), CleanUrlHandler)
    print(f"Serving frontend/ at http://localhost:{port} (clean URLs on)")
    server.serve_forever()


if __name__ == "__main__":
    main()
