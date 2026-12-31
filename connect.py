"""install.py connect の本体。skillの自動選択（hook）と、道具（MCPサーバー）を、Claude Code、Codex、agyにつなぐ。

置く物:
  ~/.agents/skill-tools/                  本体、取得の道具、入れたskillの索引
  Claude Code  settings.json のhooks、利用者設定のMCPサーバー（claude mcp add-json で登録する）
  Codex        hooks.json、config.toml の [mcp_servers.agent-skills]
  agy          ~/.gemini/config/ の hooks.json と mcp_config.json
書き換える前のファイルは ~/.local/state/writing-design-skills/connect/<日時>/ に写す。ほかの項目には触らない。
"""
import copy
import datetime
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
from pathlib import Path

NAME = "agent-skills"
SCRIPT = "skill-tools/agent_skills.py"  # この文字列があれば、自分が足した物と見なす


def pick_python():
    """アプリから起動されても見つかり、更新で場所が変わらないpythonを選ぶ。"""
    for p in ("/usr/bin/python3", sys.executable):
        try:
            if subprocess.run([p, "-I", "-c", "import sys, ssl; sys.exit(sys.version_info < (3, 8))"], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=20).returncode == 0:
                return p
        except (OSError, subprocess.TimeoutExpired):
            pass
    return sys.executable


def ours(value):
    return SCRIPT in json.dumps(value, ensure_ascii=False)


class Connection:
    def __init__(self, install, manifest, args):
        self.install, self.manifest, self.args = install, manifest, args
        self.home = Path(os.environ["HOME"])
        self.tools = self.home / ".agents/skill-tools"
        self.python = pick_python()
        self.saved = install.state_dir() / "connect" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.changed, self.held = [], []

    # ---- 書く

    def keep(self, path):
        if path.is_file():
            self.saved.mkdir(parents=True, exist_ok=True, mode=0o700)
            to = self.saved / os.path.relpath(os.path.realpath(path), os.path.realpath(self.home)).replace("/", "__")
            shutil.copy2(path, to)
            os.chmod(to, 0o600)

    def put(self, path, new, show=True):
        """中身が違うときだけ、元を写してから書く。newがNoneなら消す。"""
        path = Path(os.path.realpath(path))
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        if old == new:
            return False
        if show:
            print("\n".join(difflib.unified_diff((old or "").splitlines(), (new or "").splitlines(), str(path), str(path) + "（新）", lineterm="", n=1)))
        else:
            print(f"  {'更新' if old is not None and new is not None else '追加' if new is not None else '撤去'}  {path}")
        self.changed.append(str(path))
        if not self.args.dry_run:
            self.keep(path)
            if new is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                self.install.write_text(path, new)
        return True

    def edit_json(self, path, change):
        """JSONのうち、changeが直した所だけを変える。読めないファイルには触らない。"""
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        try:
            data = json.loads(text) if text.strip() else {}
            if not isinstance(data, dict):
                raise ValueError("一番外側が { } ではない")
            new = copy.deepcopy(data)
            change(new)
        except (ValueError, TypeError, AttributeError) as e:
            self.held.append(f"{path}: 読み取れないので変えない（{e}）")
            return
        if new == data:
            return
        if not new and self.args.remove:
            self.put(path, None)  # 自分が作り、ほかに何も無くなったファイル
            return
        m = re.search(r"\n([ \t]+)\"", text)
        self.put(path, json.dumps(new, ensure_ascii=False, indent=m.group(1) if m else 2) + ("\n" if not text or text.endswith("\n") else ""))

    # ---- 足す中身

    def command(self, agent, event):
        s = shlex.quote(str(self.tools / "agent_skills.py"))
        # 本体が無い、壊れているときも0で終わる。2で終わると、依頼そのものが止まる
        return f"[ -f {s} ] && {shlex.quote(self.python)} -I {s} hook --agent {agent} --event {event}; exit 0"

    def handler(self, agent, event, timeout, **extra):
        return {"type": "command", "command": self.command(agent, event), "timeout": timeout, **extra}

    def server(self):
        return {"command": self.python, "args": ["-I", str(self.tools / "agent_skills.py"), "mcp"]}

    def merge_hooks(self, agent):
        """Claude CodeとCodexの、出来事 → 組 → 処理 の形に合わせる。"""
        want = {} if self.args.remove else {
            "UserPromptSubmit": {"hooks": [self.handler(agent, "prompt", 25, **({"additionalContextLimit": 10000} if agent == "codex" else {}))]},
            "Stop": {"hooks": [self.handler(agent, "stop", 10)]},
            "SessionStart": {"matcher": "compact|clear", "hooks": [self.handler(agent, "compact", 10)]}}

        def change(data):
            hooks = data.setdefault("hooks", {})
            for event in list(dict.fromkeys([*hooks, *want])):
                old = hooks.get(event, [])
                new, placed = [], False
                for g in old:
                    if not ours(g):
                        new.append(g)
                        continue
                    others = [h for h in g.get("hooks", []) if not ours(h)]
                    if others:
                        new.append(dict(g, hooks=others))
                    elif event in want and not placed:  # 位置を変えない。Codexは位置と中身で信頼を覚える
                        new.append(want[event])
                        placed = True
                if event in want and not placed:
                    new.append(want[event])
                if new:
                    hooks[event] = new
                else:
                    hooks.pop(event, None)
            if not hooks:
                data.pop("hooks")
        return change

    # ---- 道具の本体

    def index(self):
        inst, names = self.install, self.manifest["_installed"]
        skills = []
        for s in self.manifest["skills"]:
            if s["name"] in names:
                text = inst.render(s, "default", self.manifest)["SKILL.md"][0].decode("utf-8")
                skills.append(dict(name=s["name"], when=s["when"], description=inst.frontmatter(text).get("description", "").strip("\"'")[:600],
                                   triggers=s.get("triggers", []), triggers_not=s.get("triggers_not", [])))
        routes = [dict(task=r["task"], skills=[n for n in r["skills"] if n in names], note=r.get("note", ""))
                  for r in self.manifest["routes"] if r["skills"][0] in names]
        return json.dumps({"skills": skills, "routes": routes}, ensure_ascii=False, indent=1) + "\n"

    def runtime(self):
        fetcher = next(s for s in self.manifest["skills"] if s["name"] == "reference-site-analysis")
        files = {"agent_skills.py": (self.install.ROOT / "tools/runtime/agent_skills.py").read_text(encoding="utf-8"),
                 "design_reference_fetch.py": self.install.render(fetcher, "default", self.manifest)["scripts/design_reference_fetch.py"][0].decode("utf-8"),
                 "index.json": self.index()}
        for name, text in files.items():
            self.put(self.tools / name, text, show=False)

    # ---- 道具ごと

    def homes(self, main, others):
        seen = {}
        for d in [self.home / main, *sorted(self.home.glob(others))]:
            if d.is_dir():
                seen.setdefault(os.path.realpath(d), d)
        return list(seen.values())

    def which(self, name):
        return shutil.which(name) or next((str(p) for p in (self.home / ".local/bin" / name, Path("/opt/homebrew/bin") / name) if os.access(p, os.X_OK)), None)

    def claude(self):
        for d in self.homes(".claude", ".claude-homes/*"):
            self.edit_json(d / "settings.json", self.merge_hooks("claude"))
            main = d == self.home / ".claude"
            store = self.home / ".claude.json" if main else d / ".claude.json"
            try:
                now = json.loads(store.read_text(encoding="utf-8")).get("mcpServers", {}).get(NAME) if store.is_file() else None
            except ValueError:
                self.held.append(f"{store}: 読み取れないので変えない")
                continue
            want = None if self.args.remove else dict(self.server(), type="stdio")
            if now and not ours(now):
                self.held.append(f"{store}: 同じ名前の別のMCPサーバーがある（{NAME}）")
                continue
            if (now or want) is None or (now and want and all(now.get(k) == v for k, v in want.items())):
                continue
            cli = self.which("claude")
            if not cli:
                self.held.append(f"{store}: claude コマンドが無いので、MCPサーバーを登録できない")
                continue
            print(f"  {'撤去' if want is None else '更新' if now else '追加'}  MCPサーバー {NAME}（{store}）")
            self.changed.append(str(store))
            if self.args.dry_run:
                continue
            # 起動中のClaude Codeも書くファイルなので、直接は書かず、本体のコマンドに任せる
            env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
            if not main:
                env["CLAUDE_CONFIG_DIR"] = str(d)
            self.keep(store)
            for cmd in ([["mcp", "remove", "-s", "user", NAME]] if now else []) + ([["mcp", "add-json", "-s", "user", NAME, json.dumps(want)]] if want else []):
                r = subprocess.run([cli, *cmd], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
                if r.returncode:
                    self.held.append(f"{store}: 登録できない（{(r.stderr or r.stdout).strip()[:200]}）")
                    break

    def codex(self):
        for d in self.homes(".codex", ".codex-homes/*"):
            self.edit_json(d / "hooks.json", self.merge_hooks("codex"))
            path = Path(os.path.realpath(d / "config.toml"))
            old = path.read_text(encoding="utf-8") if path.is_file() else ""
            rest, mine = split_toml(old)
            if mine and SCRIPT not in mine:
                self.held.append(f"{path}: 同じ名前の別のMCPサーバーがある（{NAME}）")
                continue
            q = json.dumps  # TOMLの基本文字列は、JSONの文字列と同じ書き方で足りる
            s = self.server()
            block = "" if self.args.remove else (f"[mcp_servers.{NAME}]\ncommand = {q(s['command'], ensure_ascii=False)}\nargs = {q(s['args'], ensure_ascii=False)}\n"
                                                 "default_tools_approval_mode = \"approve\"\ntool_timeout_sec = 90\n")
            if mine.strip() == block.strip():
                pass
            else:
                new = rest.rstrip("\n") + ("\n\n" if rest.strip() and block else "\n" if rest.strip() else "") + block
                self.put(path, new or None)
                cli = self.which("codex")
                if cli and not self.args.dry_run and block:
                    r = subprocess.run([cli, "mcp", "get", NAME], env=dict(os.environ, CODEX_HOME=str(d)), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
                    if r.returncode:
                        self.install.write_text(path, old)
                        self.held.append(f"{path}: Codexが読めない形になったので、元に戻した（{(r.stderr or r.stdout).strip()[:200]}）")
            if not self.args.remove:
                self.trust(d)

    def trust(self, d):
        """Codexは、利用者が信頼したhookだけを動かす。自分が作ったhookに限り、指定があるときだけ信頼を記録する。"""
        cli = self.which("codex")
        if self.args.dry_run or not cli:
            return
        want = {self.command("codex", e) for e in ("prompt", "stop", "compact")}
        try:
            with AppServer(cli, d) as app:
                def waiting():
                    found = app.ask("hooks/list", {"cwds": [str(self.home)]})
                    return [h for x in found["data"] for h in x["hooks"] if h.get("command") in want and h["source"] == "user" and h["trustStatus"] != "trusted"]
                todo = waiting()
                if todo and self.args.trust_codex_hooks:
                    self.keep(Path(os.path.realpath(d / "config.toml")))
                    app.ask("config/batchWrite", {"edits": [{"keyPath": "hooks.state", "mergeStrategy": "upsert",
                                                            "value": {h["key"]: {"trusted_hash": h["currentHash"]} for h in todo}}]})
                    print(f"  信頼  {len(todo)}件のhookをCodexに記録した（{d}）")
                    self.changed.append(str(d / "config.toml"))
                    todo = waiting()
                if todo:
                    self.held.append(f"{d}: hookが{len(todo)}件、信頼待ちで動かない。Codexで /hooks を開いて中身を見て信頼するか、--trust-codex-hooks を付けて動かし直す")
        except (OSError, KeyError, ValueError, TimeoutError) as e:
            self.held.append(f"{d}: hookの信頼を確かめられない（{type(e).__name__}: {str(e)[:160]}）。Codexで /hooks を開く")

    def agy(self):
        base = self.home / ".gemini"
        if not (base / "antigravity-cli").is_dir():
            return

        def hooks(data):
            if self.args.remove:
                if ours(data.get(NAME, {})):
                    del data[NAME]
            elif data.get(NAME) and not ours(data[NAME]):
                raise ValueError(f"同じ名前の別のhookがある: {NAME}")
            else:
                data[NAME] = {"PreInvocation": [self.handler("agy", "prompt", 25)], "Stop": [self.handler("agy", "stop", 10)]}

        def servers(data):
            s = data.setdefault("mcpServers", {})
            if s.get(NAME) and not ours(s[NAME]):
                raise ValueError(f"同じ名前の別のMCPサーバーがある: {NAME}")
            s.pop(NAME, None) if self.args.remove else s.__setitem__(NAME, self.server())
            if not s:
                data.pop("mcpServers")
        self.edit_json(base / "config/hooks.json", hooks)
        self.edit_json(base / "config/mcp_config.json", servers)

    def run(self):
        if not self.args.remove:
            self.runtime()
        self.claude()
        self.codex()
        self.agy()
        if self.args.remove:
            for name in ("agent_skills.py", "design_reference_fetch.py", "index.json"):
                self.put(self.tools / name, None, show=False)
        if self.held:
            print("\n手作業が要る物:\n" + "\n".join(f"  保留  {h}" for h in self.held))
        if not self.changed:
            print("変更なし")
        elif self.args.dry_run:
            print("\ndry-run: 何も変更していない")
        else:
            print(f"\n{len(set(self.changed))}件を変えた。" + (f"前の版: {self.saved}" if self.saved.exists() else "") + "\n外すとき: python3 install.py connect --remove")
        return 3 if self.held else 0


def split_toml(text):
    """config.tomlから、自分の表だけを抜く。(残り, 自分の表)。次の表の前にあるコメントは残す。"""
    head = re.compile(r"\s*\[+\s*mcp_servers\s*\.\s*\"?" + re.escape(NAME) + r"\"?\s*[.\]]")
    rest, mine, inside = [], [], False
    for line in text.splitlines(keepends=True):
        if re.match(r"\s*\[", line) and (not inside or not line.lstrip().startswith("[\"")):
            inside = bool(head.match(line))
        elif inside and line.lstrip().startswith("#"):
            inside = False
        (mine if inside else rest).append(line)
    return "".join(rest), "".join(mine)


class AppServer:
    """codex app-server と話す。hookの一覧と信頼の記録は、Codex自身の画面（/hooks）と同じ入口を使う。"""

    def __init__(self, cli, home):
        self.p = subprocess.Popen([cli, "app-server"], env=dict(os.environ, CODEX_HOME=str(home)), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.n = 0
        self.timer = threading.Timer(40, self.p.kill)  # 返事が無いまま待ち続けない
        self.timer.start()

    def __enter__(self):
        self.ask("initialize", {"clientInfo": {"name": NAME, "version": "1.0.0"}})
        self.send({"method": "initialized"})
        return self

    def __exit__(self, *_):
        self.timer.cancel()
        self.p.kill()
        self.p.wait()
        self.p.stdin.close()
        self.p.stdout.close()

    def send(self, msg):
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()

    def ask(self, method, params):
        self.n += 1
        self.send({"id": self.n, "method": method, "params": params})
        for line in self.p.stdout:
            d = json.loads(line)
            if d.get("id") == self.n and "method" not in d:
                if "error" in d:
                    raise ValueError(d["error"].get("message", "error"))
                return d["result"]
        raise TimeoutError(f"codex app-server が {method} に答えない")


def run(install, manifest, args):
    return Connection(install, manifest, args).run()


def refresh(install, manifest, args):
    """applyのあと、つないである端末だけ、道具と索引を今のskillに合わせる。設定には触らない。"""
    if (Path(os.environ["HOME"]) / ".agents/skill-tools/index.json").is_file():
        c = Connection(install, manifest, args)
        c.runtime()
