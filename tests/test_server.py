import base64
import email
import io
import json
import os
import ssl
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from email import policy
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import fakes  # noqa: E402
import hiworks_mail_mcp as app  # noqa: E402


def mail(subject="Hello", sender="a@example.com", date="Tue, 01 Dec 2026 01:00:00 +0000",
         body=b"hi", kind="text/plain; charset=utf-8", extra=""):
    head = (f"From: {sender}\r\nTo: user@example.com\r\nSubject: {subject}\r\n"
            f"Date: {date}\r\n{extra}Content-Type: {kind}\r\n\r\n")
    return head.encode("utf-8") + body


def word(text, charset, label=None):
    return f"=?{label or charset}?B?{base64.b64encode(text.encode(charset)).decode()}?="


HTML = ('<style>x{}</style><p>보이는 글</p><div style="display: none">숨은 지시<br>둘째</div>'
        '<span hidden>숨김</span><img src="https://evil.example/x"><p>끝</p>'
        + "가" * 3000).encode()
MULTI = (b'--B\r\nContent-Type: text/plain; charset=euc-kr\r\n\r\n' + "똠방각하 견적".encode("cp949")
         + b'\r\n--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename="'
         + word("견적서.pdf", "utf-8").encode() + b'"\r\nContent-Transfer-Encoding: base64\r\n\r\nQUJD\r\n--B--\r\n')
MAILS = [mail(subject=f"old {i}", date="Mon, 02 Nov 2026 01:00:00 +0000") for i in range(1, 13)] + [
    mail(word("견적 요청", "utf-8"), word("김철수", "cp949", "ks_c_5601-1987") + " <kim@vendor.example>",
         kind='multipart/mixed; boundary="B"', body=MULTI),
    mail("HTML mail", date="Wed, 02 Dec 2026 16:30:00 +0000", kind="text/html; charset=utf-8", body=HTML),
    mail("no date", date="garbage", body=b"line1\r\n.dot\r\n"),
    mail("sent copy", "Me <USER@example.com>", date="Mon, 09 Nov 2026 01:00:00 +0000",
         extra="Message-ID: <m2@example.com>\r\nReferences: <m1@example.com>\r\n"),
]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.cert, cls.key = fakes.make_cert(cls.tmp.name)

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        patch = mock.patch.object(app, "home_dir", lambda: self.home)
        patch.start()
        self.addCleanup(patch.stop)
        self.pop = fakes.pop3(self.cert, self.key, MAILS)
        self.smtp = fakes.smtp(self.cert, self.key)
        for server in (self.pop, self.smtp):
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        real = ssl.create_default_context
        self.trust = mock.patch.object(app.ssl, "create_default_context",
                                       lambda: real(cafile=str(self.cert)))
        for patch in (self.trust, mock.patch.multiple(
                app, POP3_HOST="127.0.0.1", POP3_PORT=self.pop.port,
                SMTP_HOST="127.0.0.1", SMTP_PORT=self.smtp.port)):
            patch.start()
            self.addCleanup(patch.stop)

    def server(self, allow=(), password=fakes.PASSWORD, **options):
        sender = app.Sender(fakes.USER, password, list(allow)) if allow else None
        return app.Server(app.Mailbox(fakes.USER, password, **options), sender)

    def call(self, server, name, **arguments):
        return server.call({"name": name, "arguments": arguments})

    def ok(self, server, name, **arguments):
        result = self.call(server, name, **arguments)
        self.assertFalse(result["isError"], result)
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result["structuredContent"]


class Reading(Base):
    def test_search_matches_all_words_in_korean_headers(self):
        found = self.ok(self.server(), "search", query="견적 김철수")
        self.assertEqual([r["id"] for r in found["results"]], ["uid-13"])
        self.assertIn("[2026-12-01] 견적 요청 — 김철수", found["results"][0]["title"])
        self.assertEqual((found["scanned"], found["total"]), (16, 16))
        self.assertEqual(self.ok(self.server(), "search", query="견적 없는말")["results"], [])

    def test_fetch_reads_beyond_first_digit_of_count(self):
        self.assertEqual(self.ok(self.server(), "fetch", id="uid-2")["title"], "old 2")

    def test_fetch_multipart_cp949_and_attachment(self):
        got = self.ok(self.server(), "fetch", id="uid-13")
        self.assertEqual(got["text"], "똠방각하 견적")
        self.assertEqual(got["metadata"]["attachments"],
                         [{"name": "견적서.pdf", "type": "application/pdf", "bytes": 3}])

    def test_fetch_html_long_line_drops_hidden_text(self):
        text = self.ok(self.server(), "fetch", id="uid-14")["text"]
        self.assertTrue(text.startswith("보이는 글"))
        self.assertIn("끝", text)
        self.assertEqual(text.count("가"), 3000)
        for hidden in ("숨은", "둘째", "숨김", "evil"):
            self.assertNotIn(hidden, text)

    def test_missing_date_and_dot_stuffing(self):
        got = self.ok(self.server(), "fetch", id="uid-15")
        self.assertEqual((got["metadata"]["date"], got["text"]), ("", "line1\n.dot"))

    def test_list_filters_use_korean_dates(self):
        listed = self.ok(self.server(), "list_mail", since="2026-12-03", until="2026-12-03")
        self.assertEqual([m["subject"] for m in listed["mails"]], ["HTML mail"])
        listed = self.ok(self.server(), "list_mail", subject="OLD", limit=5)
        self.assertEqual((len(listed["mails"]), listed["matched"]), (5, 12))

    def test_scan_limit_is_reported_and_headers_are_cached(self):
        server = self.server(scan_limit=4)
        self.assertEqual(self.ok(server, "list_mail")["scanned"], 4)
        self.ok(server, "list_mail")
        self.assertEqual(self.pop.commands.count("TOP"), 4)

    def test_never_deletes(self):
        server = self.server()
        self.ok(server, "list_mail")
        self.ok(server, "fetch", id="uid-1")
        self.assertNotIn("DELE", self.pop.commands)

    def test_bad_arguments(self):
        server = self.server()
        for name, args in (("fetch", {}), ("fetch", {"id": "none"}), ("fetch", {"id": 1}),
                           ("search", {"query": "a", "x": 1}), ("list_mail", {"limit": 0}),
                           ("list_mail", {"limit": True}), ("list_mail", {"since": "어제"})):
            self.assertTrue(self.call(server, name, **args)["isError"], (name, args))


class Safety(Base):
    def test_untrusted_certificate_is_refused_before_password(self):
        self.trust.stop()
        try:
            result = self.call(self.server(), "list_mail")
        finally:
            self.trust.start()
        self.assertIn("인증서", result["content"][0]["text"])
        self.assertNotIn("PASS", self.pop.commands)

    def test_password_never_appears_in_output(self):
        good, bad = self.server(allow=["example.com"]), self.server(password="wrong-pw-123")
        out = json.dumps([good.handle({"id": 1, "method": "tools/list"}),
                          self.ok(good, "list_mail"), self.call(bad, "list_mail"),
                          self.call(bad, "fetch", id="uid-1")], ensure_ascii=False)
        self.assertNotIn(fakes.PASSWORD, out)
        self.assertNotIn("wrong-pw-123", out)

    def test_send_is_off_by_default(self):
        reply = self.server().handle({"id": 1, "method": "tools/call", "params": {
            "name": "send_mail", "arguments": {"to": ["a@example.com"], "subject": "s", "body": "b"}}})
        self.assertIn("error", reply)

    def test_send_only_to_allowed_domains(self):
        server = self.server(allow=["example.com"])
        for bad in ("x@evil.example", "x@sub.example.com", "x@example.com.evil.example",
                    "a@example.com, x@evil.example", "A <a@example.com>", "a@example.com\r\nBcc: x@e.co"):
            for field in ({"to": [bad]}, {"to": ["a@example.com"], "cc": [bad]}):
                self.assertTrue(self.call(server, "send_mail", subject="s", body="b", **field)["isError"], bad)
        self.assertTrue(self.call(server, "send_mail", to=["a@example.com"],
                                  subject="s\r\nBcc: x@evil.example", body="b")["isError"])
        self.assertEqual(self.smtp.commands, [])

    def test_send_with_non_ascii_password_explains_itself(self):
        result = self.call(self.server(allow=["example.com"], password="비번"), "send_mail",
                           to=["a@example.com"], subject="s", body="b")
        self.assertIn("비밀번호에", result["content"][0]["text"])
        self.assertEqual(self.smtp.sent, [])

    def test_send_works(self):
        got = self.ok(self.server(allow=["example.com"]), "send_mail", to=["b@EXAMPLE.com"],
                      cc=["c@example.com"], subject="안녕하세요", body="본문\n.점")
        self.assertEqual(got, {"accepted": ["b@EXAMPLE.com", "c@example.com"], "refused": [],
                               "copy_in_inbox": True})
        sent = email.message_from_bytes(self.smtp.sent[0], policy=policy.default)
        self.assertEqual((sent["Subject"], sent["From"]), ("안녕하세요", fakes.USER))
        self.assertIn("본문", sent.get_content())
        self.assertEqual(self.smtp.commands.count("RCPT"), 3)  # 내 사본 포함
        self.assertNotIn("user@example.com", sent["To"] + sent["Cc"])

    def test_reply_keeps_thread(self):
        self.ok(self.server(allow=["example.com"]), "send_mail", to=["b@example.com"],
                subject="Re: x", body="b", reply_to_id="uid-16")
        sent = email.message_from_bytes(self.smtp.sent[0], policy=policy.default)
        self.assertEqual(sent["In-Reply-To"], "<m2@example.com>")
        self.assertEqual(sent["References"], "<m1@example.com> <m2@example.com>")


class Scheduling(Base):
    def setUp(self):
        super().setUp()
        self.app = self.server(allow=["example.com"])
        self.box = self.app.outbox
        self.now = datetime.now(app.KST)
        self.run_due(self.now)

    def run_due(self, now, allow=("example.com",), password=fakes.PASSWORD):
        self.box.send_due(lambda: app.Sender(fakes.USER, password, list(allow)), now)

    def book(self, minutes=60, **extra):
        when = (self.now + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")
        return self.ok(self.app, "schedule_mail", **{"to": ["a@example.com"], "subject": "예약",
                                                     "body": "비밀 본문", "send_at": when, **extra})["id"]

    def state(self):
        got = self.ok(self.app, "list_scheduled")
        return [(r["id"], r["status"]) for r in got["reservations"]]

    def test_sends_once_at_the_right_time(self):
        id = self.book()
        self.run_due(self.now + timedelta(minutes=58))
        self.assertEqual((self.state(), self.smtp.sent), ([(id, "scheduled")], []))
        for _ in range(2):
            self.run_due(self.now + timedelta(minutes=61))
        self.assertEqual((self.state(), len(self.smtp.sent)), ([(id, "sent")], 1))
        stored = "".join(p.read_text("utf-8") for p in self.box.folder.glob("*.json"))
        self.assertNotIn("비밀 본문", stored)

    def test_cancel(self):
        id = self.book()
        self.ok(self.app, "cancel_scheduled", id=id)
        self.run_due(self.now + timedelta(minutes=61))
        self.assertEqual((self.state(), self.smtp.sent), ([(id, "canceled")], []))
        for bad in (id, "../../x", "0" * 12):
            self.assertTrue(self.call(self.app, "cancel_scheduled", id=bad)["isError"])

    def test_too_late_is_not_sent(self):
        id = self.book()
        self.run_due(self.now + timedelta(hours=5))
        self.assertEqual((self.state(), self.smtp.sent), ([(id, "failed")], []))

    def test_connection_failure_is_retried(self):
        id = self.book()
        with mock.patch.object(app, "SMTP_PORT", 1):
            self.run_due(self.now + timedelta(minutes=61))
        self.assertEqual(self.state(), [(id, "scheduled")])
        self.run_due(self.now + timedelta(minutes=62))
        self.assertEqual((self.state(), len(self.smtp.sent)), ([(id, "sent")], 1))

    def test_interrupted_or_uncertain_is_never_resent(self):
        first, second = self.book(), self.book(61)
        self.assertTrue(self.box._move(first, "scheduled", "sending"))
        old = time.time() - 3600
        os.utime(self.box._path(first, "sending"), (old, old))
        with mock.patch.object(app.smtplib.SMTP_SSL, "send_message", side_effect=OSError):
            self.run_due(self.now + timedelta(minutes=62))
        self.run_due(self.now + timedelta(minutes=63))
        self.assertEqual(sorted(self.state()), sorted([(first, "unknown"), (second, "unknown")]))
        self.assertEqual(self.smtp.sent, [])

    def test_allowed_domains_are_checked_again_when_sending(self):
        id = self.book()
        self.run_due(self.now + timedelta(minutes=61), allow=["other.example"])
        self.assertEqual((self.state(), self.smtp.sent), ([(id, "failed")], []))

    def test_rejects_bad_requests(self):
        good = {"to": ["a@example.com"], "subject": "s", "body": "b", "send_at": "2099-01-01T09:00"}
        soon = (self.now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        for change in ({}, {"send_at": "2020-01-01T09:00"}, {"send_at": "내일 9시"},
                       {"send_at": "2027-02-30T09:00"}, {"send_at": soon, "to": ["a@evil.example"]}):
            self.assertTrue(self.call(self.app, "schedule_mail", **{**good, **change})["isError"], change)
        old = time.time() - 3600
        os.utime(self.box.folder / "last-run", (old, old))
        result = self.call(self.app, "schedule_mail", **{**good, "send_at": soon})
        self.assertIn("동작하지 않아", result["content"][0]["text"])
        self.assertEqual(self.state(), [])

    def test_list_sent_shows_only_my_mail(self):
        self.assertEqual([m["subject"] for m in self.ok(self.app, "list_sent")["mails"]], ["sent copy"])
        self.assertEqual(self.ok(self.app, "list_sent", query="없음")["mails"], [])

    @unittest.skipUnless(os.environ.get("TEST_OS_SCHEDULER"), "운영체제에 실제로 등록하는 시험")
    def test_real_os_scheduler(self):
        program = app.install_copy()
        (Path.home() / ".hiworks-chatgpt-mcp").exists() and self.skipTest("이미 설치되어 있음")
        self.addCleanup(app.shutil.rmtree, Path.home() / ".hiworks-chatgpt-mcp", True)
        self.addCleanup(app.remove_scheduler)
        app.install_scheduler([str(program), "send-due", "--user", fakes.USER])
        beat = Path.home() / ".hiworks-chatgpt-mcp" / "outbox" / "last-run"
        for _ in range(100):
            if beat.exists():
                break
            time.sleep(0.3)
        self.assertTrue(beat.exists())
        self.assertTrue(app.remove_scheduler())
        self.assertFalse(app.remove_scheduler())


class Protocol(Base):
    def test_stdio_session(self):
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18"}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 3, "method": "nope"}]
        source = io.BytesIO(b"\n".join(json.dumps(x).encode() for x in lines) + b"\nnot json\n[]\n")
        sink = io.BytesIO()
        self.server().serve(source, sink)
        out = [json.loads(x) for x in sink.getvalue().splitlines()]
        self.assertEqual([o["id"] for o in out], [1, 2, 3, None, None])
        self.assertEqual(out[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in out[1]["result"]["tools"]], ["search", "fetch", "list_mail", "list_sent"])
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in out[1]["result"]["tools"]))
        self.assertEqual([o["error"]["code"] for o in out[2:]], [-32601, -32700, -32600])


class Setup(Base):
    def setUp(self):
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.config = Path(home.name, "config.toml")
        patch = mock.patch.dict(os.environ, {"CODEX_HOME": home.name})
        patch.start()
        self.addCleanup(patch.stop)

    def run_setup(self, passwords, **options):
        with mock.patch.object(app, "store_password") as store, \
                mock.patch.object(app, "load_password", side_effect=passwords), \
                mock.patch.object(app, "delete_password") as delete, \
                mock.patch.object(app, "remove_scheduler"), \
                mock.patch.object(app, "install_scheduler") as install, \
                mock.patch("builtins.input", side_effect=["wrong", fakes.USER, "9",
                                                          options.get("choice", "")]), \
                mock.patch("sys.stdout", io.StringIO()) as out:
            try:
                app.setup(None, [], 500)
            finally:
                self.stored, self.deleted = store.call_count, delete.call_count
                self.scheduler = install.call_args
        return out.getvalue()

    def test_setup_retries_then_registers(self):
        out = self.run_setup(["bad", fakes.PASSWORD])
        self.assertEqual((self.stored, self.deleted), (2, 0))
        text = self.config.read_text("utf-8")
        self.assertIn("[mcp_servers.hiworks_mail]", text)
        self.assertNotIn("allow-send-to", text)
        self.assertNotIn(fakes.PASSWORD, text + out)
        self.assertIsNone(self.scheduler)
        self.assertTrue((self.home / "hiworks_mail_mcp.py").exists())

    def test_setup_can_turn_on_sending(self):
        self.run_setup([fakes.PASSWORD], choice="2")
        self.assertIn('"--allow-send-to", "example.com"]', self.config.read_text("utf-8"))
        self.assertEqual(self.scheduler.args[0][1:], ["send-due", "--user", fakes.USER,
                                                      "--allow-send-to", "example.com"])

    def test_setup_failure_registers_nothing(self):
        with self.assertRaises(app.UserError):
            self.run_setup(["bad"] * 3)
        self.assertEqual(self.deleted, 1)
        self.assertFalse(self.config.exists())

    def test_register_keeps_other_settings(self):
        other = ('# 메모\r\nmodel = "x"\r\n\r\n[mcp_servers.hiworks_mail_other]\r\ncommand = "a"\r\n'
                 '\r\n[mcp_servers.hiworks_mail]\r\ncommand = "old"\r\n[mcp_servers.hiworks_mail.env]\r\nA = "1"\r\n'
                 '\r\n[projects."/a/b"]\r\ntrust_level = "trusted"')
        self.config.write_bytes(other.encode())
        app.register(fakes.USER, ["example.com"], 500)
        app.register(fakes.USER, ["example.com"], 500)
        text = self.config.read_bytes().decode()
        self.assertEqual(text.count("[mcp_servers.hiworks_mail]"), 1)
        self.assertNotIn('"old"', text)
        for kept in ("# 메모\r\n", "[mcp_servers.hiworks_mail_other]", 'trust_level = "trusted"'):
            self.assertIn(kept, text)
        try:
            import tomllib
        except ImportError:
            pass
        else:
            table = tomllib.loads(text)["mcp_servers"]["hiworks_mail"]
            self.assertEqual(table["command"], sys.executable)
            self.assertEqual(table["args"], [str(self.home / "hiworks_mail_mcp.py"), "serve", "--user",
                                             fakes.USER, "--allow-send-to", "example.com"])
        self.assertTrue(app.unregister())
        self.assertNotIn("[mcp_servers.hiworks_mail]", self.config.read_bytes().decode())
        self.assertFalse(app.unregister())

    @unittest.skipIf(sys.version_info < (3, 11), "tomllib 필요")
    def test_broken_config_is_left_alone(self):
        self.config.write_text("model = \n", "utf-8")
        with self.assertRaises(app.UserError):
            app.register(fakes.USER, [], 500)
        self.assertEqual(self.config.read_text("utf-8"), "model = \n")
        self.assertEqual(len(list(self.config.parent.iterdir())), 1)

    def test_setup_refuses_without_terminal(self):
        with mock.patch("sys.stdin", io.StringIO()), mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(app.main(["setup"]), 1)
        self.assertIn("자기 터미널", err.getvalue())

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_windows_credential_round_trip(self):
        user = "ci-test@example.com"
        self.addCleanup(app.windows_delete, user)
        app.windows_store(user, "p@ss 비번")
        self.assertEqual(app.load_password(user), "p@ss 비번")
        self.assertTrue(app.delete_password(user))
        self.assertIsNone(app.windows_load(user))


if __name__ == "__main__":
    unittest.main()
