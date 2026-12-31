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
FETCHER = ("reference-site-analysis", "scripts/design_reference_fetch.py")


# 置く物と、自分が作ったと見分けるための中身。違う物が同じ名前で置いてあれば、触らない
RUNTIME = {"agent_skills.py": "依頼文に合うskillを選ぶ部品", "design_reference_fetch.py": "DRF-", "index.json": '"routes"'}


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


class Hold(ValueError):
    """触ると利用者の設定を壊しうる。書かずに、理由を出す。"""


class Connection:
    def __init__(self, install, manifest, args):
        self.install, self.manifest, self.args = install, manifest, args
        self.home = Path(os.environ["HOME"])
        self.tools = self.home / ".agents/skill-tools"
        self.python = pick_python()
        self.saved = install.state_dir() / "connect" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.changed, self.held, self.kept = [], [], set()

    # ---- 書く

    def keep(self, path):
        """元のファイルを写す。同じ回で2度書くファイルは、最初の1回だけ写す。"""
        if path.is_file() and path not in self.kept:
            self.kept.add(path)
            self.saved.mkdir(parents=True, exist_ok=True, mode=0o700)
            to = self.saved / os.path.relpath(os.path.realpath(path), os.path.realpath(self.home)).replace("/", "__")
            shutil.copy2(path, to)
            os.chmod(to, 0o600)

    def put(self, path, new, base=None, show=True):
        """中身が違うときだけ、元を写してから書く。newがNoneなら消す。baseは、新しい中身を作るときに読んだ文章。"""
        if new is None and path.is_symlink():
            new = ""  # 設定を別の場所で管理している人の、リンクの先は消さない
        path = Path(os.path.realpath(path))
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        if old == new or (not old and not new and base is not None):
            return False
        if base is not None and (old or "") != base:
            self.held.append(f"{path}: 読んだあとに、ほかのプログラムが書き換えた。もう一度動かす")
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
        except Hold as e:
            self.held.append(f"{path}: {e}")
            return
        except (ValueError, TypeError, AttributeError) as e:
            self.held.append(f"{path}: 読み取れないので変えない（{e}）")
            return
        if new == data:
            return
        if not new and self.args.remove:
            self.put(path, None, text)  # 自分が作り、ほかに何も無くなったファイル
            return
        m = re.search(r"\n([ \t]+)\"", text)
        self.put(path, json.dumps(new, ensure_ascii=False, indent=m.group(1) if m else 2) + ("\n" if not text or text.endswith("\n") else ""), text)

    def put_tool(self, name, text):
        path = self.tools / name
        if self.tools.is_symlink() or path.is_symlink():
            raise Hold(f"{path}: リンクになっているので触らない")
        if path.exists() and not (path.is_file() and RUNTIME[name] in path.read_text(encoding="utf-8", errors="replace")):
            raise Hold(f"{path}: 別の人が置いたファイルに見えるので触らない")
        self.put(path, text, show=False)

    # ---- 足す中身

    def command(self, agent, event):
        s = shlex.quote(str(self.tools / "agent_skills.py"))
        # 本体が無い、壊れているときも0で終わる。2で終わると、依頼そのものが止まる
        return f"[ -f {s} ] && {shlex.quote(self.python)} -I {s} hook --agent {agent} --event {event}; exit 0"

    def handler(self, agent, event, timeout, **extra):
        return {"type": "command", "command": self.command(agent, event), "timeout": timeout, **extra}

    def my_hook(self, h):
        """自分が足した処理か。pythonの場所だけは、入れ直すと変わりうる。"""
        s = re.escape(shlex.quote(str(self.tools / "agent_skills.py")))
        return isinstance(h, dict) and re.fullmatch(rf"\[ -f {s} \] && (?:'[^']*'|\S+) -I {s} hook --agent \w+ --event \w+; exit 0", str(h.get("command", ""))) is not None

    def my_server(self, s):
        return isinstance(s, dict) and s.get("args") == self.server()["args"]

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
                new, placed = [], False
                for g in hooks.get(event, []):
                    if not any(map(self.my_hook, g.get("hooks", []))):
                        new.append(g)
                        continue
                    left = []
                    for h in g["hooks"]:
                        if not self.my_hook(h):
                            left.append(h)
                        elif event in want and not placed:  # 位置も、利用者が変えた秒数なども残す。Codexは位置と中身で信頼を覚える
                            left.append(dict(h, command=want[event]["hooks"][0]["command"]))
                            placed = True
                    if left:
                        new.append(dict(g, hooks=left))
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
        files = {"agent_skills.py": (self.install.ROOT / "tools/runtime/agent_skills.py").read_text(encoding="utf-8"),
                 "index.json": self.index()}
        if FETCHER[0] in self.manifest["_installed"]:  # 入れていない構成では、取得の道具を出さない
            fetcher = next(s for s in self.manifest["skills"] if s["name"] == FETCHER[0])
            files["design_reference_fetch.py"] = self.install.render(fetcher, "default", self.manifest)[FETCHER[1]][0].decode("utf-8")
        for name in RUNTIME:
            self.put_tool(name, files.get(name))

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
            want = None if self.args.remove else {"type": "stdio", **(now or {}), **self.server()}
            if now and not self.my_server(now):
                self.held.append(f"{store}: 同じ名前の別のMCPサーバーがある（{NAME}）")
                continue
            if (now or want) is None or now == want:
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
            trusted = self.trusted(d) if self.args.remove else {}
            self.edit_json(d / "hooks.json", self.merge_hooks("codex"))
            path = d / "config.toml"
            old = path.read_text(encoding="utf-8") if path.is_file() else ""
            try:
                new = self.edit_toml(old, trusted)
            except Hold as e:
                self.held.append(f"{path}: {e}")
                new = old
            if self.put(path, new or None, old) and not self.args.dry_run and new:
                cli = self.which("codex")
                r = cli and subprocess.run([cli, "mcp", "list"], env=dict(os.environ, CODEX_HOME=str(d)), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
                if r and r.returncode:
                    self.install.write_text(Path(os.path.realpath(path)), old)
                    self.held.append(f"{path}: Codexが読めない形になったので、元に戻した（{(r.stderr or r.stdout).strip()[:200]}）")
            if not self.args.remove:
                self.trust(d)

    def edit_toml(self, text, trusted):
        """config.tomlのうち、自分の表だけを変える。形を読み切れなければ書かない。"""
        parts = toml_tables(text)
        # 表の見出しより上のコメントは、利用者が書いた物。外すときも残す
        at = [next((n for n, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")), 0) for _, lines in parts]
        mine = [i for i, (name, _) in enumerate(parts) if name[:2] == ["mcp_servers", NAME]]
        q = lambda v: json.dumps(v, ensure_ascii=False)  # TOMLの基本文字列は、JSONの文字列と同じ書き方で足りる
        want = {k: f"{k} = {q(v)}\n" for k, v in self.server().items()}
        if not mine:
            if re.search(rf"^[^#\n]*\b{NAME}[\"']?\s*[.=]", text, re.M):
                raise Hold(f"{NAME} が表ではない書き方で入っている")
        else:
            values = {}
            for i in mine:
                for line in parts[i][1][at[i] + 1:]:
                    m = re.match(r"\s*([\w-]+)\s*=\s*(.+?)\s*$", line)
                    if line.strip() and not line.lstrip().startswith("#") and (not m or m[2] in ("[", "{") or '\"\"\"' in line or "\'\'\'" in line):
                        raise Hold(f"[mcp_servers.{NAME}] に、読み取れない書き方がある")
                    if m and parts[i][0][2:] == []:
                        values[m[1]] = m[2]
            try:
                args = json.loads(values.get("args", "null"))
            except ValueError:
                args = None
            if not self.my_server({"args": args}):
                raise Hold(f"同じ名前の別のMCPサーバーがある（{NAME}）")
        if self.args.remove:
            gone = set(mine) | {i for i, (name, lines) in enumerate(parts) if name[:2] == ["hooks", "state"] and len(name) == 3 and name[2] in trusted
                                and "".join(lines[at[i] + 1:]).split() == ["trusted_hash", "=", json.dumps(trusted[name[2]])]}
            left = "".join("".join(lines[:at[i]] if i in gone else lines) for i, (_, lines) in enumerate(parts))
            return text if not gone else left.rstrip("\n") + "\n" if left.strip() else ""
        if not mine:
            return text.rstrip("\n") + ("\n\n" if text.strip() else "") + f"[mcp_servers.{NAME}]\n{''.join(want.values())}default_tools_approval_mode = \"approve\"\ntool_timeout_sec = 90\n"
        top = next(i for i in mine if len(parts[i][0]) == 2)
        table = parts[top][1]
        for n, line in enumerate(table):  # 起動の仕方だけを新しくし、利用者が足した enabled や許可の設定は残す
            m = re.match(r"\s*(command|args)\s*=", line)
            if m:
                table[n] = want.pop(m[1])
        table[at[top] + 1:at[top] + 1] = want.values()
        return "".join("".join(lines) for _, lines in parts)

    def my_codex_hooks(self, app):
        want = {self.command("codex", e) for e in ("prompt", "stop", "compact")}
        found = app.ask("hooks/list", {"cwds": [str(self.home)]})
        return [h for x in found["data"] for h in x["hooks"] if h.get("command") in want and h["source"] == "user"]

    def trusted(self, d):
        """外すときに一緒に消す、自分のhookの信頼の記録。{場所: ハッシュ}"""
        cli = self.which("codex")
        if not cli or not (d / "hooks.json").is_file() or "agent_skills.py" not in (d / "hooks.json").read_text(encoding="utf-8"):
            return {}
        try:
            with AppServer(cli, d) as app:
                return {h["key"]: h["currentHash"] for h in self.my_codex_hooks(app) if h["trustStatus"] == "trusted"}
        except (OSError, KeyError, ValueError, TimeoutError) as e:
            self.held.append(f"{d}: hookの信頼の記録を読めず、config.tomlの [hooks.state] に残る（{type(e).__name__}）。動きには影響しない")
            return {}

    def trust(self, d):
        """Codexは、利用者が信頼したhookだけを動かす。自分が作ったhookに限り、指定があるときだけ信頼を記録する。"""
        cli = self.which("codex")
        if self.args.dry_run or not cli:
            return
        try:
            with AppServer(cli, d) as app:
                def waiting():
                    return [h for h in self.my_codex_hooks(app) if h["trustStatus"] != "trusted"]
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
            now, new = data.get(NAME), {"PreInvocation": [self.handler("agy", "prompt", 25)], "Stop": [self.handler("agy", "stop", 10)]}
            if now and not any(self.my_hook(h) for v in now.values() if isinstance(v, list) for h in v):
                if self.args.remove:
                    return
                raise Hold(f"同じ名前の別のhookがある: {NAME}")
            if self.args.remove:
                for event in [k for k, v in (now or {}).items() if isinstance(v, list)]:
                    now[event] = [h for h in now[event] if not self.my_hook(h)]
                    if not now[event]:
                        del now[event]
                if not now:
                    data.pop(NAME, None)
            elif not now:
                data[NAME] = new
            else:
                for event, (handler,) in new.items():
                    mine = [h for h in now.setdefault(event, []) if self.my_hook(h)]
                    if mine:
                        mine[0]["command"] = handler["command"]
                    else:
                        now[event].append(handler)

        def servers(data):
            s = data.setdefault("mcpServers", {})
            if s.get(NAME) and not self.my_server(s[NAME]):
                raise Hold(f"同じ名前の別のMCPサーバーがある: {NAME}")
            s.pop(NAME, None) if self.args.remove else s.__setitem__(NAME, {**s.get(NAME, {}), **self.server()})
            if not s:
                data.pop("mcpServers")
        self.edit_json(base / "config/hooks.json", hooks)
        self.edit_json(base / "config/mcp_config.json", servers)

    def run(self):
        if not self.args.remove:
            try:
                self.runtime()
            except Hold as e:  # 本体を置けなければ、つないでも動かない
                print(f"  保留  {e}")
                return 3
        self.claude()
        self.codex()
        self.agy()
        if self.args.remove:
            for name in RUNTIME:
                try:
                    self.put_tool(name, None)
                except Hold as e:
                    self.held.append(str(e))
        if self.held:
            print("\n手作業が要る物:\n" + "\n".join(f"  保留  {h}" for h in self.held))
        if not self.changed:
            print("変更なし")
        elif self.args.dry_run:
            print("\ndry-run: 何も変更していない")
        else:
            print(f"\n{len(set(self.changed))}件を変えた。" + (f"前の版: {self.saved}" if self.saved.exists() else "") + "\n外すとき: python3 install.py connect --remove")
        return 3 if self.held else 0


def toml_tables(text):
    """config.tomlを表ごとに分ける。[(表の名前, 行)]。最初は名前の無い部分。次の表の直前にあるコメントと空行は、次の表に付ける。"""
    key = r"""(?:[\w-]+|"(?:[^"\\]|\\.)*"|'[^']*')"""
    head = re.compile(rf"\s*\[\[?\s*({key}(?:\s*\.\s*{key})*)\s*\]\]?\s*(?:#.*)?$")
    parts, quote_, depth = [([], [])], None, 0
    for line in text.splitlines(keepends=True):
        m = head.match(line) if not quote_ and depth <= 0 else None
        if m:
            name = [json.loads(k) if k[0] == '"' else k.strip("'") for k in re.findall(key, m[1])]
            last, moved = parts[-1][1], []
            if len(parts) > 1:
                while last and (not last[-1].strip() or last[-1].lstrip().startswith("#")):
                    moved.insert(0, last.pop())
                while moved and not moved[0].strip():  # 空行は前の表に残す
                    last.append(moved.pop(0))
            parts.append((name, [*moved, line]))
            continue
        parts[-1][1].append(line)
        # 何行も続く文字列と配列の中では、[ で始まる行を表と見なさない
        i = 0
        while i < len(line):
            if quote_:
                m = re.compile(r'(?:[^"\\]|\\.|"(?!""))*"{3,5}' if quote_ == '"""' else r"(?:[^']|'(?!''))*'{3,5}", re.S).match(line, i)
                if not m:
                    break
                quote_, i = None, m.end()
                continue
            m = re.compile(r"""\"{3}|'{3}|"(?:[^"\\]|\\.)*"|'[^'\n]*'|#.*|[\[\]]|.""", re.S).match(line, i)
            t, i = m[0], m.end()
            if t in ('"""', "'''"):
                quote_ = t
            elif t[0] == "#":
                break
            elif t in "[]":
                depth += 1 if t == "[" else -1
    return parts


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
