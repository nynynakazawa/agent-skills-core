#!/usr/bin/env python3
"""Claude CodeとCodexのログから、skillの「一覧への出現」と「実際の利用」を分けて数える。

  python3 -I tools/usage_report.py [--exclude 文字列] [--since YYYY-MM-DD] [--json 出力先]

数え方（どれも、その形の記録が1回以上あるログファイルの数。1つのログの中で何回使っても1と数える。
同じ会話の複製や再開で重なることがある。0は「この形の記録があるログが無い」で、使っていない証明ではない）
  一覧  skillの一覧に名前が載った。使った証拠にはならない
  呼出  Claude: Skillツールかスラッシュコマンド / Codex: <skill>の差し込み（$名前での指定）
  読込  ツールの引数に <名前>/SKILL.md という文字列がある。Codexはこの形でskillを読む。
        本文を読めたとは限らない。保守で見ただけの分、文字列を書いただけの分、失敗した分も入る。
        `cd <名前> && cat SKILL.md` のように、名前とSKILL.mdが離れた形は数えない
ログの本文は出力しない。.zstの展開にはzstdかNode 22.15以上を使い、無ければ飛ばした数を出す。
"""
import argparse
import collections
import glob
import json
import os
import re
import shutil
import subprocess
from multiprocessing import Pool
from pathlib import Path

MANIFEST = json.loads((Path(__file__).resolve().parent.parent / "manifest.json").read_text(encoding="utf-8"))
NAMES = sorted({s["name"] for s in MANIFEST["skills"]} | {r["name"] for r in MANIFEST["retired"]})
ALT = "|".join(sorted(map(re.escape, NAMES), key=len, reverse=True))
ANY = re.compile(ALT)
LOAD = re.compile(rf"(?<![\w-])({ALT})/SKILL\.md")
LISTED = re.compile(rf"(?:^|\\n|\n)- ({ALT}):")
COMMAND = re.compile(rf"<command-name>/?({ALT})</command-name>")
INJECTED = re.compile(rf"<skill>\s*(?:\\n)?\s*<name>({ALT})</name>")
NODE = ('const z=require("zlib");require("fs").createReadStream(process.argv[1])'
        '.pipe(z.createZstdDecompress()).pipe(process.stdout)')


def unzstd():
    if shutil.which("zstd"):
        return ["zstd", "-dcq"]
    for node in (shutil.which("node"), "/opt/homebrew/bin/node", "/usr/local/bin/node"):
        if node and os.path.exists(node):
            ok = subprocess.run([node, "-e", 'process.exit(require("zlib").createZstdDecompress?0:1)'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
            if ok:
                return [node, "-e", NODE]
    return None


def lines(path, tool):
    if path.endswith(".zst"):
        with subprocess.Popen(tool + [path], stdout=subprocess.PIPE) as p:
            for raw in p.stdout:
                yield raw.decode("utf-8", "replace")
        if p.returncode:
            raise OSError(f"展開が終了コード{p.returncode}で終わった")
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            yield from f


def readable(path, tool, broken):
    """途中で読めなくなったら、そこまでの分を使い、読めなかったことを残す。"""
    try:
        yield from lines(path, tool)
    except OSError as e:
        broken.append(str(e))


def claude(d, hit):
    msg = d.get("message") if isinstance(d.get("message"), dict) else {}
    content = msg.get("content")
    if d.get("type") in ("attachment", "system") or d.get("isMeta"):
        hit("一覧", LISTED.findall(json.dumps(d, ensure_ascii=False)))
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    for b in content or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "tool_use":
            args = b.get("input") or {}
            if b.get("name") == "Skill":
                hit("呼出", [n for n in NAMES if n == str(args.get("skill", "")).split(":")[-1]])
            else:
                hit("読込", LOAD.findall(json.dumps(args, ensure_ascii=False)))
        elif b.get("type") == "text" and msg.get("role") == "user":
            hit("呼出", COMMAND.findall(b.get("text", "")))
            hit("一覧", LISTED.findall(b.get("text", "")))


def codex(d, hit):
    p = d.get("payload") if isinstance(d.get("payload"), dict) else {}
    text = json.dumps(p, ensure_ascii=False)
    if p.get("type") in ("function_call", "custom_tool_call", "local_shell_call"):
        hit("読込", LOAD.findall(text))
    elif p.get("type") == "message":
        if p.get("role") == "user":
            hit("呼出", INJECTED.findall(text))
        if p.get("role") in ("developer", "system", "user"):
            hit("一覧", LISTED.findall(text))
    elif d.get("type") in ("session_meta", "turn_context", "world_state"):
        hit("一覧", LISTED.findall(text))
        if d.get("type") == "world_state":
            hit("一覧", re.findall(rf'"name": "({ALT})"', text))


def scan(job):
    kind, path, tool, exclude, since = job
    found, cwd, seen, broken = collections.defaultdict(set), "", 0, []
    for line in readable(path, tool, broken):
        seen += 1
        if not cwd:
            m = re.search(r'"cwd":"([^"]*)"', line)
            cwd = m.group(1) if m else ""
        if not ANY.search(line):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if since and str(d.get("timestamp") or "9999")[:10] < since:
            continue
        (claude if kind == "Claude" else codex)(d, lambda k, names: found[k].update(names))
    skip = bool(exclude and any(x in cwd or x in path for x in exclude))
    return kind, path, cwd, skip, seen, {k: sorted(v) for k, v in found.items()}, bool(broken)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exclude", action="append", default=[], help="作業フォルダかログのパスにこの文字列があれば除く")
    ap.add_argument("--since", default="")
    ap.add_argument("--json", help="セッションごとの結果を保存する（作業フォルダ名を含む）")
    args = ap.parse_args()
    home, tool, jobs, skipped = os.path.expanduser("~"), unzstd(), [], 0
    roots = [("Claude", f"{home}/.claude/projects"), ("Codex", f"{home}/.codex/sessions"), ("Codex", f"{home}/.codex/archived_sessions")]
    roots += [("Claude", p) for p in glob.glob(f"{home}/.claude-homes/*/projects")]
    roots += [("Codex", p) for h in glob.glob(f"{home}/.codex-homes/*") for p in (f"{h}/sessions", f"{h}/archived_sessions")]
    paths = {}
    for kind, root in roots:
        for f in glob.glob(f"{glob.escape(root)}/**/*.jsonl*", recursive=True):
            paths.setdefault(os.path.realpath(f), kind)
    for f, kind in paths.items():
        if f.endswith(".zst") and not tool:
            skipped += 1
        elif f.endswith((".jsonl", ".zst")):
            jobs.append((kind, f, tool, args.exclude, args.since))
    jobs.sort(key=lambda j: -os.path.getsize(j[1]))
    with Pool(max(1, min(6, (os.cpu_count() or 2) - 1))) as pool:
        results = pool.map(scan, jobs, chunksize=1)
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    kept = [r for r in results if not r[3]]
    files = collections.Counter(r[0] for r in kept)
    print(f"ログ: Claude {files['Claude']}件、Codex {files['Codex']}件。除外 {len(results) - len(kept)}件、"
          f"展開の道具が無く飛ばした {skipped}件、途中で読めなくなった {sum(r[6] for r in kept)}件、空 {sum(r[4] == 0 for r in kept)}件")
    count = collections.Counter((r[0], k, n) for r in kept for k, names in r[5].items() for n in names)
    print("数字は、その形の記録があるログの数\n\n| skill | Claude 一覧 | Claude 呼出 | Claude 読込 | Codex 一覧 | Codex 呼出 | Codex 読込 |\n|---|---|---|---|---|---|---|")
    for n in NAMES:
        row = [count[(k, c, n)] for k in ("Claude", "Codex") for c in ("一覧", "呼出", "読込")]
        if any(row):
            print(f"| {n} | " + " | ".join(map(str, row)) + " |")


if __name__ == "__main__":
    main()
