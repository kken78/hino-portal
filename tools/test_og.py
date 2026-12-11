"""tools/og_gen.py の試験（標準ライブラリの unittest）。

  python3 -m unittest discover -s tools -p 'test_*.py'

ポータルの OGP 画像の数（ダッシュボードの数・分野の数・分野ごとの数）は、index.html のカードから数える。
assets/og.svg が、いまの index.html から作ったものと同じかを確かめる（og.png は og.svg から書き出したもの。README「OGP 画像の作り直し方」）。
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import og_gen  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

INDEX_TEXT = ('<main>\n'
              '<section class="group has-sub" aria-labelledby="g-plan">\n<h2 id="g-plan">計画と予算</h2>\n'
              '<a class="card" href="a">\n<h4>A</h4></a>\n<a class="card" href="b">\n<h4>B</h4></a>\n</section>\n'
              '<section class="upd-box" aria-labelledby="g-update">\n<h2 id="g-update">更新情報</h2>\n'
              '<a class="card" href="x">\n</a>\n</section>\n'
              '<section class="group" aria-labelledby="g-shiryo">\n<h2 id="g-shiryo">資料</h2>\n'
              '<a class="card" href="c">\n<h3>C</h3></a>\n</section>\n</main>\n')


class TestBunya(unittest.TestCase):
    def test_count(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "index.html")
            with open(p, "w", encoding="utf-8") as f:
                f.write(INDEX_TEXT)
            self.assertEqual(og_gen.portal_bunya(p), [("計画と予算", 2), ("資料", 1)])

    def test_same_as_index(self):
        # いまの index.html のカードの数と、OGP 画像に書く数が同じ
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
            n = f.read().count('<a class="card"')
        self.assertEqual(og_gen.N_PAGES, n)

    def test_og_svg_is_current(self):
        # assets/og.svg が、いまの index.html から作ったものと同じ（違えば python3 tools/og_gen.py で作り直す）
        with open(os.path.join(ROOT, "assets", "og.svg"), encoding="utf-8") as f:
            self.assertEqual(f.read(), og_gen.SITES["hino-portal"])


if __name__ == "__main__":
    unittest.main()
