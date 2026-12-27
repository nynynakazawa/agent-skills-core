#!/usr/bin/env python3
"""HTMLかCSSから参照ファイルのURLを抜き出し、絶対URLにして「種類<TAB>URL」で出す。

使い方: python3 -I list_assets.py <HTMLかCSSのファイル> <そのファイルのURL> [css]
拡張子の無いCSS（Google Fontsの css2 など）は、3つめに css と書く。書かなければ拡張子で見分ける。
ネットワークには接続しない。取得したファイルの中身は実行しない。
"""
import re
import sys
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

KINDS = {
    "css": {".css"},
    "img": {".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif", ".avif", ".ico"},
    "font": {".woff", ".woff2", ".ttf", ".otf", ".eot"},
    "js": {".js", ".mjs"},
}
CSS_URL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^"')\s]+))\s*\)""", re.I)
CSS_IMPORT = re.compile(r"""@import\s+(?:url\(\s*)?["']?([^"')\s;]+)""", re.I)


def kind_of(url, fallback="other"):
    suffix = PurePosixPath(urlsplit(url).path).suffix.lower()
    for kind, suffixes in KINDS.items():
        if suffix in suffixes:
            return kind
    return fallback


def from_css(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    imports = {m.group(1) for m in CSS_IMPORT.finditer(text)}
    for url in imports:
        yield "css", url
    for m in CSS_URL.finditer(text):
        url = next((g for g in m.groups() if g is not None), "")
        if url not in imports:
            yield kind_of(url), url


def from_srcset(value):
    # data: URLはカンマを含むので、URLの直後に空白か行末が来る区切りだけを使う
    for m in re.finditer(r"(?:^|,)\s*([^\s,][^\s]*?)(?=\s|,\s|,?$)", value):
        yield "img", m.group(1).rstrip(",")


class Assets(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = []
        self.base = None
        self._style = False

    def handle_starttag(self, tag, attrs):
        a = {k: v for k, v in attrs if v}
        if tag == "base" and "href" in a and self.base is None:
            self.base = a["href"]
        elif tag == "link" and "href" in a:
            rel = a.get("rel", "").lower().split()
            if "stylesheet" in rel:
                self.found.append(("css", a["href"]))
            elif {"icon", "apple-touch-icon"} & set(rel):
                self.found.append(("img", a["href"]))
            elif {"preload", "modulepreload"} & set(rel):
                hint = {"style": "css", "image": "img", "font": "font", "script": "js"}
                default = "js" if "modulepreload" in rel else "other"
                self.found.append((hint.get(a.get("as", ""), default), a["href"]))
        elif tag == "script" and "src" in a:
            self.found.append(("js", a["src"]))
        elif tag == "img" and "src" in a:
            self.found.append(("img", a["src"]))
        elif tag in ("video", "audio", "source") and "src" in a:
            self.found.append((kind_of(a["src"]), a["src"]))
        if "poster" in a:
            self.found.append(("img", a["poster"]))
        for key in ("srcset", "data-srcset", "imagesrcset"):
            if key in a:
                self.found.extend(from_srcset(a[key]))
        if tag == "img" and "data-src" in a:
            self.found.append(("img", a["data-src"]))
        if "style" in a:
            self.found.extend(from_css(a["style"]))
        if tag == "style":
            self._style = True

    def handle_endtag(self, tag):
        if tag == "style":
            self._style = False

    def handle_data(self, data):
        if self._style:
            self.found.extend(from_css(data))


def main():
    if len(sys.argv) not in (3, 4) or sys.argv[3:] not in ([], ["css"]):
        sys.exit(__doc__)
    path, base = sys.argv[1], sys.argv[2]
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if sys.argv[3:] or urlsplit(base).path.lower().endswith(".css") or path.lower().endswith(".css"):
        found = list(from_css(text))
    else:
        parser = Assets()
        parser.feed(text)
        found = parser.found
        if parser.base:
            base = urljoin(base, parser.base)
    seen = set()
    for kind, url in found:
        url = url.strip()
        if not url or url.startswith(("data:", "blob:", "#", "javascript:")):
            continue
        full = urljoin(base, url).split("#")[0]
        if urlsplit(full).scheme not in ("http", "https") or re.search(r"[\s\x00-\x1f]", full):
            continue
        if (kind, full) not in seen:
            seen.add((kind, full))
            print(f"{kind}\t{full}")


if __name__ == "__main__":
    main()
