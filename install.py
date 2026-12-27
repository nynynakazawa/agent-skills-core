#!/usr/bin/env python3
"""文章系とデザイン系のskillを、manifest.jsonのとおりに全導入先へ入れる。

  python3 install.py fetch                 submoduleを固定した版で取る
  python3 install.py verify                manifest、版、ライセンス、SKILL.mdを検査する
  python3 install.py status                導入先ごとの状態を出す
  python3 install.py diff                  導入先ごとの差分を出す
  python3 install.py apply --dry-run       変更の予定だけを出す
  python3 install.py apply                 適用する（置き換えた物は退避する）
  python3 install.py restore <退避ID>      そのapplyの前に戻す
  python3 install.py build <出力先>        submodule無しで使える配布用フォルダを作る

共通の絞り込み: --category writing/japanese  --skill NAME  --target ID  --with NAME
標準ライブラリだけで動く（Python 3.8以上）。
"""
import argparse
import datetime
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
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
    for rel, src in skill.get("upstream", {}).get("license_files", {}).items():
        files[rel] = ((ROOT / src).read_bytes(), False)
    for rule in skill.get("transforms", []):
        transform(files, rule, skill["name"])
    marker = {"managed_by": MANAGED_BY, "name": skill["name"], "origin": skill["origin"], "digest": digest(files)}
    if skill["origin"] == "upstream":
        marker["upstream"] = {k: skill["upstream"][k] for k in ("repo", "ref", "commit", "license")}
        marker["modified"] = bool(skill.get("transforms"))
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
    for n in args.skill + args.with_:
        if n not in names:
            raise Fail(f"manifestに無いskill: {n}")
    for c in args.category:
        if c.rstrip("/") not in manifest["categories"]:
            raise Fail(f"manifestに無いカテゴリ: {c}")
    chosen = [s for s in manifest["skills"]
              if (s["status"] == "default" or s["name"] in args.with_)
              and (not args.category or in_category(s["category"], args.category))
              and (not args.skill or s["name"] in args.skill)]
    retired = [r for r in manifest["retired"]
               if not (r.get("unless_with") and r["name"] in args.with_)
               and not args.category and (not args.skill or r["name"] in args.skill)]
    return chosen, retired


def expand(path):
    home = os.environ["HOME"]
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
        out = [t for t in out if t["id"] in args.target]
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


def plan(manifest, args):
    chosen, retired = select(manifest, args)
    known = known_digests()
    actions = []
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
            elif form == "copy" and kind == "dir" and digest(read_tree(path)) == digest(files) and marker_of(path):
                # 中身が同じでも、大元の版が変わっていれば記録だけ更新する
                same = (path / MARKER).read_bytes() == files[MARKER][0]
                a["op"] = "ok" if same else "update"
            else:
                a["op"] = "update" if is_ours_or_known(path, s["name"], known) else "conflict"
            actions.append(a)
        for r in retired:
            path = t["path"] / r["name"]
            kind = current(path)
            if kind == "absent":
                continue
            ok = is_ours_or_known(path, r["name"], known)
            actions.append(dict(op="retire" if ok else "conflict", target=t, name=r["name"], path=path, kind=kind,
                                reason=r["reason"], replaced_by=r["replaced_by"], retiring=True))
    return actions


# ---------------------------------------------------------------- コマンド

LABEL = {"add": "追加", "update": "更新", "ok": "一致", "retire": "撤去", "conflict": "要確認", "alias": "同じ場所"}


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
            extra = f"  → {a['replaced_by']}（{a['reason']}）"
        elif a.get("form") == "link":
            extra = f"  -> {a['link']}"
        if a["op"] == "conflict":
            extra += "  中身が記録に無いため触らない。確認後に --force-known-name で置き換えられる"
        print(f"  {LABEL[a['op']]}  {a['name']}{extra}")
    counts = {}
    for a in actions:
        counts[a["op"]] = counts.get(a["op"], 0) + 1
    print("\n合計: " + "、".join(f"{LABEL[k]} {v}" for k, v in sorted(counts.items())))


def cmd_status(manifest, args):
    actions = plan(manifest, args)
    show(actions)
    return 0 if all(a["op"] in ("ok", "alias") for a in actions) else 1


def cmd_diff(manifest, args):
    changed = False
    for a in plan(manifest, args):
        if a["op"] in ("ok", "alias"):
            continue
        changed = True
        print(f"\n=== [{a['target']['id']}] {a['path']}: {LABEL[a['op']]}")
        if a.get("retiring"):
            print(f"    {a['replaced_by']} に置き換える。{a['reason']}")
            continue
        if a["form"] == "link":
            print(f"    リンク: {os.readlink(a['path']) if a['kind'] == 'link' else a['kind']} -> {a['link']}")
        if a["kind"] == "absent":
            print(f"    新規 {len(a['files'])}ファイル")
            continue
        old = read_tree(os.path.realpath(a["path"])) if os.path.isdir(a["path"]) else {}
        for rel in sorted(set(old) | set(a["files"])):
            before, after = old.get(rel, (b"", False)), a["files"].get(rel, (b"", False))
            if before == after:
                continue
            state = "追加" if rel not in old else "削除" if rel not in a["files"] else "変更"
            print(f"    {state} {rel}")
            if args.stat or state != "変更":
                continue
            try:
                lines = difflib.unified_diff(before[0].decode().splitlines(), after[0].decode().splitlines(),
                                             f"今/{rel}", f"新/{rel}", lineterm="", n=2)
                print("\n".join(lines))
            except UnicodeDecodeError:
                print("    （バイナリ）")
    if not changed:
        print("差分なし")
    return 0


def state_dir():
    return Path(expand("~/.local/state")) / MANAGED_BY


def cmd_apply(manifest, args):
    actions = plan(manifest, args)
    show(actions, verbose=False)
    conflicts = [a for a in actions if a["op"] == "conflict"]
    if args.force_known_name:
        for a in conflicts:
            a["op"] = "retire" if a.get("retiring") else "update"
        conflicts = []
    todo = [a for a in actions if a["op"] in ("add", "update", "retire")]
    if args.dry_run:
        print("\ndry-run: 何も変更していない")
        return 3 if conflicts else 0
    if not todo:
        print("\n変更なし")
        return 3 if conflicts else 0
    # リンク先が先にできるよう、実体のコピー、リンク、撤去の順に行う
    todo.sort(key=lambda a: (a["op"] == "retire", a.get("form") == "link"))
    if any(a.get("form") == "link" for a in todo):
        hub = hub_path(manifest)
        planned = {a["name"] for a in todo if a["target"]["id"] == "agents" and a["op"] != "retire"}
        for a in todo:
            if a.get("form") == "link" and a["name"] not in planned and not (hub / a["name"] / "SKILL.md").is_file():
                raise Fail(f"{a['name']}: 実体が {hub} に無い。--target に agents も加える")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = state_dir() / "backups" / stamp
    backup.mkdir(parents=True)
    journal = []

    def record():
        with open(backup / "journal.json", "w", encoding="utf-8") as f:
            json.dump(journal, f, ensure_ascii=False, indent=2)

    try:
        for i, a in enumerate(todo):
            path = Path(a["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            staged = None
            if a["op"] != "retire":
                staged = backup / "staging" / str(i)
                staged.parent.mkdir(exist_ok=True)
                if a["form"] == "link":
                    os.symlink(a["link"], staged)
                else:
                    write_tree(a["files"], staged)
            entry = dict(path=str(path), saved=None, op=a["op"])
            if os.path.lexists(path):
                entry["saved"] = f"items/{i}-{a['name']}"
                (backup / "items").mkdir(exist_ok=True)
            journal.append(entry)
            record()
            if entry["saved"]:
                shutil.move(str(path), str(backup / entry["saved"]))
            if staged is not None:
                shutil.move(str(staged), str(path))
    except BaseException:
        print(f"\n途中で失敗した。戻す: python3 install.py restore {stamp}", file=sys.stderr)
        raise
    shutil.rmtree(backup / "staging", ignore_errors=True)
    print(f"\n{len(todo)}件を適用した。退避ID: {stamp}\n戻すとき: python3 install.py restore {stamp}")
    return 3 if conflicts else 0


def cmd_restore(manifest, args):
    backup = state_dir() / "backups" / args.id
    if not re.fullmatch(r"[0-9-]+", args.id) or not (backup / "journal.json").is_file():
        raise Fail(f"退避が見つからない: {args.id}")
    if (backup / "restored").exists():
        raise Fail("この退避はもう戻した")
    with open(backup / "journal.json", encoding="utf-8") as f:
        journal = json.load(f)
    later = [p.name for p in sorted((state_dir() / "backups").iterdir())
             if p.name > args.id and not (p / "restored").exists() and (p / "journal.json").is_file()]
    if later:
        raise Fail(f"新しいapplyから順に戻す: {', '.join(reversed(later))}")
    for i, e in reversed(list(enumerate(journal))):
        saved = backup / e["saved"] if e["saved"] else None
        if saved is not None and not os.path.lexists(saved):
            continue  # 退避する前に止まった項目。元の物がそのまま残っている
        if os.path.lexists(e["path"]):
            (backup / "undone").mkdir(exist_ok=True)
            shutil.move(e["path"], str(backup / "undone" / str(i)))
        if saved is not None:
            shutil.move(str(saved), e["path"])
    (backup / "restored").write_text("")
    print(f"{len(journal)}件を元に戻した。取り外した物は {backup / 'undone'} にある")
    return 0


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
    for f in ("install.py", "manifest.json", "known-digests.json", "README.md"):
        shutil.copy2(ROOT / f, out / f)
    for d in ("tools", "docs"):
        shutil.copytree(ROOT / d, out / d, ignore=shutil.ignore_patterns(*IGNORE))
    print(f"{len(rendered)}件を {out} に作った")
    return 0


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--category", action="append", default=[], help="例: writing/japanese（撤去は行わない）")
    common.add_argument("--skill", action="append", default=[])
    common.add_argument("--target", action="append", default=[])
    common.add_argument("--with", dest="with_", action="append", default=[], help="任意導入のskillも入れる")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("fetch", "verify", "status"):
        sub.add_parser(name, parents=[common])
    p = sub.add_parser("diff", parents=[common])
    p.add_argument("--stat", action="store_true", help="ファイル名だけを出す")
    p = sub.add_parser("apply", parents=[common])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force-known-name", action="store_true", help="「要確認」の物も退避して置き換える")
    p = sub.add_parser("restore", parents=[common])
    p.add_argument("id")
    p = sub.add_parser("build", parents=[common])
    p.add_argument("out")
    args = parser.parse_args()
    try:
        return globals()["cmd_" + args.command](load_manifest(), args)
    except Fail as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
