#!/usr/bin/env python3
"""ポータルのトップページ（index.html）の「更新情報」の欄を作る（DESIGN.md 2.6）。標準ライブラリだけで動く。

使い方：
  python3 tools/updates.py --fetch [--from <フォルダ>]
      各リポジトリの main の updates.tsv を読み、検査して、hino-portal の updates.tsv に書く。
      読み先は https://raw.githubusercontent.com/kken78/<repo>/main/updates.tsv。
      --from を付けると、<フォルダ>/<repo>/updates.tsv から読む（手元の取り出しで試すとき）。
      ファイルが無い（404）リポジトリは0行として扱い、名前を出す。404 以外の失敗や、形の合わない行があれば、
      何も書かずに終了コード 1 で止まる。
      date が空の行には、hino-portal の updates.tsv に同じ repo・text・url の行があればその行の date を、
      無ければ集めた日（日本時間の今日）を入れる。date が書いてある行は、書いてある日をそのまま使う。
      --today YYYY-MM-DD を付けると、その日を集めた日とする（試験のため）。
  python3 tools/updates.py
      hino-portal の updates.tsv と updates-sites.tsv から、index.html の
      <!-- updates start --> と <!-- updates end --> の間を書き直す。
  python3 tools/updates.py --check
      index.html の印の間が、いまの updates.tsv から作ったものと同じかを確かめる（違えば終了コード 1）。
  python3 tools/updates.py --lint <ファイル> [--repo <リポジトリの名前>]
      各リポジトリの updates.tsv 1つの形だけを確かめる（各リポジトリの CI で使う）。url が始まるべき公開 URL は
      --repo のリポジトリのもの。--repo が無ければ、ファイルのあるフォルダの名前をリポジトリの名前とする。
      index.html・updates-sites.tsv は読まない。

--lint のほかは、updates-sites.tsv の題と URL が index.html のカードの題と URL と同じかを確かめる。

各リポジトリの updates.tsv（リポジトリの直下。UTF-8、タブ区切り）：
  見出し行  date<TAB>text<TAB>url
  date  YYYY-MM-DD（main に入った日）か空。空なら、hino-portal が集めた日を入れる（DESIGN.md 2.6）
  text  画面に出す文。句点「。」で終わる。タブ・改行・「<」「>」を含まない
  url   空でよい（空ならそのページの入口）。リポジトリの中の別のページを指すときだけ、そのページの URL を書く。
        そのリポジトリの公開 URL（updates-sites.tsv の url）で始まること
hino-portal の updates.tsv：見出し行 date<TAB>repo<TAB>text<TAB>url（url は各リポジトリに書いたまま）。date は空にしない。
空の行は読み飛ばす。行の終わりの CRLF は LF と同じに扱う。

並び：date の新しい順。同じ日は updates-sites.tsv の順。同じページの同じ日は、ファイルの中の順。
表示：いちばん新しい1件を見出しの横に出し、残りは「これまでの更新を表示」（<details>）の中に置く。
0行のときは、印の間を空にする（欄を出さない）。

終了コード：0 は問題なし、1 は問題あり（検査に通らない、読めない、--check で違いがある）。
"""
import argparse
import datetime
import html
import os
import re
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
INDEX = os.path.join(REPO_ROOT, "index.html")
SITES_TSV = os.path.join(REPO_ROOT, "updates-sites.tsv")
UPDATES_TSV = os.path.join(REPO_ROOT, "updates.tsv")

RAW_URL = "https://raw.githubusercontent.com/kken78/{repo}/main/updates.tsv"
PUBLIC_URL = "https://kken78.github.io/{repo}/"
USER_AGENT = "hino-portal-updates (+https://github.com/kken78/hino-portal)"

SITES_HEAD = ["repo", "title", "url"]
SOURCE_HEAD = ["date", "text", "url"]
PORTAL_HEAD = ["date", "repo", "text", "url"]

START = "<!-- updates start -->"
END = "<!-- updates end -->"
MARK_RE = re.compile(re.escape(START) + r"(.*?)" + re.escape(END), re.S)

JST = datetime.timezone(datetime.timedelta(hours=9))

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
REPO_RE = re.compile(r"[A-Za-z0-9_.-]+")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
URL_BAD_RE = re.compile(r"[\s\"'<>`\\]")
# カード：<a class="card" href="…" …> の次の h3・h4 が題
CARD_RE = re.compile(r'<a class="card" href="([^"]+)"[^>]*>\s*<h([34])>(.*?)</h\2>', re.S)


class UpdatesError(Exception):
    """検査に通らない、読めないとき（終了コード 1）"""


# ---------------------------------------------------------------- TSV

def split_tsv(text, head, where):
    """TSV の字を、見出し行を確かめて行の一覧にする。返すもの：[(行の番号, [欄…]), …]"""
    if text.startswith("﻿"):
        raise UpdatesError(f"{where}：先頭に BOM があります。BOM の無い UTF-8 で保存してください")
    lines = text.split("\n")
    lines = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]
    if not lines or lines[0] != "\t".join(head):
        got = lines[0] if lines else ""
        raise UpdatesError(f"{where}：1行目は見出し行「{'<TAB>'.join(head)}」にしてください（いまは「{got.replace(chr(9), '<TAB>')}」）")
    rows = []
    for i, ln in enumerate(lines[1:], start=2):
        if ln == "":
            continue
        cells = ln.split("\t")
        if len(cells) != len(head):
            raise UpdatesError(f"{where} {i}行目：欄の数が {len(cells)} です（{len(head)} にしてください）")
        rows.append((i, cells))
    return rows


def decode(data, where):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise UpdatesError(f"{where}：UTF-8 で読めません")


def read_file(path):
    with open(path, "rb") as f:
        return decode(f.read(), os.path.relpath(path, REPO_ROOT) if path.startswith(REPO_ROOT) else path)


# ---------------------------------------------------------------- 一覧（updates-sites.tsv）

def parse_sites(text, where="updates-sites.tsv"):
    """返すもの：[{"repo", "title", "url"}, …]（ファイルの順）"""
    sites, seen = [], set()
    for i, (repo, title, url) in split_tsv(text, SITES_HEAD, where):
        at = f"{where} {i}行目"
        if not REPO_RE.fullmatch(repo):
            raise UpdatesError(f"{at}：repo「{repo}」がリポジトリの名前の形ではありません")
        if repo in seen:
            raise UpdatesError(f"{at}：repo「{repo}」が2回あります")
        seen.add(repo)
        if not title or title != title.strip() or CTRL_RE.search(title) or "<" in title or ">" in title:
            raise UpdatesError(f"{at}：title「{title}」が空か、前後の空白・「<」「>」を含んでいます")
        if url != PUBLIC_URL.format(repo=repo):
            raise UpdatesError(f"{at}：url は {PUBLIC_URL.format(repo=repo)} にしてください（いまは「{url}」）")
        sites.append({"repo": repo, "title": title, "url": url})
    if not sites:
        raise UpdatesError(f"{where}：行がありません")
    return sites


def cards_of(index_text):
    """index.html のカードの [(題, URL), …]（ページの順）"""
    return [(html.unescape(t.strip()), html.unescape(u)) for u, _, t in CARD_RE.findall(index_text)]


def check_sites_against_cards(sites, index_text):
    """updates-sites.tsv の題と URL が、index.html のカードの題と URL と同じかを確かめる"""
    cards = cards_of(index_text)
    if not cards:
        raise UpdatesError("index.html にカード（<a class=\"card\" href=\"…\"> と h3・h4 の題）が見つかりません")
    have = {(s["title"], s["url"]) for s in sites}
    want = set(cards)
    problems = []
    for t, u in cards:
        if (t, u) not in have:
            problems.append(f"カード「{t}」（{u}）が updates-sites.tsv にありません（題か URL が違います）")
    for s in sites:
        if (s["title"], s["url"]) not in want:
            problems.append(f"updates-sites.tsv の「{s['title']}」（{s['url']}）に当たるカードが index.html にありません")
    if problems:
        raise UpdatesError("updates-sites.tsv と index.html のカードが合いません：\n  - " + "\n  - ".join(problems))


# ---------------------------------------------------------------- 1行の検査

def check_date(date, at):
    if not DATE_RE.fullmatch(date):
        raise UpdatesError(f"{at}：date「{date}」は YYYY-MM-DD の形にしてください")
    try:
        datetime.date.fromisoformat(date)
    except ValueError:
        raise UpdatesError(f"{at}：date「{date}」は無い日です")


def check_row(date, text, url, site, at, blank_date=False):
    """1行を確かめる。blank_date が真なら、date が空でもよい（各リポジトリの updates.tsv）"""
    if not (blank_date and date == ""):
        check_date(date, at)
    if not text:
        raise UpdatesError(f"{at}：text が空です")
    if text != text.strip():
        raise UpdatesError(f"{at}：text の前後に空白があります")
    if CTRL_RE.search(text):
        raise UpdatesError(f"{at}：text に制御文字（タブ・改行など）があります")
    if "<" in text or ">" in text:
        raise UpdatesError(f"{at}：text に「<」か「>」があります（HTML のタグは書けません）")
    if not text.endswith("。"):
        raise UpdatesError(f"{at}：text は句点「。」で終わる文にしてください")
    if url:
        if URL_BAD_RE.search(url) or CTRL_RE.search(url):
            raise UpdatesError(f"{at}：url に空白や引用符などがあります")
        if not url.startswith(site["url"]):
            raise UpdatesError(f"{at}：url は {site['url']} で始まる URL にしてください（空ならページの入口）")


def parse_source(text, site, where):
    """各リポジトリの updates.tsv。返すもの：[{"date", "repo", "text", "url"}, …]（ファイルの順）"""
    rows = []
    for i, (date, t, url) in split_tsv(text, SOURCE_HEAD, where):
        check_row(date, t, url, site, f"{where} {i}行目", blank_date=True)
        rows.append({"date": date, "repo": site["repo"], "text": t, "url": url})
    return rows


def parse_portal(text, sites, where="updates.tsv"):
    """hino-portal の updates.tsv。返すもの：[{"date", "repo", "text", "url"}, …]（ファイルの順）"""
    by_repo = {s["repo"]: s for s in sites}
    rows = []
    for i, (date, repo, t, url) in split_tsv(text, PORTAL_HEAD, where):
        at = f"{where} {i}行目"
        if repo not in by_repo:
            raise UpdatesError(f"{at}：repo「{repo}」が updates-sites.tsv にありません")
        check_row(date, t, url, by_repo[repo], at)
        rows.append({"date": date, "repo": repo, "text": t, "url": url})
    return rows


# ---------------------------------------------------------------- 空の date

def today_jst():
    return datetime.datetime.now(JST).date().isoformat()


def fill_dates(rows, previous, today):
    """date が空の行に日付を入れる（ファイルの順は変えない）。
    previous（hino-portal の updates.tsv のいまの行）に同じ repo・text・url の行があればその date、
    無ければ today。date が書いてある行はそのまま。返すもの：新しい行の一覧"""
    known = {}
    for r in previous:
        known.setdefault((r["repo"], r["text"], r["url"]), r["date"])
    out = []
    for r in rows:
        if r["date"] == "":
            r = dict(r, date=known.get((r["repo"], r["text"], r["url"]), today))
        out.append(r)
    return out


# ---------------------------------------------------------------- 並びと書き出し

def sort_rows(rows, sites):
    """date の新しい順、同じ日は updates-sites.tsv の順、同じページの同じ日は元の順（安定な並べ替え）"""
    order = {s["repo"]: i for i, s in enumerate(sites)}
    rows = sorted(rows, key=lambda r: order[r["repo"]])
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def portal_tsv(rows):
    out = ["\t".join(PORTAL_HEAD)]
    out += ["\t".join(r[k] for k in PORTAL_HEAD) for r in rows]
    return "\n".join(out) + "\n"


def jp_date(iso):
    d = datetime.date.fromisoformat(iso)
    return f"{d.year}年{d.month}月{d.day}日"


def _parts(r, by_repo):
    s = by_repo[r["repo"]]
    e = lambda x: html.escape(x, quote=True)  # noqa: E731
    return (f'<time datetime="{e(r["date"])}">{e(jp_date(r["date"]))}</time>',
            f'<a href="{e(r["url"] or s["url"])}">{e(s["title"])}</a>',
            f'<span>{e(r["text"])}</span>')


def render_block(rows, sites):
    """印の間に入れる HTML（前後の改行を含む）。0行なら改行1つ"""
    if not rows:
        return "\n"
    by_repo = {s["repo"]: s for s in sites}
    rows = sort_rows(rows, sites)
    L = ['<section class="upd-box" aria-labelledby="g-update">', '<div class="upd-top">',
         '<h2 id="g-update">更新情報</h2>']
    L += list(_parts(rows[0], by_repo))
    L.append("</div>")
    if len(rows) > 1:
        L.append('<details class="upd-more"><summary>これまでの更新を表示</summary>')
        L.append('<ul class="upd">')
        L += ["<li>" + "".join(_parts(r, by_repo)) + "</li>" for r in rows[1:]]
        L.append("</ul>")
        L.append("</details>")
    L.append("</section>")
    return "\n" + "\n".join(L) + "\n"


def replace_block(index_text, block):
    found = MARK_RE.findall(index_text)
    if len(found) != 1:
        raise UpdatesError(f"index.html に {START} と {END} の組がちょうど1つありません（{len(found)} 組）")
    return MARK_RE.sub(lambda m: START + block + END, index_text)


def current_block(index_text):
    found = MARK_RE.findall(index_text)
    if len(found) != 1:
        raise UpdatesError(f"index.html に {START} と {END} の組がちょうど1つありません（{len(found)} 組）")
    return found[0]


# ---------------------------------------------------------------- 各リポジトリから読む

def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def fetch_all(sites, from_dir=None, opener=http_get, log=print, previous=(), today=None):
    """各リポジトリの updates.tsv を読んで検査する。返すもの：(並べた行, ファイルの無いリポジトリの一覧)。
    date が空の行には、previous（hino-portal の updates.tsv のいまの行）の date か today を入れる（fill_dates）。
    today が無ければ日本時間の今日。
    404 以外の失敗と形の合わない行は UpdatesError（すべて読んでから、問題をまとめて出す）"""
    rows, absent, problems = [], [], []
    for s in sites:
        repo = s["repo"]
        if from_dir:
            path = os.path.join(from_dir, repo, "updates.tsv")
            where = path
            if not os.path.isfile(path):
                absent.append(repo)
                continue
            with open(path, "rb") as f:
                data = f.read()
        else:
            where = RAW_URL.format(repo=repo)
            try:
                data = opener(where)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    absent.append(repo)
                    continue
                problems.append(f"{repo}：{where} を読めません（HTTP {e.code}）")
                continue
            except (urllib.error.URLError, OSError) as e:
                problems.append(f"{repo}：{where} を読めません（{getattr(e, 'reason', e)}）")
                continue
        try:
            got = parse_source(decode(data, where), s, f"{repo} の updates.tsv")
        except UpdatesError as e:
            problems.append(str(e))
            continue
        log(f"  {repo}：{len(got)} 行")
        rows += got
    if problems:
        raise UpdatesError("各リポジトリの updates.tsv に問題があります（何も書いていません）：\n  - " + "\n  - ".join(problems))
    rows = fill_dates(rows, previous, today or today_jst())
    return sort_rows(rows, sites), absent


# ---------------------------------------------------------------- 1つのファイルの形（--lint）

def lint_file(path, repo=None):
    """各リポジトリの updates.tsv 1つの形を確かめる。返すもの：行の数"""
    repo = repo or os.path.basename(os.path.dirname(os.path.abspath(path)))
    if not REPO_RE.fullmatch(repo):
        raise UpdatesError(f"リポジトリの名前「{repo}」が名前の形ではありません（--repo で指定してください）")
    site = {"repo": repo, "title": repo, "url": PUBLIC_URL.format(repo=repo)}
    with open(path, "rb") as f:
        data = f.read()
    return len(parse_source(decode(data, path), site, path))


# ---------------------------------------------------------------- main

def load_sites_checked(index_text):
    sites = parse_sites(read_file(SITES_TSV))
    check_sites_against_cards(sites, index_text)
    return sites


def main(argv=None):
    ap = argparse.ArgumentParser(description="トップページの「更新情報」の欄を作る（DESIGN.md 2.6）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--fetch", action="store_true", help="各リポジトリの updates.tsv を読んで、hino-portal の updates.tsv に書く")
    g.add_argument("--check", action="store_true", help="index.html の印の間が、いまの updates.tsv から作ったものと同じかを確かめる")
    g.add_argument("--lint", metavar="ファイル", help="各リポジトリの updates.tsv 1つの形だけを確かめる")
    ap.add_argument("--from", dest="from_dir", help="--fetch で、<フォルダ>/<repo>/updates.tsv から読む（手元の取り出しで試すとき）")
    ap.add_argument("--today", help="--fetch で、date が空の行に入れる集めた日（YYYY-MM-DD。既定は日本時間の今日。試験のため）")
    ap.add_argument("--repo", help="--lint で、url が始まるべき公開 URL のリポジトリの名前（既定はファイルのあるフォルダの名前）")
    args = ap.parse_args(argv)
    if args.from_dir and not args.fetch:
        ap.error("--from は --fetch と一緒に使います")
    if args.today and not args.fetch:
        ap.error("--today は --fetch と一緒に使います")
    if args.repo and not args.lint:
        ap.error("--repo は --lint と一緒に使います")
    try:
        if args.lint:
            n = lint_file(args.lint, args.repo)
            print(f"{args.lint} の形は合っています（{n} 行）")
            return 0
        if args.today:
            check_date(args.today, "--today")
        index_text = read_file(INDEX)
        sites = load_sites_checked(index_text)
        if args.fetch:
            old = read_file(UPDATES_TSV) if os.path.exists(UPDATES_TSV) else None
            previous = parse_portal(old, sites) if old is not None else []
            rows, absent = fetch_all(sites, args.from_dir, previous=previous, today=args.today)
            if absent:
                print(f"  updates.tsv の無いリポジトリ（0行として扱う）：{'、'.join(absent)}")
            new = portal_tsv(rows)
            if new == old:
                print(f"updates.tsv は変わりません（{len(rows)} 行）")
            else:
                with open(UPDATES_TSV, "w", encoding="utf-8", newline="\n") as f:
                    f.write(new)
                print(f"updates.tsv を書きました（{len(rows)} 行）")
            return 0
        rows = parse_portal(read_file(UPDATES_TSV), sites)
        block = render_block(rows, sites)
        if args.check:
            if current_block(index_text) != block:
                print("index.html の更新情報の欄が、updates.tsv から作ったものと違います。"
                      "python3 tools/updates.py を実行してコミットしてください。", file=sys.stderr)
                return 1
            print(f"index.html の更新情報の欄は updates.tsv（{len(rows)} 行）と同じです")
            return 0
        new_index = replace_block(index_text, block)
        if new_index == index_text:
            print(f"index.html は変わりません（{len(rows)} 行）")
        else:
            with open(INDEX, "w", encoding="utf-8", newline="\n") as f:
                f.write(new_index)
            print(f"index.html の更新情報の欄を書き直しました（{len(rows)} 行）")
        return 0
    except (UpdatesError, OSError) as e:
        print(f"止めました：{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
