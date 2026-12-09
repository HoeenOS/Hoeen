#!/usr/bin/python3
"""test only: files for the VM (GET from SERVE) and its results (PUT into UPLOADS), on 127.0.0.1 only"""
import http.server, os, sys
SERVE, UPLOADS, PORT = sys.argv[1], sys.argv[2], int(sys.argv[3])
class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=SERVE, **k)
    def do_PUT(self):
        name = os.path.basename(self.path) or 'upload'
        length = int(self.headers.get('Content-Length', 0))
        with open(os.path.join(UPLOADS, name), 'wb') as f:
            f.write(self.rfile.read(length))
        self.send_response(201); self.end_headers()
http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
