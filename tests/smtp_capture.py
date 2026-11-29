"""Loopback-only SMTP sink used by the multi-process CRM workflow test."""

import socketserver
import threading
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from queue import Queue


class Capture(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 localhost test mail\r\n")
        while line := self.rfile.readline():
            verb = line.split(maxsplit=1)[0].upper()
            if verb == b"DATA":
                self.wfile.write(b"354 End with a dot\r\n")
                lines = []
                while chunk := self.rfile.readline():
                    if chunk == b".\r\n":
                        break
                    lines.append(chunk[1:] if chunk.startswith(b"..") else chunk)
                self.server.messages.put(BytesParser(policy=policy.default).parsebytes(b"".join(lines)))
            elif verb == b"QUIT":
                self.wfile.write(b"221 Bye\r\n")
                return
            self.wfile.write(b"250 OK\r\n")


@contextmanager
def mail_sink():
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Capture) as server:
        server.messages = Queue()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()
