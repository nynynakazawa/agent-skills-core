"""skillの自動選択（hook）、MCPサーバー、参考サイトの取得、connectの検査。一時的なHOMEだけを使い、通信はしない。"""
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from http.client import HTTPMessage
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
os.environ["SKILLS_OVERLAY"] = "none"
sys.path.insert(0, str(ROOT))
import connect  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


drf = load("design_reference_fetch", ROOT / "design/workflow/reference-site-analysis/scripts/design_reference_fetch.py")
agent = load("agent_skills_under_test", ROOT / "tools/runtime/agent_skills.py")
MANIFEST = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
SAFE_PATH = "/usr/bin:/bin"  # 本物の claude と codex を動かさない


class Installed(unittest.TestCase):
    """一時的なHOMEに1回だけ入れ、テストごとに会話の番号を変えて使う。"""
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.home)
        for d in (".claude", ".codex", ".gemini/antigravity-cli"):
            (cls.home / d).mkdir(parents=True)
        cls.cli(cls, "apply")
        cls.cli(cls, "connect")
        cls.tools = cls.home / ".agents/skill-tools"

    def cli(self, *args, home=None, code=0, path=SAFE_PATH):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        r = subprocess.run([sys.executable, str(ROOT / "install.py"), *args], capture_output=True, text=True,
                           env={**env, "HOME": str(home or self.home), "PATH": path, "PYTHONIOENCODING": "utf-8"})
        # claudeのコマンドが無い環境では、Claude側のMCPだけが保留（3）になる
        if r.returncode not in (code, 3 if args[0] == "connect" else code):
            raise AssertionError(r.stdout[-3000:] + r.stderr)
        return r.stdout

    def hook(self, prompt, who="claude", event="prompt", session=None, home=None, **extra):
        home = home or self.home
        data = {"session_id": session or self.id(), "conversationId": session or self.id(), "prompt": prompt, "lastUserInput": prompt, **extra}
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        r = subprocess.run([sys.executable, "-I", str(self.tools / "agent_skills.py"), "hook", "--agent", who, "--event", event],
                           input=json.dumps(data).encode(), capture_output=True, env={**env, "HOME": str(home)})
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def text(self, *args, **kw):
        out = self.hook(*args, **kw)
        return out.get("hookSpecificOutput", {}).get("additionalContext", "")


class ChooseTest(Installed):
    CASES = {
        "駅前の美容室のLPを作りたい。色と余白の方針を出して": "site-app-design-workflow",
        "カフェのLP、いい感じに作り直したい": "site-app-design-workflow",
        "build a landing page for my bakery": "site-app-design-workflow",
        "修論の考察の章を書いて": "academic-writing",
        "この段落、読みにくいから直して": "japanese-writing",
        "英語のメールを自然に直して": "english-writing",
        "このAPIに攻撃されると危ない所がないか見てほしい": "security-audit",
        "npmの依存に危険な物がないか調べて": "supply-chain-risk-auditor",
        "高齢者の文字サイズの先行研究を3本探して": "literature-review",
        "テストが落ちてるから直して": "systematic-debugging",
        "ダッシュボードがAIっぽいから直して": "impeccable",
        "noteの記事を書いて": "article-writing",
        "このskill入れて安全？": "skill-scanner",
    }
    NOTHING = ("おはよう", "OKとだけ答えてください", "git statusを見せて", "この関数の名前を変えて", "サイトをデプロイして", "文字化けを直して",
               "3行目のtypoを直して", "この表をCSVにして", "")

    def test_the_right_skill_comes_first(self):
        index = json.loads((self.tools / "index.json").read_text(encoding="utf-8"))
        for prompt, want in self.CASES.items():
            with self.subTest(prompt):
                self.assertEqual([s["name"] for s, _ in agent.choose(prompt, index)][:1], [want])
        for prompt in self.NOTHING:
            with self.subTest(prompt):
                self.assertEqual(agent.choose(prompt, index), [])

    def test_pasted_text_does_not_choose(self):
        index = json.loads((self.tools / "index.json").read_text(encoding="utf-8"))
        pasted = '<pasted_content id="a">\n修論の考察を書く。脆弱性を点検する。\n</pasted_content id="a">'
        self.assertEqual(agent.choose("この内容で返信の候補を考えて\n" + pasted, index), [])
        self.assertTrue(agent.choose(pasted, index), "貼り付けだけの依頼なら、その中身で選ぶ")

    def test_body_is_given_once_per_conversation(self):
        first = self.text("修論の考察の章を書いて")
        self.assertIn('<skill name="academic-writing"', first)
        self.assertIn("japanese-tech-writing", first, "続けて読む物も示す")
        self.assertLessEqual(len(first), agent.LIMIT)
        self.assertEqual(self.text("修論の考察の章を書いて"), "")
        with self.subTest("別の種類の依頼が来たら、その本文を足す"):
            self.assertIn('<skill name="security-audit"', self.text("脆弱性を点検して"))
        with self.subTest("要約されたあとは、もう一度足す"):
            self.assertEqual(self.hook("", event="compact"), {})
            self.assertIn('<skill name="academic-writing"', self.text("修論の考察の章を書いて"))

    def test_every_body_fits(self):
        """長いskillでも上限を超えず、続きの場所を示す。"""
        cut = self.text("この段落、読みにくいから直して")
        self.assertLessEqual(len(cut), agent.LIMIT)
        line = int(cut.split("SKILL.md の")[-1].split("行目")[0])
        original = (self.home / ".agents/skills/japanese-writing/SKILL.md").read_text(encoding="utf-8").splitlines()
        self.assertTrue(original[line - 1].startswith("#"), original[line - 1])
        self.assertNotIn(original[line - 1], cut.split("<skill")[1])

    def test_each_tool_gets_its_own_shape(self):
        self.assertIn("academic-writing", self.text("修論の考察の章を書いて", "codex"))
        out = self.hook("修論の考察の章を書いて", "agy", invocationNum=0)
        self.assertEqual(list(out), ["injectSteps"])
        self.assertIn("academic-writing", out["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertEqual(self.hook("脆弱性を点検して", "agy", invocationNum=1), {}, "依頼の最初だけ足す")

    def test_named_skill_and_commands_are_left_alone(self):
        self.assertEqual(self.text("/review この画面のデザインを作って"), "")
        named = self.text("japanese-writing に従って、この文章を直して")
        self.assertIn("japanese-writing", named)
        self.assertNotIn("<skill name", named)

    def test_failure_never_stops_the_request(self):
        broken = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, broken)
        shutil.copy2(self.tools / "agent_skills.py", broken)
        for data in (b"", b"not json", b'{"prompt": "\xe4\xbf\xae\xe8\xab\x96\xe3\x82\x92\xe6\x9b\xb8\xe3\x81\x84\xe3\x81\xa6"}'):
            r = subprocess.run([sys.executable, "-I", str(broken / "agent_skills.py"), "hook", "--agent", "claude"], input=data, capture_output=True, env={"HOME": str(broken)})
            self.assertEqual((r.returncode, r.stdout), (0, b"{}"))
        command = json.loads((self.home / ".claude/settings.json").read_text())["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        missing = command.replace(str(self.tools), str(broken / "nothing"))
        self.assertNotEqual(command, missing)
        self.assertEqual(subprocess.run(["sh", "-c", missing], stdin=subprocess.DEVNULL).returncode, 0)

    def test_urls_with_secrets_are_not_opened(self):
        self.assertEqual(agent.urls_in("stripe.comみたいなLPにしたい。README.mdも見て"), ["https://stripe.com"])
        self.assertEqual(agent.urls_in("https://example.com/a?token=abc と https://u:p@example.com を参考に"), [])


class StopTest(Installed):
    ANSWER = "参考サイトの余白に合わせ、見出しは64px、色は#0a2540にします。"

    def stop(self, answer, who="claude", **extra):
        return self.hook("", who, event="stop", last_assistant_message=answer, **extra)

    def test_values_without_a_fetch_are_sent_back_once(self):
        self.assertEqual(self.stop(self.ANSWER), {}, "デザインの依頼でなければ何もしない")
        self.text("カフェのLPを作りたい")
        self.assertEqual(self.stop("近いと感じるサイトはありますか。"), {}, "ヒアリングは止めない")
        self.assertEqual(self.stop("参考サイトは未取得です。仮に64pxとします。"), {})
        self.assertEqual(self.stop(self.ANSWER, stop_hook_active=True), {})
        self.assertEqual(self.stop(self.ANSWER)["decision"], "block")
        self.assertEqual(self.stop(self.ANSWER), {}, "1つの会話で1回だけ")

    def test_a_fetch_in_the_log_is_enough(self):
        self.text("カフェのLPを作りたい")
        log = self.home / "log.jsonl"
        log.write_text('{"result": "取得ID: DRF-0123456789  状態: ok"}\n')
        self.assertEqual(self.stop(self.ANSWER, transcript_path=str(log)), {})

    def test_agy_reads_the_answer_from_the_log(self):
        self.hook("カフェのLPを作りたい", "agy", invocationNum=0)
        log = self.home / "agy.jsonl"
        log.write_text(json.dumps({"type": "PLANNER_RESPONSE", "content": self.ANSWER}, ensure_ascii=False) + "\n" + json.dumps({"type": "GENERIC", "content": "x"}) + "\n")
        self.assertEqual(self.hook("", "agy", event="stop", transcriptPath=str(log))["decision"], "continue")


class McpTest(Installed):
    def talk(self, *messages):
        data = b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n" for m in messages)
        r = subprocess.run([sys.executable, "-I", str(self.tools / "agent_skills.py"), "mcp"], input=data, capture_output=True, env={"HOME": str(self.home)})
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        return [json.loads(x) for x in r.stdout.splitlines()]

    def call(self, tool, **args):
        return self.talk({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})[0]["result"]

    def test_protocol(self):
        out = self.talk({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                        {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                        {"jsonrpc": "2.0", "id": 2, "method": "resources/list"}, b"broken", {"jsonrpc": "2.0", "id": 3, "method": "ping"})
        self.assertEqual([x["id"] for x in out], [0, 1, 2, None, 3])
        self.assertEqual(out[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in out[1]["result"]["tools"]], ["skill_search", "skill_read", "design_reference_fetch"])
        self.assertEqual((out[2]["error"]["code"], out[3]["error"]["code"]), (-32601, -32700))

    def test_tools(self):
        self.assertIn("security-audit", self.call("skill_search", request="脆弱性を点検して")["content"][0]["text"])
        body = self.call("skill_read", name="site-app-design-workflow")["content"][0]["text"]
        self.assertIn("references/resource-catalog.md", body)
        self.assertIn("用途別", self.call("skill_read", name="site-app-design-workflow", file="references/resource-catalog.md")["content"][0]["text"])
        for bad in (dict(name="site-app-design-workflow", file="../../../.claude/settings.json"), dict(name="../skills"), {}):
            self.assertTrue(self.call("skill_read", **bad)["isError"])
        self.assertIn("公開されていないアドレス", self.call("design_reference_fetch", url="http://127.0.0.1/")["content"][0]["text"])


class ConnectTest(unittest.TestCase):
    cli = Installed.cli

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        for d in (".claude", ".claude-homes/b", ".codex", ".codex-homes/b", ".gemini/antigravity-cli", ".gemini/config", "bin"):
            (self.home / d).mkdir(parents=True)
        self.before = {
            ".claude/settings.json": json.dumps({"model": "opus", "permissions": {"defaultMode": "bypassPermissions", "allow": ["WebSearch"]},
                                                 "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}, indent=2) + "\n",
            ".codex/config.toml": 'web_search = "live"\napproval_policy = "never"\n\n[mcp_servers.other]\ncommand = "x"\n',
            ".codex-homes/b/config.toml": 'web_search = "live"\n',
            ".gemini/config/mcp_config.json": json.dumps({"mcpServers": {"other": {"command": "x"}}}, indent=2) + "\n",
        }
        for rel, text in self.before.items():
            (self.home / rel).write_text(text)
        # claude mcp add-json / remove のまね
        fake = self.home / "bin/claude"
        fake.write_text(f"#!{sys.executable}\n" + '''import json, os, sys
p = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.environ["HOME"], ".claude.json")
d = json.load(open(p)) if os.path.exists(p) else {}
s = d.setdefault("mcpServers", {})
if sys.argv[2] == "remove": del s[sys.argv[5]]
else: s[sys.argv[5]] = json.loads(sys.argv[6])
json.dump(d, open(p, "w"))
''')
        fake.chmod(0o755)
        self.path = f"{self.home}/bin:{SAFE_PATH}"
        self.cli("apply")

    def read(self, rel):
        return json.loads((self.home / rel).read_text())

    def test_connect_twice_then_remove(self):
        dry = self.cli("connect", "--dry-run", path=self.path)
        self.assertIn("何も変更していない", dry)
        self.assertFalse((self.home / ".agents/skill-tools").exists())
        self.assertEqual({r: (self.home / r).read_text() for r in self.before}, self.before)
        self.cli("connect", path=self.path)
        s = self.read(".claude/settings.json")
        self.assertEqual((s["model"], s["permissions"]["defaultMode"], s["permissions"]["allow"]), ("opus", "bypassPermissions", ["WebSearch"]))
        self.assertEqual(s["hooks"]["Stop"][0]["hooks"][0]["command"], "mine")
        self.assertEqual(set(s["hooks"]), {"Stop", "UserPromptSubmit", "SessionStart"})
        for rel in (".claude.json", ".claude-homes/b/.claude.json"):
            self.assertIn("agent-skills", self.read(rel)["mcpServers"])
        for rel in (".codex/config.toml", ".codex-homes/b/config.toml"):
            self.assertTrue((self.home / rel).read_text().startswith(self.before[rel]))
        self.assertIn("agent-skills", self.read(".gemini/config/hooks.json"))
        self.assertEqual(set(self.read(".gemini/config/mcp_config.json")["mcpServers"]), {"other", "agent-skills"})
        saved = next((self.home / ".local/state/writing-design-skills/connect").iterdir())
        self.assertEqual((saved / ".codex__config.toml").read_text(), self.before[".codex/config.toml"])
        self.assertIn("変更なし", self.cli("connect", path=self.path))
        self.cli("connect", "--remove", path=self.path)
        self.assertEqual({r: (self.home / r).read_text() for r in self.before}, self.before)
        for rel in (".codex/hooks.json", ".gemini/config/hooks.json", ".claude-homes/b/settings.json", ".agents/skill-tools/index.json"):
            self.assertFalse((self.home / rel).exists(), rel)
        self.assertEqual(self.read(".claude.json")["mcpServers"], {})
        self.assertIn("変更なし", self.cli("connect", "--remove", path=self.path))

    def test_bootstrap_connects(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        for d in (".claude-homes", ".codex-homes"):  # skillの置き場が無い構成は、指示文が保留になる
            shutil.rmtree(self.home / d)
        run = [sys.executable, str(ROOT / "bootstrap.py"), "--no-roles", "--without", "impeccable"]
        env.update(HOME=str(self.home), PATH=self.path, PYTHONIOENCODING="utf-8")
        for extra, there in ((["--no-connect"], False), ([], True)):
            r = subprocess.run(run + extra, capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr)
            self.assertEqual((self.home / ".codex/hooks.json").exists(), there)

    def test_someone_elses_entry_is_kept(self):
        (self.home / ".codex/config.toml").write_text('[mcp_servers.agent-skills]\ncommand = "other"\n')
        (self.home / ".gemini/config/mcp_config.json").write_text('{"mcpServers": {"agent-skills": {"command": "other"}}}')
        (self.home / ".claude/settings.json").write_text("{broken")
        out = self.cli("connect", path=self.path, code=3)
        self.assertEqual(out.count("保留"), 3, out)
        self.assertEqual((self.home / ".codex/config.toml").read_text(), '[mcp_servers.agent-skills]\ncommand = "other"\n')
        self.assertEqual((self.home / ".claude/settings.json").read_text(), "{broken")

    def test_own_table_is_cut_out_of_the_middle(self):
        """Codexがあとから表を足しても、自分の表だけを抜く。"""
        a, mine, b = '[a]\nx = 1\n\n', f'[mcp_servers.agent-skills]\ncommand = "p"\nargs = ["{connect.SCRIPT}"]\n\n[mcp_servers.agent-skills.env]\nK = "v"\n', '# 次の表の説明\n[hooks.state."k"]\ntrusted_hash = "h"\n'
        self.assertEqual(connect.split_toml(a + mine + b), (a + b, mine))
        self.assertEqual(connect.split_toml(a + b), (a + b, ""))

    def test_apply_refreshes_the_index_only_where_connected(self):
        self.assertFalse((self.home / ".agents/skill-tools").exists())
        self.cli("connect", path=self.path)
        self.assertIn("impeccable", (self.home / ".agents/skill-tools/index.json").read_text())
        self.cli("apply", "--without", "impeccable")
        names = [s["name"] for s in self.read(".agents/skill-tools/index.json")["skills"]]
        self.assertNotIn("impeccable", names)


class FetchTest(unittest.TestCase):
    CSS = """@import url("more.css"); :root{--brand:#0A7; --space:8px} body{color:#111;background:rgb(255, 255, 255);font-family:"Noto Sans JP",sans-serif;font-size:16px}
    /* color:#bad */ .a{color:var(--brand);padding:var(--space) 24px;border-radius:12px;margin:0 auto} @media (min-width: 768px){.a{padding:24px}} @font-face{font-family:"Noto Sans JP";src:url(x.woff2)}"""
    HTML = """<html lang=ja><head><title>店</title><link rel=stylesheet href=/a.css><style>h1{font-size:40px}</style></head>
    <body><header><nav></nav></header><main><section class=hero><h1>髪を整える</h1></section></main><script>var x="<h2>no</h2>"</script></body></html>"""

    def setUp(self):
        self.cache = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.cache)
        self.sent = []
        self.site = {"https://a.example/robots.txt": (404, {}, b""), "https://a.example/": (200, {"Content-Type": "text/html; charset=utf-8"}, self.HTML.encode()),
                     "https://a.example/a.css": (200, {}, self.CSS.encode()), "https://a.example/more.css": (200, {}, b".b{gap:32px}")}
        for p in (mock.patch.dict(os.environ, DESIGN_REFERENCE_CACHE=self.cache), mock.patch.object(drf.Client, "once", self.once())):
            p.start()
            self.addCleanup(p.stop)

    def once(test):
        def once(self, url, limit):
            test.sent.append(url)
            status, headers, body = test.site.get(url, (404, {}, b""))
            h = HTTPMessage()
            for k, v in headers.items():
                h[k] = v
            return status, h, body
        return once

    def test_tokens_and_layout(self):
        r = drf.fetch("a.example")
        self.assertEqual((r["status"], r["title"], r["css"]["外部"]), ("ok", "店", ["https://a.example/a.css", "https://a.example/more.css"]))
        t = {k: dict(v) if isinstance(v, list) and v and isinstance(v[0], tuple) else v for k, v in r["tokens"].items()}
        self.assertEqual(t["色:文字"], {"#111111": 1, "#00aa77": 1})
        self.assertEqual(t["色:背景"], {"#ffffff": 1})
        self.assertEqual(t["余白"], {"8px": 1, "24px": 2, "32px": 1})
        self.assertEqual((t["角丸"], t["font-size"]), ({"12px": 1}, {"16px": 1, "40px": 1}))
        self.assertEqual((t["変数"]["--brand"], t["読み込む書体"]), ("#0A7", ["Noto Sans JP"]))
        self.assertEqual(r["layout"]["見出し"], [("h1", "髪を整える")])
        self.assertEqual([b[1] for b in r["layout"]["区画"]], ["header", "nav", "main", "section"])
        self.assertRegex(drf.report(r), r"DRF-[0-9a-f]{10}")
        with self.subTest("2回目は送らずに控えを返す"):
            n = len(self.sent)
            again = drf.fetch("https://a.example/")
            self.assertTrue(again["cached"])
            self.assertEqual((again["id"], len(self.sent)), (r["id"], n))
            self.assertIn("（控え）", drf.report(again))

    def test_ai_refusal_in_robots_sends_nothing_else(self):
        self.site["https://a.example/robots.txt"] = (200, {}, b"User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nUser-agent: ClaudeBot\nDisallow: /\n")
        r = drf.fetch("https://a.example/")
        self.assertEqual((r["status"], self.sent), ("refused", ["https://a.example/robots.txt"]))
        self.assertIn("claudebot", r["reason"])

    def test_known_browser_only_sites(self):
        for host in drf.BROWSER_ONLY:
            self.assertEqual(drf.fetch(f"https://www.{host}/")["status"], "refused")
        self.assertEqual(self.sent, [])
        catalog = (ROOT / "design/workflow/site-app-design-workflow/references/resource-catalog.md").read_text(encoding="utf-8")
        for host in drf.BROWSER_ONLY:
            self.assertIn(host, catalog)

    def test_refusal_is_not_retried(self):
        for status in (403, 429, 503):
            with self.subTest(status):
                self.sent.clear()
                url = f"https://a.example/{status}"
                self.site[url] = (status, {}, b"")
                self.assertEqual(drf.fetch(url)["status"], "refused")
                self.assertEqual(drf.fetch(url, refresh=True)["cached"], True)
                self.assertEqual(self.sent.count(url), 1)

    def test_stylesheet_host_that_refuses_is_asked_once(self):
        self.site["https://a.example/"] = (200, {}, b"".join(b"<link rel=stylesheet href=https://cdn.example/%d.css>" % i for i in range(5)))
        self.site.update({f"https://cdn.example/{i}.css": (403, {}, b"") for i in range(5)})
        r = drf.fetch("https://a.example/")
        self.assertEqual(sum("cdn.example" in u for u in self.sent), 2, "robots.txtと、最初の1件だけ")
        self.assertIn("CSSを1つも取れなかった", " ".join(r["notes"]))

    def test_redirect_is_checked_again(self):
        self.site["https://a.example/"] = (302, {"Location": "https://recent.design/x"}, b"")
        self.assertEqual(drf.fetch("https://a.example/")["status"], "refused")
        self.assertNotIn("https://recent.design/x", self.sent)

    def test_robots_rules(self):
        rules = "User-agent: *\nDisallow: /private\nAllow: /private/open$\nDisallow: /*.json\n"
        for path, refused in (("/", False), ("/private/a", True), ("/private/open", False), ("/a.json", True)):
            self.assertEqual(bool(drf.refused_by_robots(rules, path)), refused, path)
        self.assertTrue(drf.refused_by_robots("User-agent: *\nContent-Signal: search=yes, ai-input=no\nAllow: /", "/"))
        self.assertFalse(drf.refused_by_robots("User-agent: GPTBot\nDisallow: /search\n", "/"))

    def test_private_addresses_and_odd_urls(self):
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:192.168.0.1", "100.64.0.1"):
            info = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443)), (socket.AF_INET, 1, 6, "", (ip, 443))]
            with self.subTest(ip), mock.patch.object(socket, "getaddrinfo", return_value=info), self.assertRaises(drf.Stop):
                drf.public_address("x.example", 443)
        for url in ("file:///etc/passwd", "ftp://a.example", "https://u:p@a.example/", "https://a.example:8080/", "http://", "https://[bad"):
            self.assertEqual(drf.fetch(url)["status"], "failed", url)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
