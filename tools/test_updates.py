"""tools/updates.py の試験（標準ライブラリの unittest）。

  python3 -m unittest discover -s tools -p 'test_*.py'
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import updates  # noqa: E402

T = "\t"
SITES_TEXT = ("repo\ttitle\turl\n"
              "aa\tページA\thttps://kken78.github.io/aa/\n"
              "bb\tページB & C\thttps://kken78.github.io/bb/\n")
INDEX_TEXT = ('<html><body><main><div class="wrap">\n<!-- updates start -->\n<!-- updates end -->\n'
              '<a class="card" href="https://kken78.github.io/aa/" data-site="aa">\n<h4>ページA</h4></a>\n'
              '<a class="card" href="https://kken78.github.io/bb/">\n<h3>ページB &amp; C</h3></a>\n'
              '</div></main></body></html>\n')


def sites():
    return updates.parse_sites(SITES_TEXT)


def src(*rows):
    return "date\ttext\turl\n" + "".join(T.join(r) + "\n" for r in rows)


def portal(*rows):
    return "date\trepo\ttext\turl\n" + "".join(T.join(r) + "\n" for r in rows)


class SourceFormTest(unittest.TestCase):
    def parse(self, text, repo="aa"):
        s = {x["repo"]: x for x in sites()}[repo]
        return updates.parse_source(text, s, "試し")

    def test_ok(self):
        rows = self.parse(src(("2026-12-03", "資料を追加しました。", ""),
                              ("2026-12-01", "表を追加しました。", "https://kken78.github.io/aa/x.html#y")))
        self.assertEqual([r["date"] for r in rows], ["2026-12-03", "2026-12-01"])
        self.assertEqual(rows[1]["url"], "https://kken78.github.io/aa/x.html#y")
        self.assertEqual(rows[0]["repo"], "aa")

    def test_header_only_and_blank_lines_and_crlf(self):
        self.assertEqual(self.parse("date\ttext\turl\n"), [])
        rows = self.parse("date\ttext\turl\r\n\r\n2026-12-03\t追加しました。\t\r\n")
        self.assertEqual(len(rows), 1)

    def test_bad(self):
        bad = [
            "date,text,url\n",                                          # 見出し行
            "date\ttext\n",                                              # 見出し行の欄
            "﻿date\ttext\turl\n",                                   # BOM
            src(("2026-12-03", "追加しました。")),                        # 欄の数
            src(("2026-12-03", "追加しました。", "", "x")),
            src(("2026/12/03", "追加しました。", "")),                    # 日付の形
            src(("2026-02-30", "追加しました。", "")),                    # 無い日
            src(("2026-12-03", "", "")),                                 # 空
            src(("2026-12-03", "追加しました", "")),                      # 句点が無い
            src(("2026-12-03", " 追加しました。", "")),                   # 前後の空白
            src(("2026-12-03", "<b>追加</b>しました。", "")),              # タグ
            src(("2026-12-03", "追加しました。", "https://kken78.github.io/bb/")),   # ほかのリポジトリ
            src(("2026-12-03", "追加しました。", "https://kken78.github.io/aa")),    # 公開 URL で始まらない
            src(("2026-12-03", "追加しました。", "https://kken78.github.io/aa/a b")),  # 空白
            src(("2026-12-03", "追加しました。", 'https://kken78.github.io/aa/"x')),
        ]
        for text in bad:
            with self.assertRaises(updates.UpdatesError, msg=repr(text)):
                self.parse(text)

    def test_portal_form(self):
        rows = updates.parse_portal(portal(("2026-12-03", "bb", "追加しました。", "")), sites())
        self.assertEqual(rows[0]["repo"], "bb")
        with self.assertRaises(updates.UpdatesError):
            updates.parse_portal(portal(("2026-12-03", "zz", "追加しました。", "")), sites())
        with self.assertRaises(updates.UpdatesError):
            updates.parse_portal(src(("2026-12-03", "追加しました。", "")), sites())


class BlankDateTest(unittest.TestCase):
    """各リポジトリの updates.tsv の date を空で書いたとき（DESIGN.md 2.6。決定 2026-12-04）"""

    def fetch(self, files, previous=(), today="2026-12-05"):
        with tempfile.TemporaryDirectory() as d:
            for repo, text in files.items():
                os.makedirs(os.path.join(d, repo))
                with open(os.path.join(d, repo, "updates.tsv"), "w", encoding="utf-8") as f:
                    f.write(text)
            rows, _ = updates.fetch_all(sites(), d, log=lambda *a: None, previous=list(previous), today=today)
        return [(r["date"], r["repo"], r["text"]) for r in rows]

    def test_blank_date_is_allowed_only_in_sources(self):
        s = {x["repo"]: x for x in sites()}["aa"]
        rows = updates.parse_source(src(("", "追加しました。", "")), s, "試し")
        self.assertEqual(rows[0]["date"], "")
        with self.assertRaises(updates.UpdatesError):
            updates.parse_portal(portal(("", "aa", "追加しました。", "")), sites())

    def test_blank_date_gets_today(self):
        got = self.fetch({"aa": src(("", "新しい。", ""), ("2026-12-01", "古い。", ""))})
        self.assertEqual(got, [("2026-12-05", "aa", "新しい。"), ("2026-12-01", "aa", "古い。")])

    def test_refetch_keeps_date(self):
        files = {"aa": src(("", "新しい。", ""))}
        first = self.fetch(files, today="2026-12-05")
        prev = updates.parse_portal(portal(*[(d, r, t, "") for d, r, t in first]), sites())
        again = self.fetch(files, previous=prev, today="2026-12-09")
        self.assertEqual(again, [("2026-12-05", "aa", "新しい。")])

    def test_previous_must_match_repo_text_url(self):
        prev = updates.parse_portal(portal(("2026-12-01", "aa", "新しい。", ""),
                                           ("2026-12-02", "bb", "同じ文。", "")), sites())
        files = {"aa": src(("", "新しい。", "https://kken78.github.io/aa/p.html"), ("", "同じ文。", ""))}
        got = self.fetch(files, previous=prev)
        self.assertEqual(got, [("2026-12-05", "aa", "新しい。"), ("2026-12-05", "aa", "同じ文。")])

    def test_edited_text_is_a_new_row(self):
        prev = updates.parse_portal(portal(("2026-12-01", "aa", "直す前。", "")), sites())
        got = self.fetch({"aa": src(("", "直したあと。", ""))}, previous=prev)
        self.assertEqual(got, [("2026-12-05", "aa", "直したあと。")])
        # 直すときに date を書けば、その日のまま
        got = self.fetch({"aa": src(("2026-12-01", "直したあと。", ""))}, previous=prev)
        self.assertEqual(got, [("2026-12-01", "aa", "直したあと。")])

    def test_written_date_wins_over_previous(self):
        prev = updates.parse_portal(portal(("2026-12-01", "aa", "追加しました。", "")), sites())
        got = self.fetch({"aa": src(("2026-11-20", "追加しました。", ""))}, previous=prev)
        self.assertEqual(got, [("2026-11-20", "aa", "追加しました。")])

    def test_mixed_with_dated_rows_and_order(self):
        """空の date の行と、date のある行が混ざっても、並び（新しい順、同じ日はカードの順、同じページはファイルの順）が崩れない"""
        prev = updates.parse_portal(portal(("2026-12-03", "aa", "A3。", "")), sites())
        files = {"aa": src(("", "A1。", ""), ("", "A2。", ""), ("", "A3。", ""), ("2026-11-30", "A4。", "")),
                 "bb": src(("", "B1。", ""), ("2026-12-05", "B2。", ""), ("2026-12-03", "B3。", ""))}
        got = self.fetch(files, previous=prev, today="2026-12-05")
        self.assertEqual(got, [("2026-12-05", "aa", "A1。"), ("2026-12-05", "aa", "A2。"),
                               ("2026-12-05", "bb", "B1。"), ("2026-12-05", "bb", "B2。"),
                               ("2026-12-03", "aa", "A3。"), ("2026-12-03", "bb", "B3。"),
                               ("2026-11-30", "aa", "A4。")])

    def test_today_default_is_jst(self):
        self.assertRegex(updates.today_jst(), r"^\d{4}-\d{2}-\d{2}$")


class LintTest(unittest.TestCase):
    def lint(self, text, folder="aa", repo=None):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, folder))
            p = os.path.join(d, folder, "updates.tsv")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return updates.main(["--lint", p] + (["--repo", repo] if repo else []))

    def test_lint(self):
        self.assertEqual(self.lint("date\ttext\turl\n"), 0)
        self.assertEqual(self.lint(src(("", "追加しました。", ""), ("2026-12-03", "直しました。", ""))), 0)
        self.assertEqual(self.lint(src(("", "追加しました。", "https://kken78.github.io/aa/x.html"))), 0)
        self.assertEqual(self.lint(src(("", "句点なし", "")), ), 1)
        self.assertEqual(self.lint(src(("12/3", "追加しました。", ""))), 1)
        self.assertEqual(self.lint("date\trepo\ttext\turl\n"), 1)

    def test_lint_repo_from_folder_or_argument(self):
        row = src(("", "追加しました。", "https://kken78.github.io/aa/x.html"))
        self.assertEqual(self.lint(row, folder="bb"), 1)
        self.assertEqual(self.lint(row, folder="bb", repo="aa"), 0)

    def test_lint_does_not_need_index(self):
        saved = updates.INDEX
        updates.INDEX = "/存在しない/index.html"
        try:
            self.assertEqual(self.lint(src(("", "追加しました。", ""))), 0)
        finally:
            updates.INDEX = saved


class SitesTest(unittest.TestCase):
    def test_bad_sites(self):
        for text in ("repo\ttitle\turl\n",
                     "repo\ttitle\turl\naa\tA\thttps://kken78.github.io/bb/\n",
                     "repo\ttitle\turl\naa\tA\thttps://kken78.github.io/aa/\naa\tB\thttps://kken78.github.io/aa/\n",
                     "repo\ttitle\turl\naa\t\thttps://kken78.github.io/aa/\n"):
            with self.assertRaises(updates.UpdatesError, msg=repr(text)):
                updates.parse_sites(text)

    def test_cards(self):
        updates.check_sites_against_cards(sites(), INDEX_TEXT)
        for broken in (INDEX_TEXT.replace("<h4>ページA</h4>", "<h4>ページA2</h4>"),
                       INDEX_TEXT.replace('href="https://kken78.github.io/bb/"', 'href="https://kken78.github.io/cc/"'),
                       INDEX_TEXT.replace('<a class="card" href="https://kken78.github.io/bb/">\n<h3>ページB &amp; C</h3></a>\n', "")):
            with self.assertRaises(updates.UpdatesError):
                updates.check_sites_against_cards(sites(), broken)

    def test_repo_files_match_cards(self):
        with open(updates.INDEX, encoding="utf-8") as f:
            index = f.read()
        with open(updates.SITES_TSV, encoding="utf-8") as f:
            ss = updates.parse_sites(f.read())
        updates.check_sites_against_cards(ss, index)
        self.assertEqual(len(ss), 10)
        self.assertNotIn("hino-context", [s["repo"] for s in ss])


class OrderTest(unittest.TestCase):
    def test_sort(self):
        rows = updates.parse_portal(portal(
            ("2026-11-01", "aa", "古いA。", ""),
            ("2026-12-03", "bb", "B1。", ""),
            ("2026-12-03", "aa", "A1。", ""),
            ("2026-12-03", "bb", "B2。", ""),
            ("2026-12-04", "bb", "新しいB。", ""),
        ), sites())
        got = [r["text"] for r in updates.sort_rows(rows, sites())]
        self.assertEqual(got, ["新しいB。", "A1。", "B1。", "B2。", "古いA。"])


class RenderTest(unittest.TestCase):
    def rows(self, *rows):
        return updates.parse_portal(portal(*rows), sites())

    def test_zero_rows(self):
        self.assertEqual(updates.render_block([], sites()), "\n")
        out = updates.replace_block(INDEX_TEXT, "\n")
        self.assertEqual(out, INDEX_TEXT)

    def test_one_row_has_no_details(self):
        b = updates.render_block(self.rows(("2026-12-03", "aa", "追加しました。", "")), sites())
        self.assertIn('<h2 id="g-update">更新情報</h2>', b)
        self.assertIn('<time datetime="2026-12-03">2026年12月3日</time>', b)
        self.assertIn('<a href="https://kken78.github.io/aa/">ページA</a>', b)
        self.assertNotIn("<details", b)

    def test_rest_folded(self):
        b = updates.render_block(self.rows(("2026-11-01", "aa", "古い。", ""),
                                           ("2026-12-03", "aa", "新しい。", "https://kken78.github.io/aa/p.html")), sites())
        top, rest = b.split("<details", 1)
        self.assertIn("新しい。", top)
        self.assertIn('href="https://kken78.github.io/aa/p.html"', top)
        self.assertIn("<summary>これまでの更新を表示</summary>", rest)
        self.assertIn("<li><time datetime=\"2026-11-01\">2026年11月1日</time>", rest)
        self.assertNotIn("open", rest.split(">", 1)[0])

    def test_escape(self):
        b = updates.render_block(self.rows(("2026-12-03", "bb", "「A & B」と\"C\"を追加しました。",
                                            "https://kken78.github.io/bb/?a=1&b=2")), sites())
        self.assertIn("<span>「A &amp; B」と&quot;C&quot;を追加しました。</span>", b)
        self.assertIn('<a href="https://kken78.github.io/bb/?a=1&amp;b=2">ページB &amp; C</a>', b)

    def test_markers_must_be_one_pair(self):
        with self.assertRaises(updates.UpdatesError):
            updates.replace_block("<p>x</p>", "\n")
        with self.assertRaises(updates.UpdatesError):
            updates.replace_block(INDEX_TEXT + INDEX_TEXT, "\n")


class FetchTest(unittest.TestCase):
    def test_from_dir(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "aa"))
            with open(os.path.join(d, "aa", "updates.tsv"), "w", encoding="utf-8") as f:
                f.write(src(("2026-12-03", "追加しました。", "")))
            rows, absent = updates.fetch_all(sites(), d, log=lambda *a: None)
        self.assertEqual([(r["repo"], r["text"]) for r in rows], [("aa", "追加しました。")])
        self.assertEqual(absent, ["bb"])

    def opener(self, table):
        def op(url):
            v = table[url]
            if isinstance(v, Exception):
                raise v
            return v
        return op

    def http_error(self, url, code):
        return urllib.error.HTTPError(url, code, "x", {}, None)

    def test_404_is_zero_rows(self):
        ua, ub = updates.RAW_URL.format(repo="aa"), updates.RAW_URL.format(repo="bb")
        rows, absent = updates.fetch_all(sites(), opener=self.opener({
            ua: src(("2026-12-03", "追加しました。", "")).encode(), ub: self.http_error(ub, 404)}), log=lambda *a: None)
        self.assertEqual(len(rows), 1)
        self.assertEqual(absent, ["bb"])

    def test_other_failures_stop(self):
        ua, ub = updates.RAW_URL.format(repo="aa"), updates.RAW_URL.format(repo="bb")
        ok = src(("2026-12-03", "追加しました。", "")).encode()
        for bad in (self.http_error(ub, 500), urllib.error.URLError("down"), "date\ttext\turl\nx\ty\tz\n".encode(),
                    b"\xff\xfe"):
            with self.assertRaises(updates.UpdatesError):
                updates.fetch_all(sites(), opener=self.opener({ua: ok, ub: bad}), log=lambda *a: None)


class MainTest(unittest.TestCase):
    """main を、試しのフォルダの index.html・updates-sites.tsv・updates.tsv で動かす"""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.saved = (updates.INDEX, updates.SITES_TSV, updates.UPDATES_TSV)
        updates.INDEX = os.path.join(self.d, "index.html")
        updates.SITES_TSV = os.path.join(self.d, "updates-sites.tsv")
        updates.UPDATES_TSV = os.path.join(self.d, "updates.tsv")
        self.write(updates.INDEX, INDEX_TEXT)
        self.write(updates.SITES_TSV, SITES_TEXT)
        self.write(updates.UPDATES_TSV, portal())

    def tearDown(self):
        updates.INDEX, updates.SITES_TSV, updates.UPDATES_TSV = self.saved
        shutil.rmtree(self.d)

    def write(self, p, s):
        with open(p, "w", encoding="utf-8") as f:
            f.write(s)

    def read(self, p):
        with open(p, encoding="utf-8") as f:
            return f.read()

    def run_main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return updates.main(list(args))

    def test_check_and_render(self):
        self.assertEqual(self.run_main("--check"), 0)
        self.write(updates.UPDATES_TSV, portal(("2026-12-03", "aa", "追加しました。", "")))
        self.assertEqual(self.run_main("--check"), 1)
        self.assertEqual(self.run_main(), 0)
        self.assertIn("追加しました。", self.read(updates.INDEX))
        self.assertEqual(self.run_main("--check"), 0)
        self.write(updates.UPDATES_TSV, portal())
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.read(updates.INDEX), INDEX_TEXT)

    def test_check_fails_when_cards_differ(self):
        self.write(updates.INDEX, INDEX_TEXT.replace("<h4>ページA</h4>", "<h4>別の題</h4>"))
        self.assertEqual(self.run_main("--check"), 1)

    def test_fetch_writes_nothing_on_error(self):
        src_dir = os.path.join(self.d, "src")
        os.makedirs(os.path.join(src_dir, "aa"))
        os.makedirs(os.path.join(src_dir, "bb"))
        self.write(os.path.join(src_dir, "aa", "updates.tsv"), src(("2026-12-03", "追加しました。", "")))
        self.write(os.path.join(src_dir, "bb", "updates.tsv"), src(("2026-12-03", "句点なし", "")))
        before = self.read(updates.UPDATES_TSV)
        self.assertEqual(self.run_main("--fetch", "--from", src_dir), 1)
        self.assertEqual(self.read(updates.UPDATES_TSV), before)
        self.write(os.path.join(src_dir, "bb", "updates.tsv"), src(("2026-12-04", "直しました。", "")))
        self.assertEqual(self.run_main("--fetch", "--from", src_dir), 0)
        self.assertEqual(self.read(updates.UPDATES_TSV),
                         portal(("2026-12-04", "bb", "直しました。", ""), ("2026-12-03", "aa", "追加しました。", "")))
        self.assertEqual(self.read(updates.INDEX), INDEX_TEXT)  # --fetch は index.html を変えない

    def test_fetch_fills_blank_dates_and_keeps_them(self):
        src_dir = os.path.join(self.d, "src")
        os.makedirs(os.path.join(src_dir, "aa"))
        self.write(os.path.join(src_dir, "aa", "updates.tsv"), src(("", "追加しました。", "")))
        self.assertEqual(self.run_main("--fetch", "--from", src_dir, "--today", "2026-12-05"), 0)
        want = portal(("2026-12-05", "aa", "追加しました。", ""))
        self.assertEqual(self.read(updates.UPDATES_TSV), want)
        self.assertEqual(self.run_main("--fetch", "--from", src_dir, "--today", "2026-12-08"), 0)
        self.assertEqual(self.read(updates.UPDATES_TSV), want)
        self.assertEqual(self.run_main("--fetch", "--from", src_dir, "--today", "2026/12/08"), 1)

    def test_committed_files(self):
        """コミットしている updates.tsv と index.html の印の間が合っていること（CI の --check と同じ）"""
        updates.INDEX, updates.SITES_TSV, updates.UPDATES_TSV = self.saved
        self.assertEqual(self.run_main("--check"), 0)


if __name__ == "__main__":
    unittest.main()
