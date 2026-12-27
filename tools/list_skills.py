#!/usr/bin/env python3
"""Claude Code、Codex、agyの一覧に、manifestのskillが1回ずつ出るかを確かめる。

  python3 -I tools/list_skills.py                      # ~/.claude、~/.codex と *-homes/* の全部
  python3 -I tools/list_skills.py --with design-taste-frontend   # applyと同じ --with、--without を付ける

Claudeは起動直後に出るinitの一覧を読む。短い依頼を1回送るので、利用枠を少し使う。
Codexは `codex debug prompt-input` を読む。モデルは呼ばない。
agyは一覧を出すコマンドが無いので、使えるskillの名前を本人に答えさせる。答えなので、ほかの2つより弱い証拠になる。
プラグインの `名前:名前` は、同じ名前のskillと合わせて数える。
終了コード: 0=すべて1回ずつ、1=足りない、重複、または撤去したはずの物が残っている、2=一覧を取れない構成がある
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parent.parent


def load_install():
    """何をどこに入れるかの判断は install.py と同じ物を使う。"""
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("install", ROOT / "install.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def expected(install, manifest, args, fn, home):
    """この構成の一覧に出るはずの名前と、出てはいけない名前。"""
    target = dict(id=home.name, variant="claude" if fn is claude else "default", path=home / "skills")
    chosen, retired = install.select(manifest, args)
    want = [s["name"] for s in chosen if install.has_command(s)]  # プラグインで入っている物も、1回は出るはず
    return want, [r["name"] for r in retired] + [s["name"] for s in manifest["skills"] if s["name"] not in want and s["name"] not in {c["name"] for c in chosen}]


def claude(home, cwd):
    env = dict(os.environ)
    if home != HOME / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(home)
        token = home / ".oauth-token"
        if token.is_file():
            env["CLAUDE_CODE_OAUTH_TOKEN"] = token.read_text().strip()
    r = subprocess.run(["claude", "-p", "OKとだけ答えてください", "--output-format", "stream-json", "--verbose", "--max-turns", "1"],
                       cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    for line in r.stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "system" and d.get("subtype") == "init" and "skills" in d:
            return Counter(n.split(":")[1] if n.count(":") == 1 and len(set(n.split(":"))) == 1 else n for n in d["skills"])
    raise RuntimeError("initの一覧が無い（終了コード %d）" % r.returncode)


def codex(home, cwd):
    env = dict(os.environ, CODEX_HOME=str(home))
    r = subprocess.run(["codex", "debug", "prompt-input", "x"], cwd=cwd, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    names = Counter()
    for item in json.loads(r.stdout):
        for part in item.get("content", []) if isinstance(item.get("content"), list) else []:
            for m in re.finditer(r"^- (.+?): .*?\(file: [^)]*SKILL\.md\)", part.get("text", ""), re.M):
                names[m.group(1)] += 1
    if not names:
        raise RuntimeError("一覧を読み取れない（終了コード %d）" % r.returncode)
    return names


def agy(home, cwd):
    q = "この会話で使えるskillの名前を、組み込みの物も含めて、一覧にある回数だけ1行に1つずつ書いて。名前だけを書き、説明は書かない。ファイルは変更しない。"
    r = subprocess.run(["agy", "-p", q], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
    names = Counter(m.group(1) for m in re.finditer(r"^(?:\d+[.)])?[-*\s`]*([\w-]+)", r.stdout, re.M))
    if r.returncode or not names:
        raise RuntimeError("一覧を読み取れない（終了コード %d）" % r.returncode)
    return names


def shadowed(names):
    """agyが ~/.agents/skills より先に見る場所にある、同じ名前の別の物。名前の数だけでは見分けられない。"""
    hub = HOME / ".agents/skills"
    return [str(p) for d in (".gemini/skills", ".gemini/config/skills", ".gemini/antigravity-cli/skills") for n in names
            for p in [HOME / d / n] if p.exists() and p.resolve() != (hub / n).resolve()]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--with", dest="with_", action="append", default=[], metavar="SKILL")
    ap.add_argument("--without", action="append", default=[], metavar="SKILL")
    ap.add_argument("--overlay", metavar="フォルダ")
    args = ap.parse_args()
    args.skill, args.category = [], []
    os.environ["PATH"] += os.pathsep.join(["", str(HOME / ".local/bin"), "/opt/homebrew/bin"])  # SSHや定期実行では、PATHに入っていないことがある
    install = load_install()
    manifest = install.load_manifest(install.find_overlay(args.overlay))
    jobs = [(claude, p) for p in [HOME / ".claude", *sorted(HOME.glob(".claude-homes/*"))] if (p / "skills").is_dir()]
    jobs += [(codex, p) for p in [HOME / ".codex", *sorted(HOME.glob(".codex-homes/*"))] if (p / "skills").is_dir()]
    code = 0
    if shutil.which("agy"):
        jobs.append((agy, HOME / ".gemini"))
    elif (HOME / ".gemini/antigravity-cli").is_dir():
        print("確認できず  agyの設定はあるが、コマンドが見つからない。PATHを確かめる")
        code = 2
    with tempfile.TemporaryDirectory() as cwd, ThreadPoolExecutor(4) as ex:
        for (fn, home), fut in [(j, ex.submit(j[0], j[1], cwd)) for j in jobs]:
            try:
                names = fut.result()
            except Exception as e:  # 1つの失敗でほかの結果を捨てない
                print(f"確認できず  {home}  {type(e).__name__}: {e}")
                code = 2
                continue
            want, gone = expected(install, manifest, args, fn, home)
            missing = [n for n in want if names[n] == 0]
            twice = [n for n in want if names[n] > 1]
            left = [n for n in dict.fromkeys(gone) if names[n]] + (shadowed(want) if fn is agy else [])
            ok = not (missing or twice or left)
            print(f"{'合格' if ok else '不合格'}  {home}  {len(want) - len(missing)}/{len(want)}件"
                  + (f"  無い: {missing}" if missing else "") + (f"  重複: {twice}" if twice else "") + (f"  残っている: {left}" if left else ""))
            if not ok and code == 0:
                code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
