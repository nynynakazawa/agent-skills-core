#!/usr/bin/env python3
"""registry.json の構成要素を、入れられる物から順に全部入れる。

  python3 bootstrap.py --dry-run    予定だけを出す
  python3 bootstrap.py              入れる
  python3 bootstrap.py --no-rules --no-connect --no-roles   skillだけを入れる

ほかの引数（--with、--without、--overlay、--backup など）は install.py の apply に渡す。
非公開の物は、権限の無い端末では飛ばして、その旨を出す。
終了コード: 0=済んだ、2=skillの導入で止まった、3=一部だけ済んだ（飛ばした物は一覧に出る）
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOME = Path(os.environ["HOME"])


def run(*cmd):
    print("\n$ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], stdin=subprocess.DEVNULL).returncode


def skills(args, rest):
    install = [sys.executable, ROOT / "install.py"]
    # applyだけの引数を、ほかのコマンドに渡さない
    shared, i = [], 0
    while i < len(rest):
        flag = rest[i].split("=")[0]
        width = 1 if "=" in rest[i] or flag == "--force-known-name" else 2
        if flag not in ("--backup", "--force-known-name"):
            shared += rest[i:i + width]
        i += width
    # 予定を見るだけのときは、何も取りに行かない
    if not args.dry_run and not (ROOT / "dist").is_dir() and run(*install, "fetch", *shared):
        return 2
    if run(*install, "verify", *shared):
        if args.dry_run and not (ROOT / "dist").is_dir():
            print("\n外部のskillをまだ取っていなければ、先に python3 install.py fetch を動かす", file=sys.stderr)
        return 2
    dry = ["--dry-run"] if args.dry_run else []
    code = run(*install, "apply", *dry, *rest)
    if code in (0, 3) and not args.no_rules:
        overlay = [x for i, x in enumerate(shared) if x.startswith("--overlay") or (i and shared[i - 1] == "--overlay")]
        code = run(*install, "rules", *dry, *overlay) or code
    if code in (0, 3) and not args.no_connect:
        trust = ["--trust-codex-hooks"] if args.trust_codex_hooks else []
        code = run(*install, "connect", *dry, *trust, *shared) or code
    return code


def roles(component, args):
    """(状態, 説明) を返す。"""
    path = Path(os.path.expanduser(component["path"]))
    if not path.is_dir():
        if args.dry_run:
            return "予定", f"{component['repo']} を {path} に取る（権限があれば）"
        if not shutil.which("git"):
            return "飛ばした", "gitが無い"
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND="ssh -o BatchMode=yes")
        r = subprocess.run(["git", "clone", "-q", component["repo"], str(path)], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.returncode:
            return "飛ばした", "非公開リポジトリを取れない。権限のある端末で git clone してから、もう一度動かす"
    sync = path / "bin/ai-roles-sync"
    if not sync.is_file():
        return "飛ばした", f"{path} に bin/ai-roles-sync が無い。中身を確かめる"
    if "--policy" not in sync.read_text(encoding="utf-8"):
        return "飛ばした", f"{path} が古い。git pull してから、もう一度動かす"
    code = run(sys.executable, sync, "--init", "--policy", *(["--check"] if args.dry_run else []))
    return ("予定" if args.dry_run else "済み", "ai-roles-sync") if code == 0 else ("注意あり", "上の「注意」を読む")


def bindery(component):
    found = shutil.which("bindery") or (HOME / ".local/bin/bindery").is_file()
    if found:
        return "済み", "入っている。状態は bindery status で見る"
    return "飛ばした", (f"入れるなら: uv tool install git+{component['repo']}@{component['commit']}"
                    "、そのあと BINDERY_VAULT を決めて bindery setup --write")


def private_count(rest):
    """今回の指定で選ばれる、非公開のskillの数。非公開分が無ければNone。選び方は install.py と同じにする。"""
    import install
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--overlay")
    for flag, name in (("--skill", "skill"), ("--category", "category"), ("--with", "with_"), ("--without", "without")):
        ap.add_argument(flag, dest=name, action="append", default=[])
    args = ap.parse_known_args(rest)[0]
    overlay = install.find_overlay(args.overlay)
    if overlay is None:
        return None
    chosen, _ = install.select(install.load_manifest(overlay), args)
    return sum(s["_root"] == str(overlay) and install.has_command(s) for s in chosen)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-rules", action="store_true", help="CLAUDE.mdとAGENTS.mdに指示を足さない")
    ap.add_argument("--no-connect", action="store_true", help="skillを自動で渡すhookと、MCPサーバーをつながない")
    ap.add_argument("--trust-codex-hooks", action="store_true", help="このリポジトリのhookを、Codexに信頼済みとして記録する。tools/runtime/ を読んでから付ける")
    ap.add_argument("--no-roles", action="store_true", help="ai-roles（担当分けと権限設定）を反映しない")
    args, rest = ap.parse_known_args()
    parts = {c["id"]: c for c in json.loads((ROOT / "registry.json").read_text(encoding="utf-8"))["components"]}
    code = skills(args, rest)
    if code not in (0, 3):
        print("\nskillの導入で止まった。上のエラーを直してから、もう一度動かす", file=sys.stderr)
        return 2
    private = private_count(rest)
    state = "予定" if args.dry_run else "済み" if code == 0 else "一部だけ"
    results = [("skills", state, "install.py"),
               ("skills-private", *((state, f"{private}件を公開分と一緒に入れる") if private else
                                    ("飛ばした", "今回の指定に当てはまる物が無い" if private == 0 else "この端末に無いか、使わない指定。公開分だけで使える"))),
               ("ai-roles", *(("飛ばした", "--no-roles") if args.no_roles else roles(parts["ai-roles"], args))),
               ("bindery", *bindery(parts["bindery"]))]
    print("\n構成要素:")
    for name, state, note in results:
        print(f"  {state}  {name}  {note}")
    return 3 if code == 3 or any(state == "注意あり" for _, state, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
