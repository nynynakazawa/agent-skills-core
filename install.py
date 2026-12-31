#!/usr/bin/env python3
"""skillを、manifest.jsonの分類のとおりに全導入先へ入れる。

  python3 install.py fetch                 submoduleを固定した版で取る
  python3 install.py verify                manifest、版、ライセンス、SKILL.mdを検査する
  python3 install.py status                導入先ごとの状態を出す
  python3 install.py diff                  導入先ごとの差分を出す（「要確認」は編集された箇所も出す）
  python3 install.py backup <保存先>       applyが見る導入先を丸ごと保存し、元と照合する
  python3 install.py compare <保存先>      その保存と今の導入先を比べる
  python3 install.py apply --dry-run       変更の予定だけを出す
  python3 install.py apply                 適用する（置き換えた物は退避する）
  python3 install.py restore <退避ID>      そのapplyの前に戻す
  python3 install.py build <出力先>        submodule無しで使える配布用フォルダを作る
  python3 install.py tree                  分類ツリーを出す（--write でREADME.mdとINDEX.mdに書く）
  python3 install.py rules                 CLAUDE.mdとAGENTS.mdに、skill-routerを読む指示を足す（--dry-run、--remove）
  python3 install.py connect               依頼に合うskillを自動で渡すhookと、道具のMCPサーバーをつなぐ（--dry-run、--remove）

共通の絞り込み: --category writing/japanese  --skill NAME  --target ID  --with NAME  --without NAME
非公開のskill集（オーバーレイ）があれば一緒に入れる: --overlay <フォルダ>、または --overlay none
標準ライブラリだけで動く（Python 3.8以上）。

終了コード: 0=済んだ、1=差分や問題がある、2=エラーで止まった、3=一部だけ済み、触っていない物が残っている
"""
import argparse
import datetime
import difflib
import errno
import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import types
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import connect  # noqa: E402

ROOT = Path(__file__).resolve().parent
MARKER = ".skill-source.json"
MANAGED_BY = "writing-design-skills"  # 改名前の名前。導入済みの印と退避先に使っているので変えない
IGNORE = {".git", ".DS_Store", "__pycache__"}
TREE = ("<!-- tree:begin -->", "<!-- tree:end -->")
RULES = ("<!-- skills:begin -->", "<!-- skills:end -->")


class Fail(Exception):
    pass


# ---------------------------------------------------------------- 読み込みと描画

def find_overlay(choice):
    """非公開のskill集の場所。指定、環境変数、配布物の中、隣のフォルダの順に探す。無ければNone。"""
    choice = choice or os.environ.get("SKILLS_OVERLAY")
    if choice == "none":
        return None
    if choice:
        if not (Path(expand(choice)) / "manifest.json").is_file():
            raise Fail(f"オーバーレイにmanifest.jsonが無い: {choice}")
        return Path(expand(choice)).resolve()
    for p in (ROOT / "overlay", ROOT.with_name(ROOT.name + "-private")):
        if (p / "manifest.json").is_file():
            return p
    return None


def load_manifest(overlay=None):
    """公開分と非公開分のmanifestを1つにする。skillごとに、どちらの物かを _root に持つ。"""
    with open(ROOT / "manifest.json", encoding="utf-8") as f:
        m = json.load(f)
    for s in m["skills"]:
        s["_root"] = str(ROOT)
    m["_roots"] = [str(ROOT)]
    if overlay is None:
        return m
    with open(overlay / "manifest.json", encoding="utf-8") as f:
        extra = json.load(f)
    m["_roots"].append(str(overlay))
    taken = {s["name"] for s in m["skills"]}
    for s in extra["skills"]:
        if s["name"] in taken:
            raise Fail(f"オーバーレイと公開分で名前が重なっている: {s['name']}")
        m["skills"].append(dict(s, _root=str(overlay)))
    for c, label in extra["categories"].items():
        m["categories"].setdefault(c, label)
    for key in ("retired", "routes", "rules"):
        m[key] = m.get(key, []) + extra.get(key, [])
    return m


def read_tree(base):
    """フォルダを {相対パス: (中身, 実行可否)} にする。リンクは外へ出ないものだけ中身で読む。"""
    base = Path(base)
    files = {}
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE)
        for name in list(dirnames):
            if (Path(dirpath) / name).is_symlink():
                raise Fail(f"フォルダへのリンクは扱わない: {Path(dirpath) / name}")
        for name in sorted(filenames):
            if name in IGNORE:
                continue
            p = Path(dirpath) / name
            if p.is_symlink() and base.resolve() not in p.resolve().parents:
                raise Fail(f"skillの外を指すリンクがある: {p}")
            files[p.relative_to(base).as_posix()] = (p.read_bytes(), os.access(p, os.X_OK))
    return files


def digest(files, modes=True):
    """modes=Falseは棚卸しの記録との照合用。転送で実行可否が変わっても同じ値になる。"""
    h = hashlib.sha256()
    for rel in sorted(files):
        if rel == MARKER:
            continue
        data, executable = files[rel]
        h.update(f"{rel}\0{int(executable and modes)}\0{len(data)}\0".encode())
        h.update(data)
    return h.hexdigest()


def transform(files, rule, name):
    rel = rule["file"]
    if rel not in files:
        raise Fail(f"{name}: 書き換え対象が無い: {rel}")
    data, executable = files[rel]
    text = data.decode("utf-8")
    if rule["type"] == "replace":
        found = text.count(rule["old"])
        if found != rule["count"]:
            raise Fail(f"{name}: {rel} の置換箇所が{found}件（想定{rule['count']}件）。大元の変更を確認する")
        text = text.replace(rule["old"], rule["new"])
    elif rule["type"] == "strip-frontmatter-key":
        m = re.match(r"---\n(.*?\n)---\n", text, re.S)
        if not m:
            raise Fail(f"{name}: {rel} にfrontmatterが無い")
        head = re.sub(rf"^{re.escape(rule['key'])}:.*\n(?:[ \t]+.*\n|\n)*", "", m.group(1), flags=re.M)
        if head == m.group(1):
            raise Fail(f"{name}: {rel} に {rule['key']} が無い。大元の変更を確認する")
        text = "---\n" + head + "---\n" + text[m.end():]
    else:
        raise Fail(f"{name}: 知らない書き換え: {rule['type']}")
    files[rel] = (text.encode("utf-8"), executable)


def upstreams(skill):
    """このskillが使う大元のすべて。(submoduleの場所, 記録) を、本体、束ねた物の順に並べる。"""
    own = [(skill["submodule"], skill["upstream"])] if skill["origin"] == "upstream" else []
    return own + [(b["submodule"], b["upstream"]) for b in skill.get("bundled_upstreams", [])]


def bundle(files, skill, root):
    """リポジトリの別の場所にあるファイルを、skillの中に束ねる。"""
    for dest, src in skill.get("bundle", {}).items():
        if (root / src).is_file():
            files[dest] = ((root / src).read_bytes(), False)
            continue
        if not (root / src).is_dir():
            raise Fail(f"{skill['name']}: 束ねる物が無い: {src}。先に python3 install.py fetch を実行する")
        for rel, (data, executable) in read_tree(root / src).items():
            # SKILL.mdのまま入れると、下のフォルダまで探すエージェントが別のskillとして一覧に出す
            folder, _, name = rel.rpartition("/")
            if name.endswith(".md"):
                data = re.sub(rb"(\]\([^)\s]*)\bSKILL\.md", rb"\1GUIDE.md", data)
            name = "GUIDE.md" if name == "SKILL.md" else name
            files["/".join(x for x in (dest, folder, name) if x)] = (data, executable)


def between(text, marks, body):
    """印の間を差し替える。印が無ければNone。"""
    i, j = text.find(marks[0]), text.find(marks[1])
    return text[:i + len(marks[0])] + "\n" + body.strip("\n") + "\n" + text[j:] if 0 <= i < j else None


def source_files(skill, variant):
    root = Path(skill["_root"])
    has_variant = variant in skill.get("variants", {})
    if (root / "dist").is_dir():
        dist = root / "dist" / (f"{skill['name']}@{variant}" if has_variant else skill["name"])
        if not dist.is_dir():
            raise Fail(f"{skill['name']}: 配布物に含まれていない")
        files = read_tree(dist)
        marker = json.loads(files[MARKER][0])
        if marker["digest"] != digest(files):
            raise Fail(f"{skill['name']}: 配布物の中身がハッシュと合わない")
        return files, marker
    source = root / (skill["variants"][variant] if has_variant else skill["path"])
    if not (source / "SKILL.md").is_file():
        extra = f" --with {skill['name']}" if skill["status"] == "optional" else ""
        raise Fail(f"{skill['name']}: 本体が無い。先に python3 install.py fetch{extra} を実行する")
    files = read_tree(source)
    if "include" in skill:
        files = {k: v for k, v in files.items() if k in skill["include"]}
        missing = set(skill["include"]) - set(files)
        if missing:
            raise Fail(f"{skill['name']}: includeのファイルが無い: {sorted(missing)}")
    for pattern in skill.get("exclude", []):
        kept = {k: v for k, v in files.items() if not k.startswith(pattern)}
        if len(kept) == len(files):
            raise Fail(f"{skill['name']}: excludeに当たるファイルが無い: {pattern}")
        files = kept
    bundle(files, skill, root)
    for info in [skill.get("published", {}), *(u for _, u in upstreams(skill))]:
        for rel, src in info.get("license_files", {}).items():
            files[rel] = ((root / src).read_bytes(), False)
    for rule in skill.get("transforms", []):
        transform(files, rule, skill["name"])
    marker = {"managed_by": MANAGED_BY, "name": skill["name"], "origin": skill["origin"]}
    if skill["origin"] == "upstream":
        marker["upstream"] = {k: skill["upstream"][k] for k in ("repo", "ref", "commit", "license")}
        marker["modified"] = bool(skill.get("transforms") or skill.get("exclude"))
    elif "published" in skill:
        marker["published"] = {k: skill["published"][k] for k in ("repo", "path", "commit", "license")}
        marker["modified"] = True
    if skill.get("bundled_upstreams"):
        marker["bundled"] = [{k: b["upstream"][k] for k in ("repo", "ref", "commit", "license")} for b in skill["bundled_upstreams"]]
    return files, marker


def render(skill, variant, manifest):
    """導入する中身を作る。distがあればそれを使い、無ければリポジトリとsubmoduleから作る。"""
    files, marker = source_files(skill, variant)
    if skill.get("tree"):
        text = between(files["SKILL.md"][0].decode("utf-8"), TREE, router_tree(manifest))
        if text is None:
            raise Fail(f"{skill['name']}: ツリーを入れる印が無い")
        files["SKILL.md"] = (text.encode("utf-8"), False)
    marker = {**{k: v for k, v in marker.items() if k != "digest"}, "digest": digest(files)}
    files[MARKER] = ((json.dumps(marker, ensure_ascii=False, indent=2) + "\n").encode(), False)
    return files


# ---------------------------------------------------------------- 分類ツリー

def branches(manifest, skills):
    """分類の順に (深さ, カテゴリ, 名前, その直下のskill) を返す。skillの無い枝は出さない。"""
    used = {s["category"] for s in skills}
    for c, label in manifest["categories"].items():
        if any(u == c or u.startswith(c + "/") for u in used):
            yield c.count("/"), c, label, [s for s in skills if s["category"] == c]


def guide(manifest, names):
    """重ねる順番と、食い違ったときの決まり。入れていないskillが出てくる行は省く。"""
    out = ["", "### 重ねる順番", "", "| 作業 | 読む順 |", "|---|---|"]
    out += [f"| {r['task']} | {' → '.join('`' + n + '`' for n in r['skills'])}{'。' + r['note'] if r.get('note') else ''} |"
            for r in manifest["routes"] if set(r["skills"]) <= names]
    out += ["", "### 食い違ったとき", "", "ユーザーの指示、プロジェクトの規則、下の決まり、各skillの本文の順に従う。", ""]
    out += [f"- {r['rule']}" for r in manifest["rules"] if set(r["skills"]) <= names]
    return out


def router_tree(manifest):
    skills = [s for s in manifest["skills"] if s["name"] in manifest["_installed"]]
    out = []
    for depth, c, label, here in branches(manifest, skills):
        out.append(f"{'  ' * depth}- **{c.split('/')[-1]}** {label}")
        out += [f"{'  ' * (depth + 1)}- `{s['name']}`：{s['when']}" for s in here]
    return "\n".join(out + guide(manifest, {s["name"] for s in skills}))


def drawn_tree(manifest):
    """READMEに載せる、罫線つきのツリー。"""
    children = {}
    for depth, c, label, here in branches(manifest, manifest["skills"]):
        children.setdefault(c.rpartition("/")[0], []).append((c.split("/")[-1] + "/", label, c))
        for s in here:
            source = "、".join(re.sub(r"^https://(?:gist\.)?github\.com/", "", u["repo"]) if "gist." not in u["repo"] else "k16shikano氏のGist"
                              for _, u in upstreams(s))
            kind = ("自作" if s["origin"] == "self" else "大元 " + source) + (f"（{source} を束ねる）" if s["origin"] == "self" and source else "")
            children.setdefault(c, []).append((s["name"], kind + ("（任意導入）" if s["status"] == "optional" else ""), None))
    lines = []

    def draw(key, indent):
        items = children.get(key, [])
        for i, (name, note, sub) in enumerate(items):
            last = i == len(items) - 1
            head = "" if key == "" else indent + ("└─ " if last else "├─ ")
            lines.append(f"{head}{name}".ljust(44) + note)
            if sub:
                draw(sub, "" if key == "" else indent + ("   " if last else "│  "))
    draw("", "")
    return "```text\n" + "\n".join(lines) + "\n```"


def index_page(manifest, names=None):
    """names は、案内に出してよいskill。片方のリポジトリだけの索引でも、もう片方の名前を含む行を落とさないために渡す。"""
    out = ["# 分類の索引", "", "`python3 install.py tree --write` が `manifest.json` から作る。直接書き換えない。", ""]
    for depth, c, label, here in branches(manifest, manifest["skills"]):
        if depth == 0:
            out += [f"## {c}（{label}）", ""]
        for s in here:
            def source(u):
                return f"[{re.sub(r'^https://(?:gist[.])?github[.]com/', '', u['repo'])}]({u['repo']})（{u['license']}）"
            made = "本文は自作" if s["origin"] == "self" else "大元は " + source(s["upstream"])
            packed = "、".join(source(b["upstream"]) for b in s.get("bundled_upstreams", []))
            opt = "。任意導入" if s["status"] == "optional" else ""
            out += [f"### {s['name']}", "", f"分類: `{c}`（{label}）。{made}{'。束ねた外部資料は ' + packed if packed else ''}{opt}", "", f"- 使う場面: {s['when']}", f"- 役割: {s['role']}", ""]
    names = names or {s["name"] for s in manifest["skills"]}
    out += ["## 組み合わせ方"] + guide(manifest, names)
    out += ["", "## 外した名前", "", "| 名前 | 代わり | 理由と、引き継がない機能 |", "|---|---|---|"]
    out += [f"| `{r['name']}` | `{r['replaced_by']}` | {r['reason']} |" for r in manifest["retired"]]
    return "\n".join(out) + "\n"


def pages(manifest, root):
    """manifestから作るファイル。{場所: 中身}"""
    readme = root / "README.md"
    text = between(readme.read_text(encoding="utf-8"), TREE, drawn_tree(manifest))
    if text is None:
        raise Fail(f"ツリーを入れる印が無い: {readme}")
    return {readme: text, root / "INDEX.md": index_page(manifest)}


def one_root(manifest, root):
    """片方のリポジトリの分だけにしたmanifest。非公開分の名前、使う場面、決まりを、公開側に書かないため。"""
    if len(manifest["_roots"]) == 1:
        return manifest
    if str(root) == str(ROOT):  # 絞り込むのではなく、公開分だけを読み直す。項目が増えても漏れない
        return dict(load_manifest(), _installed=manifest["_installed"])
    return dict(manifest, skills=[s for s in manifest["skills"] if s["_root"] == str(root)])


def cmd_tree(manifest, args):
    if not args.write:
        print(router_tree(manifest))
        return 0
    for path, text in pages(load_manifest(), ROOT).items():
        path.write_text(text, encoding="utf-8")
        print(f"書いた: {path}")
    for root in map(Path, manifest["_roots"][1:]):
        m = one_root(manifest, root)
        path = root / "INDEX.md"
        extra = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        path.write_text(index_page(dict(m, routes=extra.get("routes", []), rules=extra.get("rules", []), retired=extra.get("retired", [])),
                                   {s["name"] for s in manifest["skills"]}), encoding="utf-8")
        print(f"書いた: {path}")
    return 0


def write_tree(files, dest):
    for rel, (data, executable) in files.items():
        p = Path(dest) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(0o755 if executable else 0o644)


# ---------------------------------------------------------------- 選択と導入先

def in_category(category, wanted):
    return any(category == w or category.startswith(w.rstrip("/") + "/") for w in wanted)


def installed(manifest, args):
    """この環境に入る（入っている）skillの名前。ルーターのツリーはこれで作る。

    一部だけを入れるときは、入れる物と、もう実体がある物だけにする。無い物を案内しないため。
    """
    names = {s["name"] for s in manifest["skills"]
             if (s["status"] == "default" or s["name"] in args.with_) and s["name"] not in args.without and has_command(s)}
    if args.command not in ("apply", "status", "diff", "connect") or not (args.skill or args.category):
        return names
    chosen = {s["name"] for s in select(manifest, args)[0]}
    return {n for n in names if n in chosen or (hub_path(manifest) / n / "SKILL.md").is_file()}


def has_command(skill):
    """requiresのコマンドが無い端末では、そのskillは役に立たないので入れない。"""
    c = skill.get("requires")
    return not c or bool(shutil.which(c)) or os.access(expand(f"~/.local/bin/{c}"), os.X_OK)


def select(manifest, args):
    names = {s["name"] for s in manifest["skills"]} | {r["name"] for r in manifest["retired"]}
    for n in args.skill + args.with_ + args.without:
        if n not in names:
            raise Fail(f"manifestに無いskill: {n}")
    for c in args.category:
        if c.rstrip("/") not in manifest["categories"]:
            raise Fail(f"manifestに無いカテゴリ: {c}")
    chosen = [s for s in manifest["skills"]
              if (s["status"] == "default" or s["name"] in args.with_) and s["name"] not in args.without
              and (not args.category or in_category(s["category"], args.category))
              and (not args.skill or s["name"] in args.skill)]
    retired = [r for r in manifest["retired"]
               if not (r.get("unless_with") and r["name"] in args.with_)
               and not args.category and (not args.skill or r["name"] in args.skill)]
    listed = {r["name"] for r in retired}
    retired += [dict(name=n, replaced_by="なし", reason="--without で、使わないと指定した")
                for n in dict.fromkeys(args.without) if n not in listed and not args.category and (not args.skill or n in args.skill)]
    return chosen, retired


def expand(path):
    home = os.path.normpath(os.environ["HOME"])
    return home + path[1:] if path.startswith("~") else path


def targets(manifest, args):
    """実在する導入先を並べる。別の導入先へのリンクになっているものは1回だけ扱う。"""
    ids = {t["id"] for t in manifest["targets"]}
    for t in args.target:
        if t not in ids:
            raise Fail(f"manifestに無い導入先: {t}（{', '.join(sorted(ids))}）")
    out, seen = [], {}
    for t in manifest["targets"]:
        pattern = expand(t["path"])
        paths = sorted(glob.glob(pattern)) if "*" in pattern else [pattern]
        for p in paths:
            path = Path(p)
            if not path.is_dir() and not t["create"]:
                continue
            real = os.path.realpath(p)
            if real in seen:
                out.append(dict(t, path=path, alias_of=seen[real]))
                continue
            seen[real] = p
            out.append(dict(t, path=path, alias_of=None))
    if args.target:
        # 選ばれた導入先が別の導入先へのリンクなら、リンク先のほうも対象に入れる
        wanted = {str(t["path"]) for t in out if t["id"] in args.target}
        wanted |= {t["alias_of"] for t in out if str(t["path"]) in wanted and t["alias_of"]}
        out = [t for t in out if str(t["path"]) in wanted]
    return out


def hub_path(manifest):
    return Path(expand(next(t["path"] for t in manifest["targets"] if t["id"] == "agents")))


def desired(skill, target, manifest):
    """その導入先に置く形を決める。('copy', None) か ('link', リンク先)。"""
    if target["mode"] == "copy" or target["variant"] in skill.get("variants", {}):
        return "copy", None
    hub = Path(os.path.realpath(hub_path(manifest))) / skill["name"]
    return "link", os.path.relpath(hub, os.path.realpath(target["path"]))


def has_plugin(target, plugin):
    """同じ物がClaudeのプラグインで有効になっているか。両方入れると一覧に2回出る。"""
    if not plugin or target["variant"] != "claude":
        return False
    try:
        with open(target["path"].parent / "settings.json", encoding="utf-8") as f:
            return json.load(f).get("enabledPlugins", {}).get(plugin) is True
    except (OSError, ValueError, AttributeError):
        return False


def belongs(skill, target):
    """この導入先に入れる物か。"""
    return has_command(skill) and not has_plugin(target, skill.get("claude_plugin"))


def marker_of(path):
    try:
        with open(Path(path) / MARKER, encoding="utf-8") as f:
            m = json.load(f)
        return m if m.get("managed_by") == MANAGED_BY else None
    except (OSError, ValueError):
        return None


def known_digests(roots=(ROOT,)):
    out = {}
    for root in roots:
        with open(Path(root) / "known-digests.json", encoding="utf-8") as f:
            for name, found in json.load(f).items():
                out.setdefault(name, []).extend(found)
    return out


def current(path):
    """今ある物の種類を返す: absent / link / dir / other"""
    if os.path.islink(path):
        return "link"
    if not os.path.lexists(path):
        return "absent"
    return "dir" if os.path.isdir(path) else "other"


def is_ours_or_known(path, name, known):
    """自分が入れて手を加えられていない物か、棚卸しで中身を確かめて保存した物だけTrue。"""
    kind = current(path)
    if kind == "link":
        target = os.path.realpath(path)
        if not os.path.isdir(target):
            return False
        return is_ours_or_known(target, name, known)
    if kind != "dir":
        return False
    try:
        files = read_tree(path)
    except Fail:
        return False
    m = marker_of(path)
    return bool(m and m["digest"] == digest(files)) or digest(files, modes=False) in known.get(name, [])


def same_tree(path, files):
    try:
        return digest(read_tree(path)) == digest(files)
    except Fail:
        return False


def plan(manifest, args):
    """実際に行うことをそのまま並べる。表示したあとで操作を変えない。"""
    chosen, retired = select(manifest, args)
    known = known_digests(manifest["_roots"])
    force = getattr(args, "force_known_name", False)
    actions, cache = [], {}
    if args.skill or args.category:  # 一部だけ足したときも、入っているルーターの案内をそろえる
        chosen = chosen + [s for s in manifest["skills"] if s.get("tree") and s not in chosen and s["name"] in manifest["_installed"]
                           and marker_of(hub_path(manifest) / s["name"])]

    def rendered(s, variant):
        key = (s["name"], variant if variant in s.get("variants", {}) else "default")
        if key not in cache:
            cache[key] = render(s, variant, manifest)
        return cache[key]

    def settle(a, usual):
        if is_ours_or_known(a["path"], a["name"], known):
            a["op"] = usual
        elif force:
            a.update(op=usual, forced=True)
        else:
            a["op"] = "conflict"

    for t in targets(manifest, args):
        if t["alias_of"]:
            real = dict(t, path=Path(t["alias_of"]))
            split = [s["name"] for s in chosen if has_plugin(t, s.get("claude_plugin")) != has_plugin(real, s.get("claude_plugin"))]
            actions.append(dict(op="alias", target=t, split=split))
            continue
        for s in chosen:
            path = t["path"] / s["name"]
            if not belongs(s, t):
                if marker_of(path):  # 前に入れた物。今は要らないので、残すと二重に出るか、動かない
                    a = dict(target=t, name=s["name"], path=path, kind=current(path), retiring=True,
                             replaced_by="同じ物のプラグイン" if has_command(s) else "なし",
                             reason="プラグインが有効になった" if has_command(s) else f"{s['requires']} がこの端末に無い")
                    settle(a, "retire")
                    actions.append(a)
                continue
            files = rendered(s, t["variant"])
            form, link = desired(s, t, manifest)
            kind = current(path)
            a = dict(target=t, name=s["name"], path=path, files=files, form=form, link=link, kind=kind)
            if kind == "absent":
                a["op"] = "add"
            elif form == "link" and kind == "link" and os.readlink(path) == link:
                a["op"] = "ok"
            elif form == "copy" and kind == "dir" and marker_of(path) and same_tree(path, files):
                # 中身が同じでも、大元の版が変わっていれば記録だけ更新する
                same = (path / MARKER).read_bytes() == files[MARKER][0]
                a["op"] = "ok" if same else "update"
            else:
                settle(a, "update")
            actions.append(a)
        for r in retired:
            path = t["path"] / r["name"]
            kind = current(path)
            if kind == "absent":
                continue
            a = dict(target=t, name=r["name"], path=path, kind=kind,
                     reason=r["reason"], replaced_by=r["replaced_by"], retiring=True)
            settle(a, "retire")
            actions.append(a)
    hold_links(actions, manifest)
    return actions


def hold_links(actions, manifest):
    """リンク先の実体を確かめられないリンクは張らない。中身が未確認の物を、ほかの構成へ広げないため。"""
    hub = hub_path(manifest)
    at_hub = {a["name"]: a for a in actions if a["op"] != "alias" and not a.get("retiring") and a["target"]["id"] == "agents"}
    for a in actions:
        if a.get("form") != "link" or a["op"] == "conflict":
            continue
        source = at_hub.get(a["name"])
        if source:
            if source["op"] == "conflict" and a["op"] != "ok":
                a.update(op="blocked", why=f"{hub} の実体が要確認なので、リンクを張らない")
        elif not (hub / a["name"] / "SKILL.md").is_file():
            a.update(op="blocked", why=f"実体が {hub} に無い。--target に agents も加える", no_source=True)
        elif not same_tree(hub / a["name"], a["files"]):
            a.update(op="blocked", why=f"{hub} の実体が、今入れる版と違う。--target に agents も加えて確かめる")


# ---------------------------------------------------------------- コマンド

LABEL = {"add": "追加", "update": "更新", "ok": "一致", "retire": "撤去", "conflict": "要確認", "blocked": "保留",
         "alias": "同じ場所"}
UNTOUCHED = ("conflict", "blocked")


def label(a):
    return ("強制" if a.get("forced") else "") + LABEL[a["op"]]


def show(actions, verbose=True):
    last = None
    for a in actions:
        t = a["target"]
        if t["path"] != last:
            print(f"\n[{t['id']}] {t['path']}")
            last = t["path"]
        if a["op"] == "alias":
            print(f"  同じ場所  {t['alias_of']} へのリンクなので、そちらに従う")
            if a["split"]:
                print(f"  注意  {'、'.join(a['split'])} は、プラグインが片方の構成だけで有効なので、2回出るか、出ない構成がある。プラグインの有効と無効を両方でそろえる")
            continue
        if a["op"] == "ok" and not verbose:
            continue
        extra = ""
        if a.get("retiring"):
            extra = f"  → {a['replaced_by']}"
        elif a.get("form") == "link":
            extra = f"  -> {a['link']}"
        if a["op"] == "conflict":
            extra += "  中身が記録に無いため触らない。diffで確かめる"
        elif a["op"] == "blocked":
            extra += f"  {a['why']}"
        elif a.get("forced"):
            extra += "  中身が記録に無い物を、退避して置き換える" if a["op"] == "update" else "  中身が記録に無い物を、退避して外す"
        print(f"  {label(a)}  {a['name']}{extra}")
    counts = {}
    for a in actions:
        counts[label(a)] = counts.get(label(a), 0) + 1
    print("\n合計: " + "、".join(f"{k} {v}" for k, v in sorted(counts.items())))


def show_untouched(actions, heading):
    rest = [a for a in actions if a["op"] in UNTOUCHED]
    if rest:
        print(f"\n{heading}触らない物が{len(rest)}件ある:")
        for a in rest:
            print(f"  {LABEL[a['op']]}  {a['path']}")
    return bool(rest)


def cmd_status(manifest, args):
    actions = plan(manifest, args)
    show(actions)
    return 0 if all(a["op"] in ("ok", "alias") for a in actions) else 1


def contents(path):
    """見せるための読み方。リンクはたどらず、リンク先の文字列を中身とみなす。"""
    path = Path(path)
    if not path.is_dir():
        return {}
    out = {}
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE)
        links = [d for d in dirnames if (Path(dirpath) / d).is_symlink()]
        for name in sorted(filenames) + links:
            p = Path(dirpath) / name
            rel = p.relative_to(path).as_posix()
            if name in IGNORE or rel == MARKER:
                continue
            out[rel] = f"リンク -> {os.readlink(p)}\n".encode() if p.is_symlink() else p.read_bytes()
    return out


def original_of(name, now):
    """同梱の原本のうち、今の中身にいちばん近い版。中身を省いた大きなファイルは、ハッシュの文字列で持つ。"""
    found = []
    for base in sorted((ROOT / "originals").glob(name + "*")):
        if base.is_dir() and base.name.split("@")[0] == name:
            files = contents(base)
            omitted = base.with_name(base.name + ".omitted.json")
            if omitted.is_file():
                files.update(json.loads(omitted.read_text(encoding="utf-8")))
            found.append(files)
    return min(found, key=lambda o: len(changed(o, now)), default=None)


def changed(old, new):
    def same(a, b):
        if isinstance(a, str) and b is not None:
            return a == hashlib.sha256(b).hexdigest()
        return a == b
    return [rel for rel in sorted(set(old) | set(new)) if not same(old.get(rel), new.get(rel))]


def print_changes(old, new, names, stat_only):
    """oldからnewへの変化を出す。names は見出しに使う（前の呼び名, 後の呼び名）。"""
    for rel in changed(old, new):
        before, after = old.get(rel), new.get(rel)
        print(f"    {'追加' if before is None else '削除' if after is None else '変更'} {rel}")
        if stat_only:
            continue
        try:
            if isinstance(before, str):
                raise ValueError
            texts = [(x or b"").decode("utf-8").splitlines() for x in (before, after)]
        except ValueError:
            print("    （バイナリか、原本の中身を同梱していないファイル）")
            continue
        print("\n".join(difflib.unified_diff(*texts, f"{names[0]}/{rel}", f"{names[1]}/{rel}", lineterm="", n=2)))


def show_edits(a, now, stat_only):
    """「要確認」の物について、何が記録と違うのかを出す。"""
    if a["kind"] == "other" or not os.path.isdir(a["path"]):
        print(f"    skillのフォルダではない（{'リンク切れ -> ' + os.readlink(a['path']) if a['kind'] == 'link' else 'ファイル'}）")
        return
    if a["kind"] == "link":
        print(f"    リンク先: {os.path.realpath(a['path'])}")
    original = None if marker_of(a["path"]) else original_of(a["name"], now)
    if original is not None:
        print("  編集された箇所（棚卸し時の原本 → 今）")
        print_changes(original, now, ("原本", "今"), stat_only)
    elif a.get("retiring"):
        print("  原本が手元に無く、編集箇所を絞れない。今の中身をすべて出す")
        print_changes({}, now, ("なし", "今"), stat_only)
    elif marker_of(a["path"]) and marker_of(a["path"])["digest"] == digest(a["files"]):
        print("  このリポジトリが入れたあとに編集されている。下の差分が、編集された箇所に当たる")
    else:
        print("  元の版が手元に無いので、下の差分には編集された箇所と版の違いが混ざる")


def cmd_diff(manifest, args):
    different = False
    for a in plan(manifest, args):
        if a["op"] in ("ok", "alias"):
            continue
        different = True
        print(f"\n=== [{a['target']['id']}] {a['path']}: {label(a)}")
        if a["op"] == "blocked":
            print(f"    {a['why']}")
            continue
        now = contents(os.path.realpath(a["path"]))
        if a["op"] == "conflict":
            show_edits(a, now, args.stat)
        if a.get("retiring"):
            if a["op"] == "retire":
                print("    中身は棚卸し時の記録と同じ（編集なし）")
            print(f"    外す予定の物。代わりは {a['replaced_by']}。{a['reason']}")
            continue
        if a["form"] == "link":
            print(f"    リンク: {os.readlink(a['path']) if a['kind'] == 'link' else a['kind']} -> {a['link']}")
        if a["kind"] == "absent":
            print(f"    新規 {len(a['files'])}ファイル")
            continue
        print("  置き換えると変わる箇所（今 → 新）")
        print_changes(now, {k: v[0] for k, v in a["files"].items() if k != MARKER}, ("今", "新"), args.stat)
    if not different:
        print("差分なし")
    return 0


# ---------------------------------------------------------------- 状態の記録と移動

def scan(path):
    """リンクをたどらずに {相対パス: [種類, 権限, ハッシュかリンク先]} にする。読めない物があれば例外で止まる。"""
    path = str(path)
    out = {}

    def add(p, rel):
        st = os.lstat(p)
        mode = stat.S_IMODE(st.st_mode)
        if stat.S_ISLNK(st.st_mode):
            out[rel] = ["link", None, os.readlink(p)]
        elif stat.S_ISREG(st.st_mode):
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            out[rel] = ["file", mode, h.hexdigest()]
        elif stat.S_ISDIR(st.st_mode):
            out[rel] = ["dir", mode, None]
            for name in sorted(os.listdir(p)):
                if name != ".DS_Store":
                    add(os.path.join(p, name), name if rel == "." else f"{rel}/{name}")
        else:
            raise Fail(f"ファイル、フォルダ、リンクのどれでもない: {p}")

    if os.path.lexists(path):
        add(path, ".")
    return out


def fingerprint(path):
    found = scan(path)
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest() if found else None


def write_json(path, data):
    """別名で書き切ってから置き換える。途中で止まっても、前の内容が残る。"""
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def discard(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def part_of(dst, stamp):
    return Path(dst).with_name(f".{Path(dst).name}.{stamp}.part")


def move(src, dst, stamp):
    """dstに書きかけが見えないように移す。別のファイルシステムへは、隣に写して照合してから名前を変える。"""
    if os.path.lexists(dst):
        raise Fail(f"移す先に別の物がある: {dst}")
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    part = part_of(dst, stamp)
    discard(part)
    try:
        if os.path.isdir(src) and not os.path.islink(src):
            shutil.copytree(src, part, symlinks=True)
        else:
            shutil.copy2(src, part, follow_symlinks=False)
        if fingerprint(src) != fingerprint(part):
            raise Fail(f"写した中身が元と違う: {src}")
        os.rename(part, dst)
    except BaseException:
        discard(part)
        raise
    discard(src)


def state_dir():
    return Path(expand("~/.local/state")) / MANAGED_BY


# ---------------------------------------------------------------- 丸ごとの保存

def survey(manifest):
    """applyが見る導入先すべての今の状態。(導入先の一覧, {HOMEからの相対パス: scanの値})"""
    home = os.environ["HOME"]
    places, files = [], {}
    for t in targets(manifest, argparse.Namespace(target=[])):
        rel = os.path.relpath(t["path"], home)
        place = dict(id=t["id"], path=rel, exists=os.path.isdir(t["path"]))
        if os.path.islink(t["path"]):
            place["link"] = os.readlink(t["path"])
        places.append(place)
        if t["alias_of"]:
            place["same_as"] = os.path.relpath(t["alias_of"], home)
            if "link" in place:
                files[rel] = ["link", None, place["link"]]
            continue
        for sub, v in scan(os.path.realpath(t["path"])).items():
            files[rel if sub == "." else f"{rel}/{sub}"] = v
    return places, files


def real_source(rel, places):
    """保存する物の実際の場所。導入先そのものがリンクのときは、その先を読む。"""
    home = Path(os.environ["HOME"])
    for p in places:
        if "same_as" not in p and (rel == p["path"] or rel.startswith(p["path"] + "/")):
            return os.path.realpath(home / p["path"]) + rel[len(p["path"]):]
    return str(home / rel)


def write_archive(archive, places, files):
    with tarfile.open(archive, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        for rel in sorted(files):
            source = real_source(rel, places)
            info = tar.gettarinfo(source, arcname=rel)
            if info.islnk():  # ハードリンクも、それぞれ単独で取り出せるように中身で残す
                info.type, info.linkname, info.size = tarfile.REGTYPE, "", os.lstat(source).st_size
            if info.isreg():
                with open(source, "rb") as f:
                    tar.addfile(info, f)
            else:
                tar.addfile(info)


def read_archive(archive):
    out = {}
    with gzip.open(archive, "rb") as raw, tarfile.open(fileobj=raw, mode="r:") as tar:
        for m in tar:
            if m.issym():
                out[m.name] = ["link", None, m.linkname]
            elif m.isdir():
                out[m.name] = ["dir", stat.S_IMODE(m.mode), None]
            else:
                h, f = hashlib.sha256(), tar.extractfile(m)
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
                out[m.name] = ["file", stat.S_IMODE(m.mode), h.hexdigest()]
        while raw.read(1 << 20):  # 末尾まで読むと、gzipの検査値も照合される
            pass
    return out


def differences(before, after):
    return [(("無い" if k not in after else "増えた" if k not in before else "違う"), k)
            for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]


def cmd_backup(manifest, args):
    out = Path(os.path.realpath(args.out))
    places, files = survey(manifest)
    for p in places:
        real = Path(os.path.realpath(Path(os.environ["HOME"]) / p["path"]))
        if real == out or real in out.parents:
            raise Fail(f"保存先が導入先の中にある: {out}")
    if os.path.lexists(out):
        raise Fail(f"保存先がもうある: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    part = Path(tempfile.mkdtemp(prefix=out.name + ".", suffix=".partial", dir=out.parent))
    try:
        write_archive(part / "skills.tar.gz", places, files)
        wrong = differences(files, read_archive(part / "skills.tar.gz"))
        if wrong:
            raise Fail("保存した中身が元と違う: " + "、".join(f"{k}（{w}）" for w, k in wrong[:10]))
        if survey(manifest) != (places, files):
            raise Fail("保存している間に導入先が変わった。ほかの作業を止めて、もう一度行う")
        write_json(part / "LISTING.json", dict(places=places, files=files))
        os.rename(part, out)
    except BaseException as e:
        shutil.rmtree(part, ignore_errors=True)
        if isinstance(e, (OSError, EOFError, zlib.error, tarfile.TarError)):
            raise Fail(f"保存できなかった: {e}")
        raise
    for p in places:
        note = f"{p['same_as']} と同じ場所" if "same_as" in p else "まだ無い" if not p["exists"] else \
            f"{sum(k.startswith(p['path'] + '/') and '/' not in k[len(p['path']) + 1:] for k in files)}件"
        print(f"  ~/{p['path']}  {note}")
    print(f"\n{len(files)}項目を保存し、元と一致することを確かめた: {out}")
    return 0


def against_backup(manifest, saved):
    """保存が壊れていないかを確かめたうえで、今の導入先との違いを返す。"""
    saved = Path(saved)
    try:
        listing = json.loads((saved / "LISTING.json").read_text(encoding="utf-8"))
        broken = differences(listing["files"], read_archive(saved / "skills.tar.gz"))
    except (OSError, ValueError, KeyError, EOFError, zlib.error, tarfile.TarError) as e:
        raise Fail(f"保存を読めない: {saved}（{e}）")
    if broken:
        raise Fail(f"保存の中身が一覧と合わない: {broken[0][1]} など{len(broken)}件")
    places, files = survey(manifest)
    out = differences(listing["files"], files)
    out += differences({p["path"]: p for p in listing["places"]}, {p["path"]: p for p in places})
    return sorted(set(out), key=lambda d: d[1])


def cmd_compare(manifest, args):
    found = against_backup(manifest, args.saved)
    places = sorted((p["path"] for p in survey(manifest)[0]), key=len, reverse=True)
    groups = {}
    for w, k in found:  # ファイルごとに並べると多すぎるので、skillごとにまとめる
        place = next((p for p in places if k.startswith(p + "/")), None)
        name = f"{place}/{k[len(place) + 1:].split('/')[0]}" if place else k
        groups.setdefault(name, []).append(w)
    for name, kinds in sorted(groups.items()):
        print(f"  {'・'.join(sorted(set(kinds)))}  ~/{name}  {len(kinds)}項目")
    print(f"保存したときと違う場所が{len(groups)}か所ある" if found else "導入先は、保存したときと同じ")
    return 1 if found else 0


# ---------------------------------------------------------------- 適用と復元

def missing_parents(path):
    out = []
    p = Path(path).parent
    while not os.path.lexists(p):
        out.append(str(p))
        p = p.parent
    return out


def cannot_write(todo):
    """書き込めない場所。途中で止まらないよう、始める前に全部調べる。フォルダを移すには、そのフォルダ自身の権限も要る。"""
    out = []
    for a in todo:
        p = Path(a["path"]).parent
        while not os.path.lexists(p):
            p = p.parent
        out += [q for q in [p] + [a["path"]] * (a["kind"] == "dir") if not os.access(q, os.W_OK)]
    return [str(p) for p in dict.fromkeys(out)]


def prepare(todo, backup):
    """入れる物をすべて作り、元の状態を台帳に書く。ここではまだ導入先に触らない。"""
    entries, made = [], []
    for i, a in enumerate(todo):
        staged = backup / "staging" / str(i)
        if a["op"] != "retire":
            staged.parent.mkdir(exist_ok=True)
            if a["form"] == "link":
                os.symlink(a["link"], staged)
            else:
                write_tree(a["files"], staged)
        before = fingerprint(a["path"])
        entries.append(dict(path=str(a["path"]), folder=os.path.realpath(a["path"].parent), op=a["op"], state="planned", before=before, after=fingerprint(staged),
                            saved=f"items/{i}-{a['name']}" if before else None))
        made += [d for d in missing_parents(a["path"]) if d not in made]
    (backup / "items").mkdir()
    journal = dict(version=2, made_dirs=made, entries=entries)
    write_json(backup / "journal.json", journal)
    return journal


def cmd_apply(manifest, args):
    code = apply_skills(manifest, args)
    if not args.dry_run and not args.target:
        connect.refresh(types.SimpleNamespace(**globals()), manifest, args)
    return code


def cmd_connect(manifest, args):
    return connect.run(types.SimpleNamespace(**globals()), manifest, args)


def apply_skills(manifest, args):
    if args.backup:
        found = against_backup(manifest, args.backup)
        if found:
            raise Fail(f"保存したときから導入先が変わっている（{found[0][1]} など{len(found)}件）。backupからやり直す")
        print("保存と今の導入先が一致している")
    actions = plan(manifest, args)
    show(actions, verbose=False)
    lost = sorted({a["name"] for a in actions if a.get("no_source")})
    if lost:
        raise Fail(f"{', '.join(lost)}: 実体が {hub_path(manifest)} に無い。--target に agents も加える")
    todo = [a for a in actions if a["op"] in ("add", "update", "retire")]
    locked = cannot_write(todo)
    if locked:
        tops = sorted({str(a["target"]["path"]) for a in todo if str(a["path"]) in locked or str(a["target"]["path"]) in locked})
        print(f"\n書き込めない場所が{len(locked)}か所ある（所有者が違う）:")
        print("\n".join(f"  {p}" for p in locked[:10]))
        print('直してから、もう一度動かす: sudo chown -R "$(id -un)" ' + " ".join(f"'{p}'" for p in tops or locked))
        if not args.dry_run:
            raise Fail("書き込めないので、何も変えずに止めた")
    if args.dry_run:
        partial = show_untouched(actions, "このまま適用すると一部だけになる。" if todo else "適用できる物は無い。")
        print("\ndry-run: 何も変更していない")
        return 3 if partial or locked else 0
    if not todo:
        partial = show_untouched(actions, "適用できる物は無い。")
        print("\n変更なし")
        return 3 if partial else 0
    # リンク先が先にできるよう、実体のコピー、リンク、撤去の順に行う
    todo.sort(key=lambda a: (a["op"] == "retire", a.get("form") == "link"))
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = state_dir() / "backups" / stamp
    try:
        backup.mkdir(parents=True)
        journal = prepare(todo, backup)
    except BaseException as e:
        shutil.rmtree(backup, ignore_errors=True)
        if isinstance(e, OSError):
            raise Fail(f"準備の途中で止まった。導入先は何も変えていない: {e}")
        raise
    done = 0
    try:
        for i, e in enumerate(journal["entries"]):
            path = Path(e["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            if e["saved"]:
                move(path, backup / e["saved"], stamp)
            if e["op"] != "retire":
                move(backup / "staging" / str(i), path, stamp)
            done += 1
            e.update(state="done", folder_id=os.stat(path.parent).st_ino)
            write_json(backup / "journal.json", journal)
    except BaseException as e:
        sys.stdout.flush()
        print(f"\n途中で止まった。{len(todo)}件のうち{done}件まで適用している。戻す: python3 install.py restore {stamp}", file=sys.stderr)
        if isinstance(e, OSError):
            raise Fail(str(e))
        raise
    shutil.rmtree(backup / "staging", ignore_errors=True)
    partial = show_untouched(actions, "一部だけ適用した。")
    print(f"\n{len(todo)}件を適用した。退避ID: {stamp}\n戻すとき: python3 install.py restore {stamp}")
    return 3 if partial else 0


def load_journal(backup):
    try:
        data = json.loads((backup / "journal.json").read_text(encoding="utf-8"))
    except ValueError:
        raise Fail(f"台帳を読めない: {backup / 'journal.json'}。退避した物は {backup / 'items'} にある")
    if isinstance(data, list):  # 最初の版の台帳には、元の状態の記録が無い
        data = dict(version=1, made_dirs=[], entries=[
            dict(e, state="planned" if os.path.lexists(backup / "staging" / str(i)) else "done") for i, e in enumerate(data)])
    return data


def fill_records(backup, journal):
    """元の状態の記録が無い台帳に、退避した物から記録を作って書き足す。途中で止まっても、次に見分けられるようにする。"""
    filled = False
    for e in journal["entries"]:
        if e["saved"] and not e.get("before") and not e.get("restored"):
            try:
                e["before"] = fingerprint(backup / e["saved"])
            except (OSError, Fail):
                continue  # この1件だけを、あとで未復元として報告する
            filled = filled or bool(e["before"])
    if filled:
        write_json(backup / "journal.json", journal)


def restore_one(backup, i, e):
    """元に戻せたらNone、戻せなければ理由を返す。戻せないときは、今ある物に触らない。"""
    path, staged = Path(e["path"]), backup / "staging" / str(i)
    if e.get("folder") and os.path.realpath(path.parent) != e["folder"]:
        return f"導入先が、適用したときと別の場所を指している（適用時: {e['folder']}）"
    discard(part_of(path, backup.name))
    now = fingerprint(path)
    placed = e["state"] == "done" or not os.path.lexists(staged) or now == e.get("after")
    if e["saved"]:
        if now is not None and now == e.get("before"):
            return None  # 動かす前に止まったか、もう元に戻っている
        saved = backup / e["saved"]
        discard(part_of(saved, backup.name))
        kept = fingerprint(saved)
        if kept is None:
            return f"退避した物が無い: {saved}"
        if e.get("before") and kept != e["before"]:
            return f"退避した物の中身が、退避したときの記録と違う: {saved}"
    elif now is None or not placed:
        return None
    if now is not None and now != e.get("after") and e.get("folder_id") and os.stat(path.parent).st_ino != e["folder_id"]:
        return "導入先のフォルダが、適用したあとに作り直されている。今ある物が別の物かもしれないので動かさない"
    aside = None
    if now is not None:
        n, aside = 1, backup / "undone" / str(i)
        aside.parent.mkdir(exist_ok=True)
        while os.path.lexists(aside):
            n += 1
            aside = backup / "undone" / f"{i}-{n}"
        move(path, aside, backup.name)
    if e["saved"]:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            move(saved, path, backup.name)
        except BaseException:
            if aside is not None and not os.path.lexists(path):
                move(aside, path, backup.name)
            raise
    return None


def cmd_restore(manifest, args):
    backup = state_dir() / "backups" / args.id
    if not re.fullmatch(r"[0-9-]+", args.id) or not (backup / "journal.json").is_file():
        raise Fail(f"退避が見つからない: {args.id}")
    if (backup / "restored").exists():
        raise Fail("この退避はもう戻した")
    journal = load_journal(backup)
    later = [p.name for p in sorted((state_dir() / "backups").iterdir())
             if p.name > args.id and not (p / "restored").exists() and (p / "journal.json").is_file()]
    if later:
        raise Fail(f"新しいapplyから順に戻す: {', '.join(reversed(later))}")
    fill_records(backup, journal)
    entries, left = journal["entries"], []
    for i, e in reversed(list(enumerate(entries))):
        if e.get("restored"):
            continue
        try:
            reason = restore_one(backup, i, e)
        except (OSError, Fail) as err:
            reason = str(err)
        if reason:
            left.append((e["path"], reason))
            continue
        e["restored"] = True
        try:
            write_json(backup / "journal.json", journal)
        except OSError:
            pass  # 容量不足でも復元は続ける。記録が無くても、次は中身を見て判断できる
    print(f"{len(entries)}件のうち{len(entries) - len(left)}件が元の状態になった")
    if (backup / "undone").is_dir():
        print(f"取り外した物は {backup / 'undone'} にある")
    if left:
        print(f"\n戻せなかった物が{len(left)}件ある。今ある物には触っていない:")
        for path, reason in left:
            print(f"  未復元  {path}\n          {reason}")
        if not args.accept_missing:
            print(f"\n退避した物を上の場所に戻してから、もう一度: python3 install.py restore {args.id}\n"
                  "見つからず、このまま終わりにするなら --accept-missing を付ける")
            return 3
    for d in sorted(journal["made_dirs"], key=len, reverse=True):
        try:
            os.rmdir(d)
        except OSError:
            pass  # ほかの物が入っているので残す
    shutil.rmtree(backup / "staging", ignore_errors=True)
    write_json(backup / "restored", dict(unrestored=[path for path, _ in left]))
    return 3 if left else 0


def git(*cmd, cwd=ROOT):
    return subprocess.run(["git", *cmd], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def has_commit(path, commit):
    """固定した版がもう展開されているか。空のフォルダでは、親のリポジトリの版が返るので .git も見る。"""
    try:
        return (path / ".git").exists() and git("rev-parse", "HEAD", cwd=path) == commit
    except subprocess.CalledProcessError:
        return False


def cmd_fetch(manifest, args):
    chosen, _ = select(manifest, args)
    count = 0
    for root in manifest["_roots"]:
        wanted = {p: u["commit"] for s in chosen if s["_root"] == root for p, u in upstreams(s)}
        if (Path(root) / "dist").is_dir():
            continue
        count += len(wanted)
        paths = [p for p, commit in wanted.items() if not has_commit(Path(root) / p, commit)]
        if paths:
            subprocess.run(["git", "submodule", "update", "--init", "--checkout", "--depth", "1", "--jobs", "4", "--", *paths],
                           cwd=root, check=True)
    print(f"{count}件を固定した版で用意した")
    return 0


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    return {k: v.strip() for k, v in re.findall(r"^([\w-]+):[ \t]*(.*)$", m.group(1), re.M)}


def check_upstream(skill):
    root = Path(skill["_root"])
    for path, info in upstreams(skill):
        want = info["commit"]
        if git("rev-parse", "HEAD", cwd=root / path) != want:
            yield f"submoduleの版がmanifestと違う: {path}"
        if git("ls-files", "-s", "--", path, cwd=root).split()[1:2] != [want]:
            yield f"登録済みのsubmoduleの版がmanifestと違う: {path}"
        if git("status", "--porcelain", cwd=root / path):
            yield f"submoduleに未保存の変更がある: {path}"


def check_manifest(manifest):
    """分類の抜けと、案内に出てくる名前の間違いを探す。"""
    names = [s["name"] for s in manifest["skills"]]
    for n in sorted({n for n in names if names.count(n) > 1}):
        yield f"{n}: 名前が重なっている"
    for c in manifest["categories"]:
        if not any(in_category(s["category"], [c]) for s in manifest["skills"]):
            yield f"空の枝がある: {c}"
        if "/" in c and c.rpartition("/")[0] not in manifest["categories"]:
            yield f"親の分類が無い: {c}"
    for s in manifest["skills"]:
        if s["category"] not in manifest["categories"]:
            yield f"{s['name']}: カテゴリが未定義"
        if not s.get("when") or not s.get("role"):
            yield f"{s['name']}: 使う場面か役割が無い"
    for r in manifest["routes"] + manifest["rules"]:
        for n in r["skills"]:
            if n not in names:
                yield f"案内に、無いskillが出てくる: {n}"
    for s in manifest["skills"]:
        for p in s.get("triggers", []) + s.get("triggers_not", []):
            try:
                if re.search(p, ""):
                    yield f"{s['name']}: 何にでも合う語がある: {p}"
            except re.error as e:
                yield f"{s['name']}: triggersの書き方が違う（{e}）: {p}"
    for r in manifest["retired"]:
        if r["replaced_by"] not in names and r["replaced_by"] != "なし":
            yield f"撤去 {r['name']}: 代わりのskillが無い: {r['replaced_by']}"
        if r["name"] in names and not r.get("unless_with"):
            yield f"{r['name']}: 導入と撤去の両方に載っている"


def cmd_verify(manifest, args):
    chosen, _ = select(manifest, args)
    problems = list(check_manifest(manifest))
    for s in chosen:
        try:
            for variant in ["default", *s.get("variants", {})]:
                files = render(s, variant, manifest)
                meta = frontmatter(files["SKILL.md"][0].decode("utf-8"))
                if meta.get("name", "").strip("\"'") != s["name"]:
                    problems.append(f"{s['name']}: SKILL.mdのnameが違う（{meta.get('name')}）")
                if not meta.get("description"):
                    problems.append(f"{s['name']}: descriptionが無い")
                if "hooks" in meta:
                    problems.append(f"{s['name']}: frontmatterにhooksがある")
                nested = [f for f in files if f.endswith("/SKILL.md")]
                if nested:
                    problems.append(f"{s['name']}: 中に別のSKILL.mdがある: {nested[0]}")
                for link in re.findall(r"\]\(((?!https?:|#|mailto:)[^)\s#]+)", files["SKILL.md"][0].decode("utf-8")):
                    if link.startswith(tuple(s.get("example_links", []))):
                        continue  # 出力例の中のリンク
                    if os.path.normpath(link) not in files and not any(f.startswith(os.path.normpath(link) + "/") for f in files):
                        problems.append(f"{s['name']}: リンク先が無い: {link}")
            if not (Path(s["_root"]) / "dist").is_dir():
                problems += [f"{s['name']}: {p}" for p in check_upstream(s)]
        except (Fail, KeyError, subprocess.CalledProcessError) as e:
            problems.append(f"{s['name']}: {e}")
    if not (ROOT / "dist").is_dir():
        for path, text in pages(load_manifest(), ROOT).items():
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                problems.append(f"{path.name} がmanifestと合わない。python3 install.py tree --write で作り直す")
    print("\n".join(problems) if problems else f"{len(chosen)}件に問題なし")
    return 1 if problems else 0


def copy_originals(base, out, unverified):
    """原本のうち、公開分のmanifestに名前がある物だけを写す。リンクは写さない。

    名前が無い物は、個人の物かもしれない。導入済みの物は原本ではなく、skill-router には非公開分の案内が入っている。
    中身が棚卸しの記録と違う物も、何が足されたかわからないので、指定が無ければ写さない。
    """
    m, known = load_manifest(), known_digests()
    names = {x["name"] for x in m["retired"]}
    for s in m["skills"]:
        if not s.get("tree"):
            names |= {s["name"], f"{s['name']}@claude", f"{s['name']}@codex"}


    def skip(folder, items):
        return [i for i in items if i in IGNORE or os.path.islink(os.path.join(folder, i))]
    for p in sorted(base.iterdir()):
        name = p.name[:-len(".omitted.json")] if p.name.endswith(".omitted.json") else p.name
        if p.is_symlink() or name not in names or marker_of(p):
            print(f"  写さない: {p.name}")
        elif p.is_dir():
            made = out / "originals" / p.name
            shutil.copytree(p, made, ignore=skip)
            if not unverified and digest(read_tree(made), modes=False) not in known.get(name.split("@")[0], []):
                shutil.rmtree(made)
                print(f"  写さない: {p.name}（中身が棚卸しの記録と違う。非公開の配布物に入れるなら --unverified-originals）")
        else:
            (out / "originals").mkdir(exist_ok=True)
            shutil.copy2(p, out / "originals" / p.name)


def cmd_build(manifest, args):
    out = Path(args.out).resolve()
    if out.exists():
        raise Fail(f"出力先がもうある: {out}")
    chosen, _ = select(manifest, args)
    # 公開側に置く物は、公開分だけで作る。導入時に、入れるskillに合わせてツリーを作り直す
    made = [(s, s["name"] if v == "default" else f"{s['name']}@{v}", render(s, v, one_root(manifest, Path(s["_root"]))))
            for s in chosen for v in ["default", *s.get("variants", {})]]
    for s, name, files in made:
        write_tree(files, (out if s["_root"] == str(ROOT) else out / "overlay") / "dist" / name)
    for f in ("install.py", "connect.py", "bootstrap.py", "manifest.json", "registry.json", "known-digests.json", "README.md", "INDEX.md", "LICENSE"):
        shutil.copy2(ROOT / f, out / f)
    for d in ("tools", "docs", "licenses", "router"):
        shutil.copytree(ROOT / d, out / d, ignore=shutil.ignore_patterns(*IGNORE))
    for root in map(Path, manifest["_roots"][1:]):
        (out / "overlay/dist").mkdir(parents=True, exist_ok=True)
        for f in ("manifest.json", "known-digests.json", "README.md", "INDEX.md", "INVENTORY.md"):
            if (root / f).is_file():
                shutil.copy2(root / f, out / "overlay" / f)
    if args.originals:
        copy_originals(Path(args.originals), out, args.unverified_originals)
    print(f"{len(made)}件を {out} に作った")
    if len(manifest["_roots"]) > 1:
        print("非公開のskillを含む。公開の場所に置かない（公開分だけなら --overlay none）")
    return 0


# ---------------------------------------------------------------- 全体の指示への追記

def rule_files():
    """[(指示を足すファイル, その構成のskillの置き場)]。別のファイルへのリンクは、実体を1回だけ扱う。

    .claude と .codex は apply が作るので、まだ無くても予定に出す。
    """
    home, out = Path(os.environ["HOME"]), {}
    if (home / ".gemini/antigravity-cli").is_dir():
        out[Path(os.path.realpath(home / ".gemini/GEMINI.md"))] = [home / ".agents/skills"]
    for folder, name in ((".claude", "CLAUDE.md"), (".claude-homes/*", "CLAUDE.md"), (".codex", "AGENTS.md"), (".codex-homes/*", "AGENTS.md")):
        for d in sorted(home.glob(folder)) if "*" in folder else [home / folder]:
            if d.is_dir() or "*" not in folder:
                out.setdefault(Path(os.path.realpath(d / name)), []).append(d / "skills")
    return list(out.items())


def has_router(places):
    """指示が指す skill-router が、手直しされずに入っているか。無い物を読めという指示は足さない。"""
    for p in places:
        m = marker_of(p / "skill-router")
        if m and m["digest"] == digest(read_tree(os.path.realpath(p / "skill-router"))):
            return True
    return False


def with_rule(text, body):
    """今の文章に指示を足すか、差し替えるか、bodyがNoneなら外した文章を返す。印の外は、改行の形式も含めて変えない。"""
    counts = [text.count(m) for m in RULES]
    if counts not in ([0, 0], [1, 1]) or (counts[0] and text.index(RULES[0]) > text.index(RULES[1])):
        raise Fail("skillsの印が壊れている（beginとendが1つずつ、この順に要る）")
    nl = "\r\n" if "\r\n" in text else "\n"
    block = None if body is None else nl.join([RULES[0], *body.strip().splitlines(), RULES[1]])
    if not counts[0]:
        return text if block is None else text + (nl if text else "") + block + nl
    i, j = text.index(RULES[0]), text.index(RULES[1]) + len(RULES[1])
    head, tail = text[:i], text[j:]
    if block is not None:
        return head + block + tail
    # 足したときに入れた改行を、前後1つずつ外す。後ろに文が足されていれば、行がつながらないように残す
    tail = tail[len(nl):] if tail.startswith(nl) else tail
    if head.endswith(nl) and (not tail or head.endswith(nl * 2)):
        head = head[:-len(nl)]
    return head + tail


def cmd_rules(manifest, args):
    body = None if args.remove else (ROOT / "router/global-rule.md").read_text(encoding="utf-8")
    todo, held = [], []
    for path, places in rule_files():
        old = ""
        if path.is_file():
            with open(path, encoding="utf-8", newline="") as f:
                old = f.read()
        try:
            new = with_rule(old, body)
        except Fail as e:
            raise Fail(f"{path}: {e}")
        if new == old:
            continue
        if body is not None and not has_router(places):
            held.append(path)
            if not args.dry_run:
                continue
        todo.append((path, new))
        print("\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), str(path), str(path) + "（新）", lineterm="", n=1)))
    if held:
        print("\nskill-routerが入っていないか、手直しされている構成:" if not args.dry_run else "\nskill-routerがまだ入っていない構成（先に apply が要る）:")
        print("\n".join(f"  保留  {p}" for p in held))
    if args.dry_run or not todo:
        print("\ndry-run: 何も変更していない" if args.dry_run and todo else "変更なし")
        return 3 if held and not args.dry_run else 0
    saved = state_dir() / "rules" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    for path, new in todo:
        if path.is_file():
            keep = saved / os.path.relpath(path, os.environ["HOME"]).replace("/", "__")
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, keep)
        write_text(path, new)
    print(f"\n{len(todo)}件を書き換えた。" + (f"前の版: {saved}" if saved.exists() else ""))
    return 3 if held else 0


def write_text(path, text):
    """権限を保ったまま、別名で書き切ってから置き換える。別名は毎回変え、先に置かれたリンクへ書き込まない。"""
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with open(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(tmp, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--category", action="append", default=[], help="例: writing/japanese（撤去は行わない）")
    common.add_argument("--skill", action="append", default=[])
    common.add_argument("--target", action="append", default=[])
    common.add_argument("--with", dest="with_", action="append", default=[], help="任意導入のskillも入れる")
    common.add_argument("--overlay", metavar="フォルダ", help="非公開のskill集。none で使わない。省くと、隣の <リポジトリ名>-private を探す")
    common.add_argument("--without", action="append", default=[], help="使わないskill。入っていれば退避して外す")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("fetch", "verify", "status"):
        sub.add_parser(name, parents=[common])
    p = sub.add_parser("diff", parents=[common])
    p.add_argument("--stat", action="store_true", help="ファイル名だけを出す")
    p = sub.add_parser("backup", parents=[common])
    p.add_argument("out")
    p = sub.add_parser("compare", parents=[common])
    p.add_argument("saved")
    p = sub.add_parser("apply", parents=[common])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--backup", metavar="保存先", help="backupの保存が今の導入先と一致しなければ、何もせず止まる")
    p.add_argument("--force-known-name", action="store_true", help="「要確認」の物も退避して置き換える")
    p = sub.add_parser("restore", parents=[common])
    p.add_argument("id")
    p.add_argument("--accept-missing", action="store_true", help="戻せない物が残ったまま、この退避を終わりにする")
    p = sub.add_parser("build", parents=[common])
    p.add_argument("out")
    p.add_argument("--originals", metavar="フォルダ", help="棚卸し時の原本。diffが編集箇所を出すのに使う")
    p.add_argument("--unverified-originals", action="store_true", help="棚卸しの記録と中身が違う原本も入れる。公開する配布物には使わない")
    p = sub.add_parser("tree", parents=[common])
    p.add_argument("--write", action="store_true", help="README.mdのツリーとINDEX.mdを作り直す")
    p = sub.add_parser("rules", parents=[common])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--remove", action="store_true", help="足した指示を外す")
    p = sub.add_parser("connect", parents=[common])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--remove", action="store_true", help="足したhookとMCPサーバーを外す")
    p.add_argument("--trust-codex-hooks", action="store_true", help="このリポジトリが作るhookを、Codexに信頼済みとして記録する。中身（tools/runtime/）を読んでから付ける")
    args = parser.parse_args()
    try:
        # 戻すときと保存するときは、非公開分やmanifestが壊れていても動くようにする
        if args.command == "restore" or getattr(args, "remove", False):
            return globals()["cmd_" + args.command](None, args)
        manifest = load_manifest(None if args.command in ("backup", "compare") else find_overlay(args.overlay))
        manifest["_installed"] = installed(manifest, args)
        return globals()["cmd_" + args.command](manifest, args)
    except (Fail, OSError, subprocess.CalledProcessError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
