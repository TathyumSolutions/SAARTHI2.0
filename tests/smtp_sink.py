"""
A tiny SMTP server for tests: accepts mail on localhost and keeps each
message, so a test can check that an email really went out over SMTP
(no mocks) without a mail provider or an extra package.

    with SmtpSink() as sink:
        os.environ["SMTP_HOST"], os.environ["SMTP_PORT"] = "127.0.0.1", str(sink.port)
        ... send ...
        msg = sink.messages[0]           # email.message.EmailMessage
"""
import email
import email.policy
import socketserver
import threading


class _Handler(socketserver.StreamRequestHandler):
    def _say(self, line):
        self.wfile.write((line + "\r\n").encode())

    def handle(self):
        self._say("220 localhost test SMTP")
        mail_from, rcpts = None, []
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode(errors="replace").rstrip("\r\n")
            cmd = line[:4].upper()
            if cmd in ("EHLO", "HELO"):
                self._say("250 localhost")
            elif cmd == "MAIL":
                mail_from, rcpts = line.split(":", 1)[1].strip(), []
                self._say("250 OK")
            elif cmd == "RCPT":
                rcpts.append(line.split(":", 1)[1].strip().strip("<>"))
                self._say("250 OK")
            elif cmd == "DATA":
                self._say("354 End data with <CR><LF>.<CR><LF>")
                body = []
                while True:
                    chunk = self.rfile.readline()
                    if chunk in (b".\r\n", b".\n", b""):
                        break
                    body.append(chunk[1:] if chunk.startswith(b"..") else chunk)
                msg = email.message_from_bytes(b"".join(body), policy=email.policy.default)
                self.server.sink.messages.append(msg)
                self.server.sink.envelopes.append((mail_from, list(rcpts)))
                self._say("250 OK queued")
            elif cmd == "QUIT":
                self._say("221 Bye")
                return
            else:  # RSET, NOOP and anything else
                self._say("250 OK")


class SmtpSink:
    def __init__(self):
        self.messages, self.envelopes = [], []
        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self._server.sink = self
        self.port = self._server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
