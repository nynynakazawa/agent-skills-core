#!/usr/bin/env python3
"""Claude CodeとCodexの起動時の一覧に、manifestのskillが1回ずつ出るかを確かめる。

  python3 -I tools/list_skills.py                      # ~/.claude、~/.codex と *-homes/* の全部
  python3 -I tools/list_skills.py --with design-taste-frontend   # applyと同じ --with、--without を付ける

Claudeは起動直後に出るinitの一覧を読む。短い依頼を1回送るので、利用枠を少し使う。
Codexは `codex debug prompt-input` を読む。モデルは呼ばない。
終了コード: 0=すべて1回ずつ、1=足りない、重複、または撤去したはずの物が残っている、2=一覧を取れない構成がある
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parent.parent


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
            return Counter(d["skills"])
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--with", dest="with_", action="append", default=[], metavar="SKILL")
    ap.add_argument("--without", action="append", default=[], metavar="SKILL")
    args = ap.parse_args()
    m = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    want = [s["name"] for s in m["skills"] if (s["status"] == "default" or s["name"] in args.with_) and s["name"] not in args.without]
    gone = [r["name"] for r in m["retired"] if r["name"] not in want]
    gone += [s["name"] for s in m["skills"] if s["name"] not in want]
    jobs = [(claude, p) for p in [HOME / ".claude", *sorted(HOME.glob(".claude-homes/*"))] if (p / "skills").is_dir()]
    jobs += [(codex, p) for p in [HOME / ".codex", *sorted(HOME.glob(".codex-homes/*"))] if (p / "skills").is_dir()]
    code = 0
    with tempfile.TemporaryDirectory() as cwd, ThreadPoolExecutor(4) as ex:
        for (fn, home), fut in [(j, ex.submit(j[0], j[1], cwd)) for j in jobs]:
            try:
                names = fut.result()
            except Exception as e:  # 1つの失敗でほかの結果を捨てない
                print(f"確認できず  {home}  {type(e).__name__}: {e}")
                code = 2
                continue
            missing = [n for n in want if names[n] == 0]
            twice = [n for n in want if names[n] > 1]
            left = [n for n in dict.fromkeys(gone) if names[n]]
            ok = not (missing or twice or left)
            print(f"{'合格' if ok else '不合格'}  {home}  {len(want) - len(missing)}/{len(want)}件"
                  + (f"  無い: {missing}" if missing else "") + (f"  重複: {twice}" if twice else "") + (f"  残っている: {left}" if left else ""))
            if not ok and code == 0:
                code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
