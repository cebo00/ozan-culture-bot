from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


class Health(BaseHTTPRequestHandler):
    def do_HEAD(self):
        ok = self.path in ("/", "/health")
        self.send_response(200 if ok else 404)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", "2" if ok else "0")
        self.end_headers()
        return ok

    def do_GET(self):
        if self.do_HEAD():
            self.wfile.write(b"OK")

    def log_message(self, *args):
        pass


def serve(port):
    server = ThreadingHTTPServer(("0.0.0.0", port), Health)
    Thread(target=server.serve_forever, daemon=True, name="health").start()
    return server
