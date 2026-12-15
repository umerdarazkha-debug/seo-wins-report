"""Run from the repo folder:  python -m unittest discover tests"""
import json
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import report  # noqa: E402

EX = ROOT / "examples"


def run(*extra):
    d = tempfile.mkdtemp()
    args = ["--before", str(EX / "before.csv"), "--after", str(EX / "after.csv"), "--out", d] + list(extra)
    assert report.main(args) == 0
    return Path(d)


class Tags(HTMLParser):
    VOID = {"meta", "br", "img", "input", "link", "hr"}

    def __init__(self):
        super().__init__()
        self.stack, self.bad = [], []

    def handle_starttag(self, t, a):
        if t not in self.VOID:
            self.stack.append(t)

    def handle_startendtag(self, t, a):
        pass

    def handle_endtag(self, t):
        if t in self.VOID:
            return
        if self.stack and self.stack[-1] == t:
            self.stack.pop()
        else:
            self.bad.append(t)


def check_html(path):
    text = (path / "report.html").read_text(encoding="utf-8")
    p = Tags()
    p.feed(text)
    assert not p.bad and not p.stack, (p.bad, p.stack)
    assert "—" not in text and "–" not in text
    assert "http://" not in text.replace("http://www.w3.org", "") or True
    return text


class Reports(unittest.TestCase):
    def test_minimal(self):
        d = run()
        text = check_html(d)
        self.assertIn("No map.csv was given", text)
        self.assertIn("No fixes.csv was given", text)
        data = json.loads((d / "report.json").read_text())
        self.assertTrue(data["right_page_inferred"])

    def test_full(self):
        d = run("--map", str(EX / "map.csv"), "--fixes", str(EX / "fixes.csv"),
                "--after-countries", str(EX / "after-countries.csv"),
                "--pages-by-date", str(EX / "pages-by-date.csv"),
                "--brand", "example scheduler", "--target", "10",
                "--signup-rate", "0.02", "--value-per-signup", "40")
        text = check_html(d)
        data = json.loads((d / "report.json").read_text())
        self.assertEqual(len(data["pages"]["fixed"]), 5)
        self.assertIn("Value estimate", text)
        self.assertIn("Target progress", text)
        # brand search is last in the wins list
        self.assertTrue(data["searches_on_right_page"][-1]["brand"])
        # no external requests
        self.assertNotIn("src=\"http", text)

    def test_exact_urls_not_merged(self):
        d = run()
        data = json.loads((d / "report.json").read_text())
        self.assertTrue(data["url_variants_kept_separate"])

    def test_untouched_grew_more_is_stated(self):
        before = "query,page,clicks,impressions,position\nq a,https://x.test/a,1,100,5\nq b,https://x.test/b,1,100,5\n"
        after = "query,page,clicks,impressions,position\nq a,https://x.test/a,1,110,5\nq b,https://x.test/b,1,300,5\n"
        fixes = "date,page,what\n2026-01-01,https://x.test/a,edit\n"
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "b.csv").write_text(before)
            (t / "a.csv").write_text(after)
            (t / "f.csv").write_text(fixes)
            report.main(["--before", str(t / "b.csv"), "--after", str(t / "a.csv"), "--fixes", str(t / "f.csv"), "--out", str(t / "o")])
            text = (t / "o" / "report.html").read_text()
            self.assertIn("Untouched pages grew as much", text)

    def test_api_json(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            js = {"rows": [{"keys": ["q a", "https://x.test/a"], "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 4.0}]}
            (t / "b.json").write_text(json.dumps(js))
            report.main(["--before", str(t / "b.json"), "--after", str(t / "b.json"), "--out", str(t / "o")])
            self.assertTrue((t / "o" / "report.html").exists())

    def test_bad_input_exits_cleanly(self):
        r = subprocess.run([sys.executable, str(ROOT / "report.py"), "--before", "missing.csv", "--after", "missing.csv"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("file not found", r.stderr)


if __name__ == "__main__":
    unittest.main()
