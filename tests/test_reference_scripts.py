"""参考サイトを取るスクリプトの検査。自分のマシンの中だけで動くサーバーを相手にする。"""
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "design/workflow/reference-site-analysis/scripts"


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work)
        self.replies, self.seen = {}, []
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.seen.append(self.path)
                status, body = test.replies.get(self.path, (404, b"none"))
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.host = f"127.0.0.1:{server.server_port}"

    def run_script(self, name, *args, code=0):
        r = subprocess.run(["bash", str(SCRIPTS / name), *args], cwd=self.work, capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def listing(self, *rows):
        (self.work / "list.tsv").write_text("".join(f"{k}\thttp://{self.host}{p}\n" for k, p in rows))

    def test_refusal_stops_the_rest(self):
        for status in (401, 403, 429, 503):
            with self.subTest(status=status):
                shutil.rmtree(self.work / "reference", ignore_errors=True)
                self.seen.clear()
                self.replies = {"/a.jpg": (status, b"no"), "/b.jpg": (200, b"b"), "/c.css": (200, b"c")}
                self.listing(("img", "/a.jpg"), ("img", "/b.jpg"), ("css", "/c.css"))
                self.assertIn(str(status), self.run_script("fetch_assets.sh", "img", "list.tsv", code=3))
                self.assertEqual(self.seen, ["/a.jpg"])
                # 続けて別の種類やHTMLを取ろうとしても、送らない
                self.run_script("fetch_assets.sh", "css", "list.tsv", code=3)
                self.run_script("fetch_one.sh", f"http://{self.host}/c.css", "reference/c.css", code=3)
                self.assertEqual(self.seen, ["/a.jpg"])
                self.assertFalse((self.work / "reference/assets" / self.host / "a.jpg").exists())

    def test_page_status_is_checked(self):
        self.replies = {"/": (200, b"<html>"), "/no": (403, b"blocked")}
        self.run_script("fetch_one.sh", f"http://{self.host}/missing", "reference/x.html", code=1)
        self.assertIn("ok 200", self.run_script("fetch_one.sh", f"http://{self.host}/", "reference/original.html"))
        self.assertEqual((self.work / "reference/original.html").read_bytes(), b"<html>")
        self.run_script("fetch_one.sh", f"http://{self.host}/no", "reference/original.html", code=3)
        self.assertEqual((self.work / "reference/original.html").read_bytes(), b"<html>")

    def test_missing_file_is_reported_but_does_not_stop(self):
        self.replies = {"/z.jpg": (200, b"z")}
        self.listing(("img", "/a.jpg"), ("img", "/z.jpg"))
        self.assertIn("NG 404", self.run_script("fetch_assets.sh", "img", "list.tsv", code=1))
        self.assertEqual((self.work / "reference/assets" / self.host / "z.jpg").read_bytes(), b"z")

    def test_same_name_urls_are_both_kept(self):
        self.replies = {"/b.jpg?w=1": (200, b"one"), "/b.jpg?w=2": (200, b"two"), "/p": (200, b"p"), "/p/q.jpg": (200, b"q")}
        self.listing(*(("img", p) for p in self.replies))
        self.run_script("fetch_assets.sh", "img", "list.tsv")
        rows = [line.split("\t") for line in (self.work / "reference/saved.tsv").read_text().splitlines()]
        got = {url.split(self.host)[1]: (self.work / file).read_bytes() for _, url, file in rows}
        self.assertEqual(got, {k: v[1] for k, v in self.replies.items()})
        self.seen.clear()
        self.run_script("fetch_assets.sh", "img", "list.tsv")
        self.assertEqual(self.seen, [])

    def test_url_with_brackets_is_sent_once(self):
        self.replies = {"/a1.jpg": (429, b""), "/a2.jpg": (200, b"x"), "/a[1-2].jpg": (429, b"")}
        self.listing(("img", "/a[1-2].jpg"), ("img", "/b.jpg"))
        self.run_script("fetch_assets.sh", "img", "list.tsv", code=3)
        self.assertEqual(self.seen, ["/a[1-2].jpg"])

    def test_refusal_is_recorded_even_when_interrupted(self):
        fake = self.work / "bin"
        fake.mkdir()
        (fake / "curl").write_text(f'#!/bin/bash\necho "${{!#}}" >> "{self.work}/calls"\necho 429\nkill -TERM "$PPID"\n')
        (fake / "curl").chmod(0o755)
        self.listing(("img", "/a"), ("img", "/b"))
        with mock.patch.dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}"):
            self.run_script("fetch_assets.sh", "img", "list.tsv", code=3)
            (fake / "curl").write_text((fake / "curl").read_text().replace("echo 429", "echo 200"))
            (self.work / "reference/.refused").unlink()
            self.run_script("fetch_assets.sh", "img", "list.tsv", code=130)
        self.assertEqual(len((self.work / "calls").read_text().splitlines()), 2)

    def test_temporary_file_does_not_hit_saved_one(self):
        self.replies = {"/a.part": (200, b"first"), "/a?z": (200, b"second")}
        self.listing(("img", "/a.part"), ("img", "/a?z"))
        self.run_script("fetch_assets.sh", "img", "list.tsv")
        folder = self.work / "reference/assets" / self.host
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, {"a.part": b"first", "a": b"second"})

    def test_css_without_extension(self):
        f = self.work / "css2"
        f.write_text("@font-face{src:url(/f/a.woff2)}")
        r = subprocess.run([sys.executable, "-I", str(SCRIPTS / "list_assets.py"), str(f), "https://example.com/css2?abc", "css"],
                           capture_output=True, text=True, check=True)
        self.assertEqual(r.stdout, "font\thttps://example.com/f/a.woff2\n")


if __name__ == "__main__":
    unittest.main()
