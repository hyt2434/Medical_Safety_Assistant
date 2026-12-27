"""A stand-in for the language model server that fails on request (simulated failures, no real model).

The application under test is started with NLP_OLLAMA_URL pointing at this address."""
import http.server
import json
import os
import socketserver
import threading
import time
from urllib.parse import urlparse

URL = os.environ.get('PA5_MODEL_STUB', '')


class Stub:
    """mode: what the next calls answer. Nothing listens on the port while the stub is stopped."""

    def __init__(self):
        self.mode, self.calls, self.server = 'empty-list', 0, None

    def answer(self):
        def chat(content, **extra):
            return 200, json.dumps({'done': True, 'done_reason': 'stop', 'message': {'content': content}, **extra}).encode()
        empty = json.dumps({'medications': [], 'ambiguous': False})
        return {
            'empty-list': lambda: chat(empty),
            'not-json': lambda: chat('{"medications": [ {"name_raw": "Vasc'),
            'wrong-schema': lambda: chat('{"medications": "none", "extra": 1}'),
            'invented': lambda: chat(json.dumps({'medications': [{'name_raw': 'Warfarin', 'strength_raw': '5mg', 'evidence_text': 'Warfarin 5mg'}]})),
            'blank': lambda: chat('   '),
            'cut-off': lambda: chat('{"medications": [', done_reason='length'),
            'no-message': lambda: (200, b'{"done": true}'),
            'error-body': lambda: (200, b'{"error": "model not found"}'),
            'html': lambda: (200, b'<html>proxy</html>'),
            'http-500': lambda: (500, b'{"error": "out of memory"}'),
            'http-404': lambda: (404, b'{"error": "model not found"}'),
            'too-large': lambda: chat('x' * 200_001),
        }[self.mode]()

    def start(self, mode):
        self.mode, stub = mode, self
        if self.server:
            return self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length', 0)))
                stub.calls += 1
                if stub.mode == 'timeout':
                    time.sleep(6)  # longer than NLP_OLLAMA_TIMEOUT of the server under test
                    return
                status, body = stub.answer()
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True

            def handle_error(self, *args):  # the client gave up waiting: expected in the timeout mode
                pass

        self.server = Server((urlparse(URL).hostname, urlparse(URL).port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
