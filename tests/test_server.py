import base64
import email
import email.message
import io
import json
import os
import ssl
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
import zipfile
import zlib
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

    def server(self, sending=False, password=fakes.PASSWORD, **options):
        sender = app.Sender(fakes.USER, password) if sending else None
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


class Received(Base):
    """본문 검색과 받은 첨부파일 저장"""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(app.Path, "home", lambda: self.home)
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = self.home / "Downloads" / "hiworks-attachments"

    def only(self, *mails):
        self.pop.mails = list(mails)
        return self.server()

    @staticmethod
    def files(*files, head="", sender=fakes.USER):
        """따로 적지 않으면 회사 사람이 하이웍스에서 보낸 메일"""
        msg = email.message.EmailMessage()
        msg["From"], msg["Subject"] = sender, "files"
        msg.set_content("본문")
        for name, data in files:
            msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
        return (head or f"X-Authinfo: HIWORKS WEB authenticated <{sender}|1.2.3.4>\r\n").encode() + msg.as_bytes(
            policy=policy.SMTP)

    def save(self, *files, **options):
        result = self.ok(self.only(self.files(*files, **options)), "save_attachments", id="uid-1")
        return [f["name"] for f in result["saved"]], [f["reason"] for f in result["blocked"]]

    @staticmethod
    def office(**parts):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, text in {"[Content_Types].xml": "<Types/>", "xl/workbook.xml": "<workbook/>", **parts}.items():
                archive.writestr(name, text)
        return out.getvalue()

    def test_search_reads_bodies_and_attachment_names(self):
        server = self.server()
        found = self.ok(server, "search", query="똠방각하 김철수")["results"]
        self.assertEqual(([r["id"] for r in found], found[0]["snippet"]), (["uid-13"], "똠방각하 견적 견적서.pdf"))
        self.assertEqual(len(self.ok(server, "search", query="견적서.PDF")["results"]), 1)
        self.assertEqual(self.ok(server, "search", query="숨은 지시")["results"], [])
        self.assertEqual(self.pop.commands.count("TOP"), 16)
        self.assertNotIn("RETR", self.pop.commands)
        self.assertNotIn("text", self.ok(server, "list_mail")["mails"][0])

    def test_body_cut_in_the_middle_of_a_letter(self):
        for charset in ("utf-8", "cp949"):
            for shift in range(3):
                body = ("a" * shift + "단가 1,250,000원 " + "가나다라 " * 9000).encode(charset)
                raw = base64.encodebytes(body).replace(b"\n", b"\r\n")
                server = self.only(mail(body=raw, kind=f"text/plain; charset={charset}",
                                        extra="Content-Transfer-Encoding: base64\r\n"))
                found = self.ok(server, "search", query="1,250,000원")["results"]
                self.assertEqual(len(found), 1, (charset, shift))
                self.assertIn("가나다라", found[0]["snippet"])

    def test_broken_mail_does_not_block_the_list(self):
        server = self.only(mail("good"), mail("bad"))
        real = app.body_and_attachments
        with mock.patch.object(app, "body_and_attachments", side_effect=[ValueError, real(email.message_from_bytes(MAILS[0]))]):
            self.assertEqual(self.ok(server, "list_mail")["matched"], 2)

    def test_attachments_are_saved_unchanged(self):
        data, pdf = self.office(), b"%PDF-1.7\n" + bytes(range(256)) * 40
        server = self.only(self.files(("견적서.xlsx", data), ("도면.pdf", pdf)),
                           self.files(("견적서.xlsx", self.office(other="x"))))
        saved = self.ok(server, "save_attachments", id="uid-1", names=["견적서.xlsx"])["saved"]
        self.assertEqual(saved, [{"name": "견적서.xlsx", "path": str(self.folder / "견적서.xlsx"), "bytes": len(data)}])
        self.assertEqual(len(self.ok(server, "save_attachments", id="uid-1")["saved"]), 2)
        self.assertEqual(self.ok(server, "save_attachments", id="uid-2")["saved"][0]["path"],
                         str(self.folder / "견적서 (2).xlsx"))
        self.assertEqual(len(list(self.folder.iterdir())), 3)
        self.assertEqual((self.folder / "견적서.xlsx").read_bytes(), data)
        self.assertEqual((self.folder / "도면.pdf").read_bytes(), pdf)
        self.assertTrue(self.call(server, "save_attachments", id="uid-1", names=["없음.pdf"])["isError"])
        self.assertTrue(self.call(self.only(mail()), "save_attachments", id="uid-1")["isError"])

    def test_unsafe_names_stay_inside(self):
        names = ["../../evil.txt", "..\\..\\evil2.txt", "/etc/passwd.txt", "C:\\a:b.txt", ".zshrc.txt", "CON.txt",
                 "가" * 200 + ".txt"]
        result = self.ok(self.only(self.files(*[(n, b"x") for n in names])), "save_attachments", id="uid-1")
        self.assertEqual((len(result["saved"]), result["blocked"]), (len(names), []))
        for item in result["saved"]:
            path = Path(item["path"])
            self.assertEqual((path.parent, path.read_bytes()), (self.folder, b"x"))
            self.assertFalse(path.name.startswith("."))
        self.assertEqual([p.name for p in self.home.iterdir()], ["Downloads"])

    OUTSIDE = ("X-Received-IP-1: 10.0.0.1\r\n{top}X-SpamStatus: Non-Spam\r\nReceived: by hiworks\r\n"
               "X-Original-MAILFROM: <{envelope}>\r\nX-Authinfo: HIWORKS INFO none <1.2.3.4>\r\n{low}")
    DKIM, SPF = "X-DKIM-RESULT: pass (2048-bit key) header.d={}\r\n", "X-Received-IP-SPF: pass (x)\r\n"

    def outside(self, top="", envelope="bounce@evil.example", low=""):
        return self.OUTSIDE.format(top=top, envelope=envelope, low=low)

    def test_only_verified_and_trusted_senders(self):
        kim, note = "kim@vendor.example", ("a.txt", b"x")
        good = self.outside(self.DKIM.format("vendor.example"))
        self.assertEqual(self.save(note, sender=kim, head=good), ([], [f"처음 보는 외부 주소입니다({kim})"]))
        self.assertFalse(self.folder.exists())
        server = self.server()
        for bad in ("vendor.example", "@vendor.example", "a@b.example c@d.example", ""):
            self.assertTrue(self.call(server, "trust_sender", address=bad)["isError"], bad)
        self.assertEqual(self.ok(server, "trust_sender", address="KIM@vendor.example"), {"trusted_senders": [kim]})
        for head in (good, self.outside(self.SPF, kim), self.outside(self.DKIM.format("vendor.example"), low="Received: x\r\n")):
            self.assertEqual(self.save(note, sender=kim, head=head), (["a.txt"], []), head)
        fake = self.DKIM.format("vendor.example")
        inside = f"X-Authinfo: HIWORKS WEB authenticated <{kim}|1.2.3.4>\r\n"
        for head in (self.outside(), self.outside(self.SPF), self.outside(self.DKIM.format("evil.example")),
                     self.outside(self.DKIM.format("or.example")), self.outside(low=fake), self.outside(fake * 2),
                     self.outside(fake.replace("pass", "fail")), self.outside(low=inside), "X-Nothing: 1\r\n",
                     self.outside(self.SPF, low=f"X-Original-MAILFROM: <{kim}>\r\n"),
                     good + "From: other@vendor.example\r\n", good.replace("Non-Spam", "Spam"), inside * 2,
                     inside.replace(kim, "evil@evil.example")):
            self.assertEqual(self.save(note, sender=kim, head=head)[0], [], head)
        # 회사 주소를 사칭한 외부 메일
        self.assertEqual(self.save(note, head=self.outside(self.SPF))[0], [])
        self.assertEqual(self.ok(server, "trust_sender", address=kim, trusted=False), {"trusted_senders": []})
        self.assertEqual(self.save(note, sender=kim, head=good)[0], [])

    def test_dangerous_files_are_blocked_even_from_trusted_senders(self):
        packed = zlib.compress(b"1 0 <</S/JavaScript/JS(x)>>")
        stream = lambda info, data: b"%PDF-1.7\n1 0 obj\n<<" + info + b">>\nstream\n" + data + b"\nendstream\n"
        rel = '<Relationship Type="http://x/{}" Target="http://evil.example/a" TargetMode="External"/>'
        word = lambda text: self.office(**{"word/document.xml": text})
        ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        bad = [("run.exe", b"MZ"), ("견적서.pdf.LNK", b"L"), ("a.zip", self.office()), ("a.html", b"<p>"), ("a.svg", b"<svg/>"),
               ("a.hwp", ole), ("a.xls", ole), ("a.xlsm", self.office()), ("a.iso", b"x"), ("noext", b"x"), ("invoice\u202efdp.exe", b"MZ"),
               ("a.pdf", b"MZ"), ("b.pdf", b"%PDF-1.7 <</OpenAction<</S/JavaScript>>>>"), ("c.pdf", b"%PDF-1.7 <</S/J#61vaScript>>"),
               ("d.pdf", stream(b"/Type/ObjStm/Filter/FlateDecode", packed)), ("e.pdf", b"%PDF-1.7 <</Encrypt 1 0 R>>"),
               ("f.pdf", stream(b"/Type/ObjStm/Filter[/ASCIIHexDecode/FlateDecode]", packed.hex().encode())),
               ("g.pdf", stream(b"/Type/ObjStm/Filter/FlateDecode", b"broken")), ("h.pdf", b"%PDF-1.7 <</S/Launch/F(cmd.exe)>>"),
               ("a.xlsx", ole), ("b.xlsx", self.office(**{"xl/vbaProject.bin": "x"})), ("c.xlsx", b"PK\x03\x04broken"),
               ("d.xlsx", self.office(**{"xl/macrosheets/sheet1.xml": "x"})), ("e.xlsx", self.office(**{"xl/embeddings/oleObject1.bin": "x"})),
               ("f.docx", self.office(**{"word/_rels/settings.xml.rels": rel.format("attachedTemplate")})),
               ("g.docx", word("<w:instrText>DDE</w:instrText><w:instrText>AUTO cmd</w:instrText>")), ("h.docx", word("<!DOCTYPE x>")),
               ("i.xlsx", self.office(**{"xl/externalLinks/externalLink1.xml": "<ddeLink/>"})),
               ("a.txt", b"MZ\0"), ("a.csv", b"a,=cmd|'/c calc'!A1"), ("a.png", b"MZ"), ("b.jpg", b"<html>")]
        saved, reasons = self.save(*bad)
        self.assertEqual((saved, len(reasons)), ([], len(bad)))
        with mock.patch.object(app, "UNPACKED_LIMIT", 10):
            self.assertEqual(self.save(("a.xlsx", self.office()))[0], [])
        self.assertFalse(self.folder.exists())
        for hostile in (b"%PDF-1.7\n" + b"stream\n" * 500_000, b"%PDF-1.7\n" + b"<<#" * 500_000):
            started = time.monotonic()
            self.save(("x.pdf", hostile))
            self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(self.save(("x.txt", b"\t" * 1_000_000 + b"=" * 1_000_000))[0], ["x.txt"])
        good = [("a.pdf", stream(b"/Type/ObjStm/Filter/FlateDecode", zlib.compress(b"1 0 <</Type/Page>>"))),
                ("b.pdf", stream(b"/Subtype/Image/Filter/DCTDecode", b"\xff /JS /Launch \0")),
                ("a.xlsx", self.office(**{"xl/_rels/x.rels": rel.format("hyperlink"), "word/embeddings/Sheet1.xlsx": "x"})),
                ("a.csv", "품번,금액\r\n-1,=A1+B1\r\n".encode("cp949")), ("a.png", b"\x89PNG\r\n\x1a\nx")]
        self.assertEqual(self.save(*good), ([name for name, _ in good], []))

    @unittest.skipUnless(sys.platform in ("darwin", "win32"), "macOS·Windows 전용")
    def test_saved_file_is_marked_as_downloaded(self):
        path = self.ok(self.only(self.files(("a.txt", b"x"))), "save_attachments", id="uid-1")["saved"][0]["path"]
        if sys.platform == "win32":
            mark = Path(path + ":Zone.Identifier").read_text("ascii")
            self.assertIn("ZoneId=3", mark)
        else:
            mark = subprocess.run(["xattr", "-p", "com.apple.quarantine", path], capture_output=True, text=True).stdout
            self.assertTrue(mark.startswith("0081;"), mark)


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
        good, bad = self.server(sending=True), self.server(password="wrong-pw-123")
        out = json.dumps([good.handle({"id": 1, "method": "tools/list"}),
                          self.ok(good, "list_mail"), self.call(bad, "list_mail"),
                          self.call(bad, "fetch", id="uid-1")], ensure_ascii=False)
        self.assertNotIn(fakes.PASSWORD, out)
        self.assertNotIn("wrong-pw-123", out)

    def test_send_is_off_by_default(self):
        reply = self.server().handle({"id": 1, "method": "tools/call", "params": {
            "name": "send_mail", "arguments": {"to": ["a@example.com"], "subject": "s", "body": "b"}}})
        self.assertIn("error", reply)

    def test_send_refuses_malformed_recipients(self):
        server = self.server(sending=True)
        for bad in ("x", "x@localhost", "a@example.com, x@evil.example", "A <a@example.com>", "a@example.com\r\nBcc: x@e.co"):
            for field in ({"to": [bad]}, {"to": ["a@example.com"], "cc": [bad]}):
                self.assertTrue(self.call(server, "send_mail", subject="s", body="b", **field)["isError"], bad)
        self.assertTrue(self.call(server, "send_mail", to=["a@example.com"],
                                  subject="s\r\nBcc: x@evil.example", body="b")["isError"])
        self.assertEqual(self.smtp.commands, [])

    def test_send_with_non_ascii_password_explains_itself(self):
        result = self.call(self.server(sending=True, password="비번"), "send_mail",
                           to=["a@example.com"], subject="s", body="b")
        self.assertIn("비밀번호에", result["content"][0]["text"])
        self.assertEqual(self.smtp.sent, [])

    def test_send_works(self):
        got = self.ok(self.server(sending=True), "send_mail", to=["b@other.example"],
                      cc=["c@example.com"], subject="안녕하세요", body="본문\n.점")
        self.assertEqual(got, {"accepted": ["b@other.example", "c@example.com"], "refused": [],
                               "copy_in_inbox": True, "attachments": []})
        sent = email.message_from_bytes(self.smtp.sent[0], policy=policy.default)
        self.assertEqual((sent["Subject"], sent["From"]), ("안녕하세요", fakes.USER))
        self.assertIn("본문", sent.get_content())
        self.assertEqual(self.smtp.commands.count("RCPT"), 3)  # 내 사본 포함
        self.assertNotIn("user@example.com", sent["To"] + sent["Cc"])

    def test_reply_keeps_thread(self):
        self.ok(self.server(sending=True), "send_mail", to=["b@example.com"],
                subject="Re: x", body="b", reply_to_id="uid-16")
        sent = email.message_from_bytes(self.smtp.sent[0], policy=policy.default)
        self.assertEqual(sent["In-Reply-To"], "<m2@example.com>")
        self.assertEqual(sent["References"], "<m1@example.com> <m2@example.com>")


class Attaching(Base):
    def setUp(self):
        super().setUp()
        self.user_home = Path(self.home, "사용자").resolve()
        self.docs = self.user_home / "Documents"
        self.docs.mkdir(parents=True)
        patch = mock.patch.object(app.Path, "home", lambda: self.user_home)
        patch.start()
        self.addCleanup(patch.stop)
        self.app = self.server(sending=True)
        self.app.outbox.send_due(lambda: None)

    def file(self, name, data=b"x"):
        path = self.user_home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)

    def send(self, *paths, name="send_mail", **extra):
        return self.call(self.app, name, to=["a@example.com"], subject="s", body="본문",
                         attachments=list(paths), **extra)

    def sent_files(self):
        msg = email.message_from_bytes(self.smtp.sent[-1], policy=policy.default)
        self.assertIn("본문", msg.get_body().get_content())
        return [(a.get_filename(), a.get_payload(decode=True)) for a in msg.iter_attachments()]

    def test_files_arrive_unchanged(self):
        data = bytes(range(256)) * 20 + b"\r\n.\r\n"
        text = "첫 줄\n.둘째 줄\r\n".encode("cp949")
        nfd = "Documents/" + unicodedata.normalize("NFD", "견적서 최종.xlsx")
        result = self.send(self.file(nfd, data), self.file("Documents/메모.txt", text))
        self.assertFalse(result["isError"], result)
        self.assertEqual(self.sent_files(), [("견적서 최종.xlsx", data), ("메모.txt", text)])
        self.assertEqual(result["structuredContent"]["attachments"][1], {"name": "메모.txt", "bytes": len(text)})

    def test_unsafe_or_wrong_files_are_refused(self):
        outside = Path(self.home, "outside.pdf")
        outside.write_bytes(b"x")
        bad = [str(outside), "Documents/a.pdf", str(self.docs), str(self.docs / "none.pdf"),
               self.file(".ssh/config"), self.file("Documents/.hidden/a.pdf"), self.file("Library/a.pdf"),
               self.file("AppData/a.pdf"), self.file("Documents/server.pem"), self.file("Documents/id_rsa"),
               str(self.docs / ".." / ".." / "outside.pdf")]
        if sys.platform != "win32":
            link = self.docs / "link.pdf"
            link.symlink_to(self.user_home / ".ssh" / "config")
            bad.append(str(link))
        for path in bad:
            self.assertTrue(self.send(path)["isError"], path)
        with mock.patch.object(app, "MAX_ATTACH_BYTES", 5):
            self.assertTrue(self.send(self.file("a.bin", b"123"), self.file("b.bin", b"456"))["isError"])
        self.assertTrue(self.send(*[self.file("a.bin")] * 11)["isError"])
        self.assertEqual(self.smtp.sent, [])
        self.app.attachments = app.Attachments([self.home])
        self.assertFalse(self.send(str(outside))["isError"])

    def test_scheduled_attachment_is_a_snapshot_and_is_removed_after(self):
        path = self.file("Documents/a.pdf", b"original")
        when = datetime.now(app.KST) + timedelta(hours=1)
        make = lambda: app.Sender(fakes.USER, fakes.PASSWORD)
        for cancel in (False, True):
            Path(path).write_bytes(b"original")
            result = self.send(path, name="schedule_mail", send_at=when.strftime("%Y-%m-%dT%H:%M"))
            self.assertFalse(result["isError"], result)
            Path(path).write_bytes(b"changed")
            self.assertEqual(len(list(self.app.outbox.folder.glob("*.files"))), 1)
            if cancel:
                self.ok(self.app, "cancel_scheduled", id=result["structuredContent"]["id"])
            self.app.outbox.send_due(make, when + timedelta(minutes=1))
            self.assertEqual(list(self.app.outbox.folder.glob("*.files")), [])
        self.assertEqual(len(self.smtp.sent), 1)
        self.assertEqual(self.sent_files(), [("a.pdf", b"original")])


class WritingStyle(Attaching):
    test_files_arrive_unchanged = test_unsafe_or_wrong_files_are_refused = None
    test_scheduled_attachment_is_a_snapshot_and_is_removed_after = None

    @staticmethod
    def mail(day, body, sender=fakes.USER, kind="plain"):
        msg = email.message.EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = f"홍길동 <{sender}>", "a@example.com", f"제목 {day}"
        msg["Date"] = f"{day:02} Dec 2026 09:00:00 +0900"
        msg.set_content(body, subtype=kind)
        return msg.as_bytes()

    def mails(self):
        return {"보낸메일함/1.eml": self.mail(1, "안녕하세요, 홍길동입니다.\n첫 메일입니다.\n\n----- 원본 메일 -----\n상대 글"),
                "2.EML": self.mail(2, "<p>네, 확인했습니다.<br>감사합니다.</p><p>보낸 사람: 상대 &lt;x@y.zz&gt;</p><p>상대 글</p>",
                                   kind="html"),
                "3.eml": self.mail(3, "On Tue, Dec 1, 2026 at 9:00 AM A <a@example.com> wrote:\n> 상대 글"),
                "4.eml": self.mail(4, "남이 쓴 메일입니다. 상대 글", sender="other@example.com"),
                "../5.txt": b"x"}

    def test_samples_from_zip_folder_and_file(self):
        archive = self.docs / "보낸메일함.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for name, data in self.mails().items():
                z.writestr(name, data)
        for name, data in self.mails().items():
            if "txt" not in name:
                self.file("Documents/풀린 폴더/" + name, data)
        for path in (archive, self.docs / "풀린 폴더"):
            got = self.ok(self.app, "sent_samples", path=str(path))
            self.assertEqual([m["text"] for m in got["samples"]],
                             ["네, 확인했습니다.\n감사합니다.", "안녕하세요, 홍길동입니다.\n첫 메일입니다."])
            self.assertEqual((got["mine"], got["found"]), (2, 4))
        self.assertEqual(sorted(p.name for p in self.docs.iterdir()), sorted(["보낸메일함.zip", "풀린 폴더"]))
        self.assertEqual(got["files"], [str(path)])
        self.assertEqual(len(self.ok(self.app, "sent_samples", path=str(archive), limit=1)["samples"]), 1)
        one = self.file("Documents/one.eml", self.mails()["2.EML"])
        self.assertEqual(self.ok(self.app, "sent_samples", path=one)["mine"], 1)

    def test_samples_are_found_in_downloads(self):
        nothing = self.call(self.app, "sent_samples")
        self.assertIn("https://login.office.hiworks.com/example.com", nothing["content"][0]["text"])
        self.file("Downloads/broken.zip", b"PK\x03\x04broken")
        self.file("Downloads/사진/a.jpg")
        self.file("Downloads/mail/보낸메일함/1.eml", self.mails()["보낸메일함/1.eml"])
        archive = self.user_home / "Downloads" / "mail (1).zip"
        with zipfile.ZipFile(archive, "w") as z:
            for name, data in self.mails().items():
                z.writestr(name, data)
        got = self.ok(self.app, "sent_samples")
        self.assertEqual((got["mine"], len(got["files"])), (2, 2))
        with mock.patch.object(app.time, "time", return_value=time.time() + 90000):
            self.assertTrue(self.call(self.app, "sent_samples")["isError"])

    def test_bad_sample_files_are_explained(self):
        for path in (self.file("Documents/a.pdf"), self.file(".ssh/a.eml"), str(self.docs / "none.zip"),
                     self.file("Documents/broken.zip", b"PK\x03\x04broken"),
                     self.file("Documents/other.eml", self.mails()["4.eml"])):
            result = self.call(self.app, "sent_samples", path=path)
            self.assertTrue(result["isError"], path)
            self.assertNotIn("내부 오류", result["content"][0]["text"])

    def test_style_is_kept_replaced_and_removed(self):
        self.assertEqual(self.ok(self.app, "get_writing_style"), {"style": ""})
        for style in ("짧고 정중하게", "안녕하세요로 시작"):
            self.assertTrue(self.ok(self.app, "save_writing_style", style=style)["saved"])
            self.assertEqual(self.ok(self.server(), "get_writing_style"), {"style": style})
        self.assertTrue(self.call(self.app, "save_writing_style", style="가" * 4001)["isError"])
        self.assertFalse(self.ok(self.app, "save_writing_style", style=" ")["saved"])
        self.assertEqual(self.ok(self.app, "get_writing_style"), {"style": ""})


class Scheduling(Base):
    def setUp(self):
        super().setUp()
        self.app = self.server(sending=True)
        self.box = self.app.outbox
        self.now = datetime.now(app.KST)
        self.run_due(self.now)

    def run_due(self, now, password=fakes.PASSWORD):
        self.box.send_due(lambda: app.Sender(fakes.USER, password), now)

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

    def test_rejects_bad_requests(self):
        good = {"to": ["a@example.com"], "subject": "s", "body": "b", "send_at": "2099-01-01T09:00"}
        soon = (self.now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        for change in ({}, {"send_at": "2020-01-01T09:00"}, {"send_at": "내일 9시"},
                       {"send_at": "2027-02-30T09:00"}, {"send_at": soon, "to": ["a@b.example, c@d.example"]}):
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
        self.assertEqual([t["name"] for t in out[1]["result"]["tools"]], ["search", "fetch", "save_attachments", "trust_sender",
                                                                        "list_mail", "list_sent",
                                                                        "sent_samples", "get_writing_style",
                                                                        "save_writing_style"])
        self.assertEqual([t["name"] for t in out[1]["result"]["tools"] if not t["annotations"]["readOnlyHint"]],
                         ["save_attachments", "trust_sender", "save_writing_style"])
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

    def run_setup(self, answers, screen=None, **options):
        if screen is None:
            screen = mock.Mock()
            screen.address.side_effect = [a for a, _ in answers]
            screen.password.side_effect = [b for _, b in answers if b]
        self.screen = screen
        with mock.patch.object(app, "store_password") as self.store, \
                mock.patch.object(app, "remove_scheduler"), \
                mock.patch.object(app, "install_scheduler") as self.scheduler, \
                mock.patch("sys.stdout", io.StringIO()) as out:
            app.setup(screen, "", 500, **options)
        return out.getvalue()

    def test_setup_retries_and_stores_only_a_working_password(self):
        out = self.run_setup([("wrong", None), (fakes.USER, "bad"), (fakes.USER, fakes.PASSWORD)])
        self.store.assert_called_once_with(fakes.USER, fakes.PASSWORD)
        self.assertIn("로그인에 실패", self.screen.pop3.call_args.args[1])
        self.assertEqual(self.screen.pop3.call_args.args[0], "https://login.office.hiworks.com/example.com")
        text = self.config.read_text("utf-8")
        self.assertIn("[mcp_servers.hiworks_mail]", text)
        self.assertNotIn(fakes.PASSWORD, text + out)
        self.assertNotIn("--read-only", text)
        self.assertEqual(self.scheduler.call_args.args[0][1:], ["send-due", "--user", fakes.USER])
        self.assertTrue((self.home / "hiworks_mail_mcp.py").exists())

    def test_setup_read_only(self):
        self.run_setup([(fakes.USER, fakes.PASSWORD)], read_only=True)
        self.assertIn('"--read-only"]', self.config.read_text("utf-8"))
        self.scheduler.assert_not_called()

    def test_setup_failure_registers_nothing(self):
        canceled = mock.Mock()
        canceled.address.return_value = fakes.USER
        canceled.pop3.side_effect = app.Canceled()
        for answers, screen in (([(fakes.USER, "bad")] * 3, None), ([], canceled)):
            with self.assertRaises(app.UserError):
                self.run_setup(answers, screen=screen)
            self.store.assert_not_called()
            self.assertFalse(self.config.exists())

    def test_terminal_screen(self):
        with mock.patch("builtins.input", side_effect=[fakes.USER, ""]), \
                mock.patch.object(app.getpass, "getpass", return_value=fakes.PASSWORD):
            self.run_setup(None, screen=app.Terminal())
        self.assertIn(f'"{fakes.USER}"]', self.config.read_text("utf-8"))

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_windows_window(self):
        class Robot(app.TkWindow):
            def opened(self, root, submit):
                def fill():
                    for entry in root.winfo_children()[0].winfo_children():
                        if entry.winfo_class() == "Entry":
                            entry.delete(0, "end")
                            entry.insert(0, fakes.PASSWORD if entry["show"] else fakes.USER)
                    submit()
                root.after(200, fill)
        self.run_setup(None, screen=Robot())
        self.assertIn(f'"{fakes.USER}"]', self.config.read_text("utf-8"))

    @unittest.skipUnless(sys.platform == "darwin", "macOS 전용")
    def test_mac_window_passes_answers_and_cancel(self):
        def osascript(code, out="", err=""):
            return mock.patch.object(app.subprocess, "run", return_value=mock.Mock(
                returncode=code, stdout=out, stderr=err))
        with osascript(0, " pa ss \n") as run:
            self.assertEqual(app.MacWindow().password(fakes.USER), " pa ss ")
            self.assertNotIn(" pa ss ", str(run.call_args_list))
        with osascript(1, err="execution error: (-128)"), self.assertRaises(app.Canceled):
            app.MacWindow().address("", "")
        replies = [mock.Mock(returncode=0, stdout=f"{b}\n") for b in ("하이웍스 열기", "켰습니다")]
        with mock.patch.object(app.subprocess, "run", side_effect=replies), \
                mock.patch.object(app.webbrowser, "open") as opened:
            app.MacWindow().pop3("https://example.com", "")
        opened.assert_called_once_with("https://example.com")
        for script in (app.MacWindow.ASK % "", app.MacWindow.ASK % " with hidden answer", app.MacWindow.GUIDE,
                       app.MacWindow.TELL):
            built = app.subprocess.run(["/usr/bin/osacompile", "-o", str(self.home / "x.scpt"), "-"],
                                       input=script, text=True, capture_output=True, encoding="utf-8")
            self.assertEqual(built.returncode, 0, built.stderr)

    @unittest.skipUnless(sys.platform == "darwin" and os.environ.get("TEST_OS_SCHEDULER"), "키체인 시험")
    def test_mac_keychain_round_trip(self):
        user, password = "ci-test@example.com", "p\"a s\\$1'%x`;"
        with mock.patch.object(app, "KEYCHAIN_SERVICE", "hiworks-chatgpt-mcp-test"):
            self.addCleanup(app._security, "delete-generic-password", "-s", "hiworks-chatgpt-mcp-test",
                            "-a", user, capture_output=True)
            for value in ("old", password):
                app.store_password(user, value)
                self.assertEqual(app.load_password(user), value)
            self.assertTrue(app.delete_password(user))

    def test_register_keeps_other_settings(self):
        other = ('# 메모\r\nmodel = "x"\r\n\r\n[mcp_servers.hiworks_mail_other]\r\ncommand = "a"\r\n'
                 '\r\n[mcp_servers.hiworks_mail]\r\ncommand = "old"\r\n[mcp_servers.hiworks_mail.env]\r\nA = "1"\r\n'
                 '\r\n[projects."/a/b"]\r\ntrust_level = "trusted"')
        self.config.write_bytes(other.encode())
        app.register(fakes.USER, 500)
        app.register(fakes.USER, 500)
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
            self.assertEqual((table["default_tools_approval_mode"], table["tools"]),
                             ("writes", {name: {"approval_mode": "approve"} for name in
                                         ("save_writing_style", "save_attachments")}))
            self.assertEqual(table["args"], [str(self.home / "hiworks_mail_mcp.py"), "serve", "--user",
                                             fakes.USER])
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

    def test_window_is_used_when_there_is_no_terminal(self):
        with mock.patch("sys.stdin", io.StringIO()):
            if sys.platform in ("darwin", "win32"):
                self.assertNotIsInstance(app.choose_screen(False), app.Terminal)
            else:
                with self.assertRaises(app.UserError):
                    app.choose_screen(False)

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
