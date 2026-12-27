#!/usr/bin/env python3
"""文章系とデザイン系のskillを、manifest.jsonのとおりに全導入先へ入れる。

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

共通の絞り込み: --category writing/japanese  --skill NAME  --target ID  --with NAME  --without NAME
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
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARKER = ".skill-source.json"
MANAGED_BY = "writing-design-skills"
IGNORE = {".git", ".DS_Store", "__pycache__"}


class Fail(Exception):
    pass


# ---------------------------------------------------------------- 読み込みと描画

def load_manifest():
    with open(ROOT / "manifest.json", encoding="utf-8") as f:
        return json.load(f)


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


def render(skill, variant):
    """導入する中身を作る。distがあればそれを使い、無ければリポジトリとsubmoduleから作る。"""
    has_variant = variant in skill.get("variants", {})
    dist = ROOT / "dist" / (f"{skill['name']}@{variant}" if has_variant else skill["name"])
    if (ROOT / "dist").is_dir():
        if not dist.is_dir():
            raise Fail(f"{skill['name']}: 配布物に含まれていない")
        files = read_tree(dist)
        marker = json.loads(files[MARKER][0])
        if marker["digest"] != digest(files):
            raise Fail(f"{skill['name']}: 配布物の中身がハッシュと合わない")
        return files
    source = ROOT / (skill["variants"][variant] if has_variant else skill["path"])
    if not (source / "SKILL.md").is_file():
        extra = f" --with {skill['name']}" if skill["status"] == "optional" else ""
        raise Fail(f"{skill['name']}: 本体が無い。先に python3 install.py fetch{extra} を実行する")
    files = read_tree(source)
    if "include" in skill:
        files = {k: v for k, v in files.items() if k in skill["include"]}
        missing = set(skill["include"]) - set(files)
        if missing:
            raise Fail(f"{skill['name']}: includeのファイルが無い: {sorted(missing)}")
    source_info = skill.get("upstream") or skill.get("published") or {}
    for rel, src in source_info.get("license_files", {}).items():
        files[rel] = ((ROOT / src).read_bytes(), False)
    for rule in skill.get("transforms", []):
        transform(files, rule, skill["name"])
    marker = {"managed_by": MANAGED_BY, "name": skill["name"], "origin": skill["origin"], "digest": digest(files)}
    if skill["origin"] == "upstream":
        marker["upstream"] = {k: skill["upstream"][k] for k in ("repo", "ref", "commit", "license")}
        marker["modified"] = bool(skill.get("transforms"))
    elif "published" in skill:
        marker["published"] = {k: skill["published"][k] for k in ("repo", "path", "commit", "license")}
        marker["modified"] = True
    files[MARKER] = ((json.dumps(marker, ensure_ascii=False, indent=2) + "\n").encode(), False)
    return files


def write_tree(files, dest):
    for rel, (data, executable) in files.items():
        p = Path(dest) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(0o755 if executable else 0o644)


# ---------------------------------------------------------------- 選択と導入先

def in_category(category, wanted):
    return any(category == w or category.startswith(w.rstrip("/") + "/") for w in wanted)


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


def marker_of(path):
    try:
        with open(Path(path) / MARKER, encoding="utf-8") as f:
            m = json.load(f)
        return m if m.get("managed_by") == MANAGED_BY else None
    except (OSError, ValueError):
        return None


def known_digests():
    with open(ROOT / "known-digests.json", encoding="utf-8") as f:
        return json.load(f)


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
    known = known_digests()
    force = getattr(args, "force_known_name", False)
    actions = []

    def settle(a, usual):
        if is_ours_or_known(a["path"], a["name"], known):
            a["op"] = usual
        elif force:
            a.update(op=usual, forced=True)
        else:
            a["op"] = "conflict"

    for t in targets(manifest, args):
        if t["alias_of"]:
            actions.append(dict(op="alias", target=t))
            continue
        for s in chosen:
            path = t["path"] / s["name"]
            files = render(s, t["variant"])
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
    if args.dry_run:
        partial = show_untouched(actions, "このまま適用すると一部だけになる。" if todo else "適用できる物は無い。")
        print("\ndry-run: 何も変更していない")
        return 3 if partial else 0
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


def cmd_fetch(manifest, args):
    chosen, _ = select(manifest, args)
    paths = [s["submodule"] for s in chosen if s["origin"] == "upstream"]
    if paths:
        subprocess.run(["git", "submodule", "update", "--init", "--checkout", "--depth", "1", "--jobs", "4", "--", *paths],
                       cwd=ROOT, check=True)
    print(f"{len(paths)}件を固定した版で用意した")
    return 0


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    return {k: v.strip() for k, v in re.findall(r"^([\w-]+):[ \t]*(.*)$", m.group(1), re.M)}


def cmd_verify(manifest, args):
    chosen, _ = select(manifest, args)
    problems = []
    from_dist = (ROOT / "dist").is_dir()
    for s in chosen:
        try:
            if s["category"] not in manifest["categories"]:
                problems.append(f"{s['name']}: カテゴリが未定義")
            for variant in ["default", *s.get("variants", {})]:
                files = render(s, variant)
                meta = frontmatter(files["SKILL.md"][0].decode("utf-8"))
                if meta.get("name", "").strip("\"'") != s["name"]:
                    problems.append(f"{s['name']}: SKILL.mdのnameが違う（{meta.get('name')}）")
                if not meta.get("description"):
                    problems.append(f"{s['name']}: descriptionが無い")
                if "hooks" in meta:
                    problems.append(f"{s['name']}: frontmatterにhooksがある")
                for link in re.findall(r"\]\(((?!https?:|#|mailto:)[^)\s#]+)", files["SKILL.md"][0].decode("utf-8")):
                    if os.path.normpath(link) not in files and not any(f.startswith(os.path.normpath(link) + "/") for f in files):
                        problems.append(f"{s['name']}: リンク先が無い: {link}")
            if s["origin"] == "upstream" and not from_dist:
                want = s["upstream"]["commit"]
                if git("rev-parse", "HEAD", cwd=ROOT / s["submodule"]) != want:
                    problems.append(f"{s['name']}: submoduleの版がmanifestと違う")
                if git("ls-files", "-s", "--", s["submodule"]).split()[1:2] != [want]:
                    problems.append(f"{s['name']}: 登録済みのsubmoduleの版がmanifestと違う")
                if git("status", "--porcelain", cwd=ROOT / s["submodule"]):
                    problems.append(f"{s['name']}: submoduleに未保存の変更がある")
        except (Fail, KeyError, subprocess.CalledProcessError) as e:
            problems.append(f"{s['name']}: {e}")
    print("\n".join(problems) if problems else f"{len(chosen)}件に問題なし")
    return 1 if problems else 0


def cmd_build(manifest, args):
    out = Path(args.out).resolve()
    if out.exists():
        raise Fail(f"出力先がもうある: {out}")
    chosen, _ = select(manifest, args)
    rendered = [(s["name"] if v == "default" else f"{s['name']}@{v}", render(s, v))
                for s in chosen for v in ["default", *s.get("variants", {})]]
    for name, files in rendered:
        write_tree(files, out / "dist" / name)
    for f in ("install.py", "manifest.json", "known-digests.json", "README.md", "LICENSE"):
        shutil.copy2(ROOT / f, out / f)
    for d in ("tools", "docs", "licenses"):
        shutil.copytree(ROOT / d, out / d, ignore=shutil.ignore_patterns(*IGNORE))
    if args.originals:
        shutil.copytree(args.originals, out / "originals", ignore=shutil.ignore_patterns(*IGNORE))
    print(f"{len(rendered)}件を {out} に作った")
    return 0


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--category", action="append", default=[], help="例: writing/japanese（撤去は行わない）")
    common.add_argument("--skill", action="append", default=[])
    common.add_argument("--target", action="append", default=[])
    common.add_argument("--with", dest="with_", action="append", default=[], help="任意導入のskillも入れる")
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
    args = parser.parse_args()
    try:
        return globals()["cmd_" + args.command](load_manifest(), args)
    except (Fail, OSError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
