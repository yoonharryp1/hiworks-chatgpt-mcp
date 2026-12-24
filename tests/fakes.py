"""TLS로 동작하는 가짜 POP3/SMTP 서버. 실제 메일 서버에는 접속하지 않는다."""
import socketserver
import ssl
import subprocess
import threading
from pathlib import Path

USER, PASSWORD = "user@example.com", "s3cret-test-only"


def make_cert(folder):
    cert, key = Path(folder, "cert.pem"), Path(folder, "key.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", key, "-out", cert], check=True, capture_output=True)
    return cert, key


class _TLS(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, handler, cert, key):
        super().__init__(("127.0.0.1", 0), handler)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert, key)
        self.commands = []
        self.port = self.server_address[1]
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()

    def finish_request(self, request, address):
        try:
            with self.context.wrap_socket(request, server_side=True) as tls:
                self.RequestHandlerClass(tls, address, self)
        except (ssl.SSLError, OSError):
            pass


class _POP3(socketserver.StreamRequestHandler):
    def handle(self):
        mails = self.server.mails
        say = lambda text: self.wfile.write(text.encode() + b"\r\n")

        def block(data):
            say("+OK")
            for line in data.split(b"\r\n"):
                self.wfile.write((b"." if line.startswith(b".") else b"") + line + b"\r\n")
            say(".")

        say("+OK ready")
        for raw in self.rfile:
            name, *args = raw.decode().split()
            self.server.commands.append(name.upper())
            name = name.upper()
            if name == "USER":
                say("+OK")
            elif name == "PASS":
                say("+OK" if args == [PASSWORD] else "-ERR denied")
            elif name == "STAT":
                say(f"+OK {len(mails)} {sum(map(len, mails))}")
            elif name == "LIST":
                say(f"+OK {args[0]} {len(mails[int(args[0]) - 1])}")
            elif name == "UIDL":
                block(b"\r\n".join(b"%d uid-%d" % (i, i) for i in range(1, len(mails) + 1)))
            elif name == "TOP":
                head, _, body = mails[int(args[0]) - 1].partition(b"\r\n\r\n")
                block(b"\r\n".join([head, b"", *body.split(b"\r\n")[:int(args[1])]]))
            elif name == "RETR":
                block(mails[int(args[0]) - 1])
            elif name == "QUIT":
                say("+OK bye")
                return
            else:
                say("-ERR")


class _SMTP(socketserver.StreamRequestHandler):
    def handle(self):
        say = lambda text: self.wfile.write(text.encode() + b"\r\n")
        say("220 ready")
        for raw in self.rfile:
            line = raw.decode().strip()
            self.server.commands.append(line.split(":")[0].split()[0].upper())
            if line.upper().startswith("EHLO"):
                say("250-localhost")
                say("250 AUTH PLAIN")
            elif line.upper().startswith("AUTH"):
                say("235 ok")
            elif line.upper() == "DATA":
                say("354 go")
                body = b""
                while not body.endswith(b"\r\n.\r\n"):
                    body += self.rfile.readline()
                self.server.sent.append(body)
                say("250 ok")
            else:
                say("250 ok")


def pop3(cert, key, mails):
    server = _TLS(_POP3, cert, key)
    server.mails = mails
    return server


def smtp(cert, key):
    server = _TLS(_SMTP, cert, key)
    server.sent = []
    return server
