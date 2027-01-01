"""skillの自動選択（hook）、MCPサーバー、参考サイトの取得、connectの検査。一時的なHOMEだけを使い、通信はしない。"""
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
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


def fake_claude(folder):
    # claude mcp add-json / remove のまね
    fake = folder / "claude"
    fake.write_text(f"#!{sys.executable}\n" + '''import json, os, sys
p = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.environ["HOME"], ".claude.json")
d = json.load(open(p)) if os.path.exists(p) else {}
s = d.setdefault("mcpServers", {})
if sys.argv[2] == "remove": del s[sys.argv[5]]
else: s[sys.argv[5]] = json.loads(sys.argv[6])
json.dump(d, open(p, "w"))
''')
    fake.chmod(0o755)


class Installed(unittest.TestCase):
    """一時的なHOMEに1回だけ入れ、テストごとに会話の番号を変えて使う。"""
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.home)
        for d in (".claude", ".codex", ".gemini/antigravity-cli", "bin"):
            (cls.home / d).mkdir(parents=True)
        fake_claude(cls.home / "bin")
        cls.cli(cls, "apply")
        cls.cli(cls, "connect", path=f"{cls.home}/bin:{SAFE_PATH}")
        cls.tools = cls.home / ".agents/skill-tools"

    def cli(self, *args, home=None, code=0, path=SAFE_PATH):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        r = subprocess.run([sys.executable, str(ROOT / "install.py"), *args], capture_output=True, text=True,
                           env={**env, "HOME": str(home or self.home), "PATH": path, "PYTHONIOENCODING": "utf-8"})
        if r.returncode != code:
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
        "noteを書いて": "article-writing",
        "このskill入れて安全？": "skill-scanner",
        "https://example.com の配色を教えて": "reference-site-analysis",
        "build a web app": "site-app-design-workflow",
        "この文章、単調でおもしろくない": "cognitive-rhythm-writing",
    }
    NOTHING = ("おはよう", "OKとだけ答えてください", "git statusを見せて", "この関数の名前を変えて", "サイトをデプロイして", "文字化けを直して",
               "3行目のtypoを直して", "この表をCSVにして", "ソートが単調増加か確認して", "文字列の変換案を出して", "goal-note が出た。直して", "")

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
        self.assertEqual(agent.choose("要約して\n```\n修論の考察を書く\n```", index), [], "短くても、本人の言葉だけで選ぶ")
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
            self.assertIn('<skill name="security-audit"', self.text("", event="compact", source="compact"), "最後に使った物を、すぐに戻す")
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

    def test_only_the_given_body_counts_as_given(self):
        """2つ選ばれて片方の本文だけ渡したら、もう片方は次の依頼で渡す。"""
        ask = "stripe.comみたいなLPを作りたい。サイトは開かないで"
        first = self.text(ask)
        self.assertIn('<skill name="reference-site-analysis"', first)
        self.assertIn('<skill name="site-app-design-workflow"', self.text("カフェのLPを作りたい"))
        self.assertEqual(self.text("カフェのLPを作りたい"), "")

    def test_without_a_session_nothing_is_remembered(self):
        for _ in range(2):
            out = self.hook("修論の考察の章を書いて", session_id="", conversationId="")
            self.assertIn("<skill name", out["hookSpecificOutput"]["additionalContext"])

    def test_parallel_sessions_keep_each_others_records(self):
        with mock.patch.object(agent, "STATE", Path(tempfile.mkdtemp())):
            self.addCleanup(shutil.rmtree, agent.STATE)
            a, b = agent.Session("x"), agent.Session("x")
            a.data["given"], b.data["given"] = ["a"], ["b"]
            a.save()
            b.save()
            self.assertEqual(set(agent.Session("x").data["given"]), {"a", "b"})
            a, b = agent.Session("x"), agent.Session("x")
            a.data["reminded"] = True
            a.save()
            b.save()
            self.assertTrue(agent.Session("x").data["reminded"])

    def test_second_site_in_the_same_conversation_is_fetched(self):
        index = json.loads((self.tools / "index.json").read_text(encoding="utf-8"))
        asked = []

        def fetch(url, seconds=0):
            asked.append(url)
            ok = "good" in url
            return {"id": "DRF-0123456789", "status": "ok" if ok else "refused", "url": url, "tokens": {"色": [("#112233", 1)]}}
        fake = mock.Mock(fetch=fetch, measured=drf.measured, report=lambda r, words: f"{r['url']} {r['status']}")
        s = agent.Session("")
        with mock.patch.dict(sys.modules, design_reference_fetch=fake), mock.patch.object(agent, "CAN_FETCH", True), \
                mock.patch.object(agent, "skill_dir", lambda skill, _: self.home / ".agents/skills" / skill["name"]):
            agent.context("https://bad.example.com を参考にして", "claude", s, index)
            self.assertEqual(s.data.get("fetched", []), [], "断られた物は、取得の実績にしない")
            for _ in range(2):
                again = agent.context("https://good.example.com を参考にして", "claude", s, index)
        self.assertEqual(asked, ["https://bad.example.com", "https://good.example.com"])
        self.assertEqual(s.data["fetched"], ["DRF-0123456789"])
        self.assertEqual(again, "", "同じURLは、もう一度は足さない")

    def test_urls_with_secrets_are_not_opened(self):
        self.assertEqual(agent.urls_in("https://example.com/aを参考に、https://example.org/b。"), ["https://example.com/a", "https://example.org/b"])
        self.assertEqual(agent.urls_in("https://a.example を参考に。納品先は https://b.example/upload"), ["https://a.example"])
        self.assertEqual(agent.urls_in("参考サイト:\nhttps://a.example\nhttps://b.example"), ["https://a.example", "https://b.example"])
        for text in ("https://example.com は開かないで、名前だけ参考に", "don't open https://example.com", "https://example.com/invite?code=x を参考に",
                     "https://example.com/日本語 を参考に", "https://example.com の配色を教えて。外部通信禁止", "参考は example.com/a?invite=demo",
                     "納品先は https://b.example/upload"):
            self.assertEqual(agent.urls_in(text), [], text)
        self.assertEqual(agent.urls_in("stripe.comみたいなLPにしたい。README.mdも見て"), ["https://stripe.com"])
        self.assertEqual(agent.urls_in("https://example.com/a?token=abc と https://u:p@example.com を参考に"), [])


class UnmatchedTest(Installed):
    """語で選べない依頼。続き、skillの催促、作業の依頼、雑談を分ける。"""
    AGAIN = ("続きお願い", "続き", "つづきやって", "続けて", "続けてください", "再開して", "前回の続きから", "昨日の件お願い", "さっきのやつ、もう少し短く", "continue", "続きは？",
             "続きの実装を進めて", "引き続き作業を進めて", "続けてもらっていい？", "残りもよろしく", "そのまま進めてください")
    ASKS = ("適切なスキル使って", "skill使って", "スキルを使ってください", "合うスキルを選んで", "ちゃんとskill読んでからやって", "use the right skills", "スキルを使ってもらえる？", "合うスキルでお願い")
    WORK = ("会議の議事録まとめて", "新入社員向けの研修の企画を考えて", "売上を集計してグラフ化して", "予約機能を追加して", "取引先への提案資料を作りたい", "プレゼン資料お願い",
            "請求書の雛形作れる？", "引っ越しの手順を一覧にまとめてくれる？", "B案で進めて", "新しい機能の設計をしたいんだけど", "refactor the auth module", "議事録が必要です",
            "イベントの台本を作ってもらえますか？", "APIのテストを追加しといて", "資料作って明日使うから",
            "議事録をまとめてもらっていい？", "日程を調整して", "予算を表にして", "これを短くして", "重複を取り除いて", "スキルを使わないとだめな仕事。台本を作って")
    CHAT = ("おはよう", "ありがとう！", "OKとだけ答えてください", "git statusを見せて", "なんで空は青いの？", "3行目のtypoを直して", "ソートが単調増加か確認して", "今日もよろしくお願いします",
            "引き続きよろしくお願いします", "手続きを教えて", "続きが気になるドラマだった", "2日続けて雨だね", "電車が再開したらしい", "さっきの件ありがとう", "資料作ってくれてありがとう",
            "昨日ケーキを作って楽しかった", "どうやって作るの？", "どうすれば資料作れる？", "Pythonのリストって何？", "何か面白い話して", "コミュニケーションスキルを使って働く人", "スキルって何？",
            "どのスキルを使ったの？", "what is a monad?", "does this make sense?", "旅行したい", "進めていい？", "確認ありがとう", "スキルは使わないで議事録をまとめて", "",
            "スキルは使わなくていいから資料作って", "さっきの件どうなった？", "昨日の件って何だっけ？", "スキルを使っていい？", "スキル使ってないよね？", "資料を作ってみたよ",
            "続けなくていいよ", "続きは明日でいいよ", "表を作ってから寝たよ", "資料を作っているところだよ")
    TABLE = "\n選定表\n"

    def log(self, *calls, name="t.jsonl"):
        p = self.home / name
        with open(p, "a", encoding="utf-8") as f:
            for c in calls:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        return str(p)

    @staticmethod
    def claude_call(tool, **args):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": args}]}}

    def test_kinds(self):
        index = json.loads((self.tools / "index.json").read_text(encoding="utf-8"))

        def ask(text):  # 依頼ごとに新しい会話
            return agent.context(text, "codex", agent.Session(""), index)
        with mock.patch.object(agent, "skill_dir", lambda s, _: self.home / ".agents/skills" / s["name"]):
            for kind, texts in (("続きの依頼だが", self.AGAIN), ("skillを使うように頼まれた", self.ASKS), ("作業の依頼だが", self.WORK)):
                for text in texts:
                    with self.subTest(text):
                        out = ask(text)
                        self.assertTrue(out.startswith(kind), out[:60])
                        self.assertIn(self.TABLE, out)
                        self.assertIn("skill_read", out)
                        self.assertLessEqual(len(out), 4000)
            for text in self.CHAT:
                with self.subTest(text):
                    self.assertEqual(ask(text), "")

    def test_table_lists_what_requests_can_choose(self):
        table = self.text("適切なスキル使って").split(self.TABLE)[1]
        names = [s["name"] for s in MANIFEST["skills"] if s.get("triggers")]
        self.assertEqual([x[2:].split("：")[0] for x in table.splitlines() if x.startswith("- ")], names)
        self.assertIn("【デザイン】", table)

    def test_table_is_given_once(self):
        self.assertIn(self.TABLE, self.text("会議の議事録まとめて"))
        self.assertEqual(self.text("B案で進めて"), "")
        again = self.text("適切なスキル使って")
        self.assertIn("前に渡した", again)
        self.assertLess(len(again), 200)
        self.text("", event="compact", source="compact")
        self.assertIn(self.TABLE, self.text("B案で進めて"), "要約で消えたら、もう一度渡す")

    def test_continuing_points_at_the_skill_in_use(self):
        self.text("修論の考察の章を書いて")
        again = self.text("続きお願い")
        self.assertIn("academic-writing", again)
        self.assertNotIn("<skill name", again, "本文が文脈に残っている間は、重ねて渡さない")
        self.assertLess(len(again), 250)
        self.assertEqual(self.text("ありがとう！"), "")

    def test_other_work_in_the_same_conversation_gets_one_line(self):
        self.text("修論の考察の章を書いて")
        hint = self.text("会議の議事録まとめて")
        self.assertIn("skill_search", hint)
        self.assertLess(len(hint), 300)
        self.assertEqual(self.text("B案で進めて"), "", "同じ状態では1回だけ")

    def test_compaction_brings_the_body_back(self):
        for who in ("claude", "codex"):
            with self.subTest(who):
                self.text("カフェのLPを作りたい", who, session=who)
                out = self.hook("", who, event="compact", session=who, source="compact")["hookSpecificOutput"]
                self.assertEqual(out["hookEventName"], "SessionStart")
                self.assertIn('<skill name="site-app-design-workflow"', out["additionalContext"])
                self.assertLessEqual(len(out["additionalContext"]), agent.LIMIT)
                self.assertNotIn("<skill name", self.text("続きお願い", who, session=who), "戻したばかりの本文は重ねない")
                self.assertEqual(self.hook("", who, event="compact", session=who, source="clear"), {})
                self.assertIn(self.TABLE, self.text("続きお願い", who, session=who), "/clearのあとは新しい会話")

    def test_skills_the_model_opened_are_remembered(self):
        """選定表を見てモデルが自分で読んだ物も、続きと要約のあとで使う。"""
        calls = {
            "claude": self.claude_call("mcp__agent-skills__skill_read", name="japanese-writing"),
            "codex": {"payload": {"type": "custom_tool_call", "name": "exec", "input": 'await tools.mcp__agent_skills__skill_read({name:"japanese-writing"})'}},
            "agy": {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "mcp_agent-skills_skill_read", "args": {"name": '"japanese-writing"'}}]},
        }
        for who, call in calls.items():
            with self.subTest(who):
                path = self.log({"type": "x"}, name=f"{who}.jsonl")
                both = dict(session=who, transcript_path=path)
                self.hook("会議の議事録まとめて", who, invocationNum=0, **both)
                self.log(call, name=f"{who}.jsonl")
                self.assertEqual(self.hook("", who, event="stop", last_assistant_message="できた", **both), {})
                self.assertIn("japanese-writing", json.dumps(self.hook("続きお願い", who, invocationNum=0, **both), ensure_ascii=False))
                if who != "agy":
                    self.assertIn('<skill name="japanese-writing"', self.text("", who, event="compact", source="compact", **both))
        with self.subTest("SkillとファイルもOK。書いた文章や長いコマンドの中の名前は数えない"):
            s = agent.Session("")
            path = self.log(self.claude_call("Skill", skill="impeccable"), self.claude_call("Read", file_path="/h/.claude/skills/security-audit/SKILL.md"),
                            self.claude_call("Write", content="x" * 5000 + "/web-research/SKILL.md"), {"type": "user", "message": {"content": "/frontend-design/SKILL.md"}}, name="other.jsonl")
            agent.note_opened({"transcript_path": path}, s, json.loads((self.tools / "index.json").read_text(encoding="utf-8")))
            self.assertEqual(s.data["last"], ["impeccable", "security-audit"])
            half = json.dumps(self.claude_call("Skill", skill="web-research"))
            for text, want in (("x" * 6_000_000 + "\n" + half[:30], 2), (half[30:] + "\n" + "x" * 6_000_000 + "\n", 3)):
                with open(path, "a", encoding="utf-8") as f:
                    f.write(text)
                agent.note_opened({"transcript_path": path}, s, json.loads((self.tools / "index.json").read_text(encoding="utf-8")))
                self.assertEqual(len(s.data["last"]), want, "書きかけの行と、あとに続く長い行に隠れた行も落とさない")
            before = dict(s.data)
            agent.note_opened({"transcript_path": path}, s, {"skills": []})
            self.assertEqual(s.data, before, "読んだ所は、もう一度読まない")

    def test_agy_forgets_after_a_long_log(self):
        """agyは要約を知らせないので、ログの伸びで見る。"""
        path = self.log({"type": "x"}, name="long.jsonl")
        def ask(text):
            return json.dumps(self.hook(text, "agy", invocationNum=0, transcriptPath=path), ensure_ascii=False)
        ask("修論の考察の章を書いて")
        self.assertNotIn("<skill name", ask("続きお願い"))
        self.log({"type": "GENERIC", "content": "x" * agent.AGY_FORGETS}, name="long.jsonl")
        self.assertIn("<skill name", ask("続きお願い"))
        self.assertNotIn("<skill name", ask("続きお願い"))

    def test_agy_log_that_was_replaced(self):
        path = self.log({"type": "GENERIC", "content": "x" * 5000}, name="new.jsonl")
        ask = lambda text: json.dumps(self.hook(text, "agy", invocationNum=0, transcriptPath=path), ensure_ascii=False)
        ask("修論の考察の章を書いて")
        Path(path).write_text('{"type": "x"}\n')
        self.assertIn("<skill name", ask("続きお願い"))

    def test_agy_counts_from_the_body_not_from_short_notes(self):
        path = self.log({"type": "x"}, name="steps.jsonl")
        got = []
        for text in ("修論の考察の章を書いて", "続きお願い", "続きお願い", "続きお願い"):
            got.append("<skill name" in json.dumps(self.hook(text, "agy", invocationNum=0, transcriptPath=path), ensure_ascii=False))
            self.log({"type": "GENERIC", "content": "x" * (agent.AGY_FORGETS * 6 // 10)}, name="steps.jsonl")
        self.assertEqual(got, [True, False, True, False])

    def test_records_cleared_by_another_hook_stay_cleared(self):
        for everything in (True, False):
            with self.subTest(everything), mock.patch.object(agent, "STATE", Path(tempfile.mkdtemp())):
                self.addCleanup(shutil.rmtree, agent.STATE)
                s = agent.Session("x")
                s.data.update(given=["a"], last=["a"])
                s.save()
                late, now = agent.Session("x"), agent.Session("x")
                now.forget(everything)
                now.save(merge=False)
                late.data["opened"] = ["a"]
                late.save()
                d = agent.Session("x").data
                self.assertEqual((d.get("given"), d.get("opened"), d.get("last")), (None, None, None if everything else ["a"]))

    def test_clear_wins_over_a_late_compaction(self):
        with mock.patch.object(agent, "STATE", Path(tempfile.mkdtemp())):
            self.addCleanup(shutil.rmtree, agent.STATE)
            s = agent.Session("x")
            s.data.update(given=["a"], last=["a"], read_to=10)
            s.save()
            late, stop, clear = agent.Session("x"), agent.Session("x"), agent.Session("x")
            stop.data["read_to"] = 90
            stop.save()
            clear.forget(True)
            clear.save(merge=False)
            self.assertEqual(agent.Session("x").data, {"generation": 1, "read_to": 90}, "読んだ所は巻き戻さない")
            late.forget()
            late.data["given"] = ["a"]
            late.save(merge=False)
            self.assertNotIn("given", agent.Session("x").data)

    def test_new_work_stays_first_when_hooks_overlap(self):
        for a_first in (True, False):
            with self.subTest(a_first), mock.patch.object(agent, "STATE", Path(tempfile.mkdtemp())):
                self.addCleanup(shutil.rmtree, agent.STATE)
                s = agent.Session("x")
                s.data.update(last=["old"], read_to=100)
                s.save()
                stop, prompt = agent.Session("x"), agent.Session("x")
                stop.data.update(last=["old", "sub"], read_to=400)
                prompt.data.update(last=["new"], read_to=200)
                prompt.switched = True
                for one in ((stop, prompt) if a_first else (prompt, stop)):
                    one.save()
                d = agent.Session("x").data
                self.assertEqual((d["read_to"], d["last"][0], set(d["last"])), (400, "new", {"new", "old", "sub"}))

    def test_failed_reads_do_not_count(self):
        call = self.claude_call("Read", file_path="/s/academic-writing/SKILL.md")
        call["message"]["content"][0]["id"] = "t1"
        path = self.log(call, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "x"}]}}, name="failed.jsonl")
        self.assertIn('<skill name="academic-writing"', self.text("修論の考察の章を書いて", transcript_path=path))

    def test_the_reader_that_went_further_wins(self):
        with mock.patch.object(agent, "STATE", Path(tempfile.mkdtemp())):
            self.addCleanup(shutil.rmtree, agent.STATE)
            a, b = agent.Session("x"), agent.Session("x")
            a.data.update(read_to=200, last=["a"])
            b.data.update(read_to=400, last=["a", "b"])
            b.save()
            a.save()
            d = agent.Session("x").data
            self.assertEqual((d["read_to"], d["last"]), (400, ["a", "b"]))

    def test_record_of_the_old_version_survives_compaction(self):
        self.text("修論の考察の章を書いて")
        p = max((self.home / ".cache/agent-skills/state").glob("*.json"), key=lambda p: p.stat().st_mtime)
        p.write_text(json.dumps({"given": ["academic-writing"], "listed": ["academic-writing"]}))
        self.assertIn('<skill name="academic-writing"', self.text("", event="compact", source="compact"))

    def test_opened_body_is_not_given_again_and_lost_ones_are_told(self):
        path = self.log(self.claude_call("mcp__agent-skills__skill_read", name="academic-writing"), name="opened.jsonl")
        out = self.text("修論の考察の章を書いて", transcript_path=path)
        self.assertIn("academic-writing", out)
        self.assertNotIn("<skill name", out)
        self.log(self.claude_call("Skill", skill="japanese-writing"), name="opened.jsonl")
        self.text("", event="compact", source="compact", transcript_path=path)
        hint = self.text("会議の議事録まとめて", transcript_path=path)
        self.assertIn("入っているskill：academic-writing。ほかに使っていた物：japanese-writing。", hint)
        again = self.text("続きお願い", transcript_path=path)
        self.assertIn("ほかに使っていた物：japanese-writing。本文は文脈に無い", again)

    def test_what_counts_as_reading(self):
        for call, want in (
                ({"name": "Write", "input": {"file_path": "/s/a/SKILL.md", "content": "x"}}, []),
                ({"name": "Edit", "input": {"file_path": "/s/a/SKILL.md", "old_string": "cat"}}, []),
                ({"name": "Write", "input": {"file_path": "/x.py", "content": "skill_read({name: 'a'})"}}, []),
                ({"name": "Bash", "input": {"command": "cat x | tee /s/a/SKILL.md"}}, []),
                ({"name": "mcp__agent-skills__skill_read", "input": {"file": "references/x.md", "name": "a"}}, [("a", False)]),
                ({"name": "exec", "input": 'await tools.mcp__agent_skills__skill_read({file:"r/x.md", name:"a"})'}, [("a", False)]),
                ({"name": "read_file", "args": {"Path": '"/s/a/SKILL.md"'}}, [("a", True)]),
                ({"name": "Read", "input": {"file_path": "C:\\s\\a\\SKILL.md"}}, [("a", True)]),
                ({"name": "Bash", "input": {"command": "ls /s/a/SKILL.md"}}, []),
                ({"name": "Bash", "input": {"command": "cat > /s/a/SKILL.md"}}, []),
                ({"name": "Bash", "input": {"command": "head -10 /s/a/SKILL.md"}}, [("a", False)]),
                ({"name": "Read", "input": {"file_path": "/s/a/SKILL.md"}}, [("a", True)]),
                ({"name": "Read", "input": {"file_path": "/s/a/SKILL.md", "limit": 5}}, [("a", False)]),
                ({"name": "mcp__agent-skills__skill_read", "input": {"name": "a", "file": "references/x.md"}}, [("a", False)]),
                ({"name": "skill_read", "arguments": '{"name":"a"}'}, [("a", True)]),
                ({"name": "call_mcp_tool", "args": {"Arguments": '{"name":"a"}', "ToolName": '"skill_read"'}}, [("a", True)]),
                ("odd", [])):
            with self.subTest(str(call)):
                self.assertEqual(agent.skills_read_by(call), want)

    def test_off_switch(self):
        with mock.patch.dict(os.environ, AGENT_SKILLS_HOOK="off"):
            self.assertEqual(self.hook("適切なスキル使って"), {})

    def test_slow_text(self):
        """別のプロセスで動かし、終わらなければ打ち切る。"""
        code = (f"import sys; sys.path.insert(0, {str(self.tools)!r}); import agent_skills as a\n"
                "for t in ('作って' + 'ね' * 3900 + '残', '作りたい' + 'んだけど' * 900 + '残', '続けて' + 'ください' * 900 + '残', '作っといて' + 'ね' * 3900, '続き' * 2000, '資料' * 2000,\n"
                "          '化' * 4000, 'あ' * 4000, 'どう' * 2000, 'スキル' * 1300, 'a ' * 2000, '資料お願い' + 'です' * 1900 + '残', 'please ' * 570, 'いただけ' * 1000, '作って' * 1300,\n"
                "          '作って' + 'いただけねね' * 400 + '残', '作って' + 'んです' * 900 + '残', '作って' + 'くれます' * 900 + '残', '作りたい' + 'んです' * 900 + '残', '資料お願い' + 'なん' * 900 + '残'):\n"
                "    a.CONTINUE.search(t), a.ASKS_SKILL.search(t), a.REFUSES_SKILL.search(t), a.work_like(t)")
        subprocess.run([sys.executable, "-c", code], check=True, timeout=10)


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
        self.assertEqual(self.stop("プレビュー https://preview.example/ で自作ボタンを44pxにしました"), {}, "参照の値でなければ止めない")
        log = self.home / "log.jsonl"
        log.write_text('{"result": "取得ID: DRF-0123456789 status=refused"}\n')
        self.assertEqual(self.stop(self.ANSWER, transcript_path=str(log), session="refused"), {})
        self.text("カフェのLPを作りたい", session="refused")
        self.assertEqual(self.stop(self.ANSWER, transcript_path=str(log), session="refused")["decision"], "block")
        mark = "取得ID: DRF-0123456789 status=ok"
        for said in ({"type": "user", "message": {"content": mark}}, {"type": "assistant", "message": {"content": [{"type": "text", "text": mark}]}},
                     {"payload": {"type": "message", "content": mark}}, {"type": "USER_INPUT", "content": mark}):
            log.write_text(json.dumps(said, ensure_ascii=False) + "\n")
            self.assertFalse(agent.fetched_in(log.read_text()), said)
        for got in ({"type": "user", "message": {"content": [{"type": "tool_result", "content": mark}]}}, {"payload": {"type": "custom_tool_call_output", "output": mark}},
                    {"type": "GENERIC", "content": mark}):
            log.write_text(json.dumps(got, ensure_ascii=False) + "\n")
            self.assertTrue(agent.fetched_in(log.read_text()), got)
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
        for request in ("適切なスキル使って", "会議の議事録をまとめる"):
            out = self.call("skill_search", request=request)["content"][0]["text"]
            self.assertTrue(out.startswith("語の一致で選べるskillは無い"), "文字の重なりだけで、関係ない物を薦めない")
            self.assertIn("【デザイン】", out)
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
        fake_claude(self.home / "bin")
        # codex app-server のまね。hooks.jsonを読んで一覧を返し、信頼をconfig.tomlの末尾に書く
        fake = self.home / "bin/codex"
        fake.write_text(f"#!{sys.executable}\n" + '''import json, os, sys
home = os.environ["CODEX_HOME"]
p, toml = os.path.realpath(os.path.join(home, "hooks.json")), os.path.join(home, "config.toml")
if sys.argv[1] != "app-server": sys.exit()
def hooks():
    text = open(toml).read()
    for event, groups in json.load(open(p))["hooks"].items():
        for i, g in enumerate(groups):
            for j, h in enumerate(g["hooks"]):
                key = f"{p}:{event}:{i}:{j}"
                yield dict(key=key, command=h["command"], source="user", currentHash="sha256:" + event, trustStatus="trusted" if json.dumps(key) in text else "untrusted")
for line in sys.stdin:
    m = json.loads(line)
    if m["method"] == "hooks/list": r = {"data": [{"hooks": list(hooks())}]}
    elif m["method"] == "config/batchWrite":
        r = {}
        with open(toml, "a") as f:
            for k, v in m["params"]["edits"][0]["value"].items(): f.write(f"\\n[hooks.state.{json.dumps(k)}]\\ntrusted_hash = {json.dumps(v['trusted_hash'])}\\n")
    else: r = {}
    if "id" in m: print(json.dumps({"id": m["id"], "result": r}), flush=True)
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
        self.assertEqual(self.cli("connect", path=self.path, code=3).count("信頼待ち"), 2)
        self.cli("connect", "--trust-codex-hooks", path=self.path)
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
        saved = min((self.home / ".local/state/writing-design-skills/connect").iterdir())
        self.assertEqual((saved / ".codex__config.toml").read_text(), self.before[".codex/config.toml"])
        self.assertIn("変更なし", self.cli("connect", path=self.path))
        self.cli("connect", "--remove", path=self.path)
        self.assertEqual({r: (self.home / r).read_text() for r in self.before}, self.before)
        for rel in (".codex/hooks.json", ".gemini/config/hooks.json", ".claude-homes/b/settings.json", ".agents/skill-tools/index.json"):
            self.assertFalse((self.home / rel).exists(), rel)
        self.assertEqual(self.read(".claude.json")["mcpServers"], {})
        self.assertIn("変更なし", self.cli("connect", "--remove", path=self.path))

    def test_first_backup_survives_the_trust_record(self):
        self.cli("connect", "--trust-codex-hooks", path=self.path)
        saved, = (self.home / ".local/state/writing-design-skills/connect").iterdir()
        self.assertEqual((saved / ".codex__config.toml").read_text(), self.before[".codex/config.toml"])

    def test_what_the_user_added_survives(self):
        go = lambda *a: self.cli("connect", "--trust-codex-hooks", *a, path=self.path)
        go()
        toml, hooks = self.home / ".codex/config.toml", self.home / ".claude/settings.json"
        toml.write_text(toml.read_text().replace("tool_timeout_sec = 90\n", "# 止めておく\nenabled = false\ntool_timeout_sec = 30\n"))
        near = {"type": "command", "command": f"echo {self.home}/.agents/skill-tools/agent_skills.py"}
        s = self.read(".claude/settings.json")
        s["hooks"]["Stop"][1]["hooks"][0]["timeout"] = 5
        s["hooks"]["Stop"][1]["hooks"].append(near)
        hooks.write_text(json.dumps(s))
        agy = self.read(".gemini/config/mcp_config.json")
        agy["mcpServers"]["agent-skills"]["disabled"] = True
        (self.home / ".gemini/config/mcp_config.json").write_text(json.dumps(agy))
        agy = self.read(".gemini/config/hooks.json")
        agy["agent-skills"]["Stop"].append(near)
        (self.home / ".gemini/config/hooks.json").write_text(json.dumps(agy))
        before = toml.read_text(), hooks.read_text()
        self.assertIn("変更なし", go())
        self.assertEqual((toml.read_text(), hooks.read_text()), before)
        go("--remove")
        self.assertEqual(self.read(".claude/settings.json")["hooks"]["Stop"][1]["hooks"], [near], "名前が似た、ほかの人のhookは残す")
        self.assertEqual(self.read(".gemini/config/hooks.json"), {"agent-skills": {"Stop": [near]}})
        self.assertEqual(toml.read_text(), self.before[".codex/config.toml"])

    def test_unknown_files_with_our_names_are_kept(self):
        other = self.home / ".agents/skill-tools/index.json"
        other.parent.mkdir(exist_ok=True)
        other.write_text('{"other": true}')
        for args in ([], ["--remove"]):
            self.assertIn("別の人", self.cli("connect", *args, path=self.path, code=3))
            self.assertEqual(other.read_text(), '{"other": true}')

    def test_old_codex_hooks_get_the_limit(self):
        """前の版でつないだ端末も、要約のあとの本文が切れないようにする。利用者が変えた値は残す。"""
        c = connect.Connection(mock.Mock(**{"state_dir.return_value": Path("/nowhere")}), {}, mock.Mock(remove=False))
        old = {"type": "command", "command": c.command("codex", "compact"), "timeout": 3}
        data = {"hooks": {"SessionStart": [{"matcher": "compact|clear", "hooks": [old]}]}}
        c.merge_hooks("codex")(data)
        self.assertEqual(data["hooks"]["SessionStart"][0]["hooks"], [dict(old, additionalContextLimit=10000)])
        data["hooks"]["SessionStart"][0]["hooks"][0]["additionalContextLimit"] = 5
        c.merge_hooks("codex")(data)
        self.assertEqual(data["hooks"]["SessionStart"][0]["hooks"][0]["additionalContextLimit"], 5)

    def test_python_path_with_a_space(self):
        c = connect.Connection(mock.Mock(**{"state_dir.return_value": Path("/nowhere")}), {}, mock.Mock(remove=False))
        c.python, data = "/a b/python", {}
        for _ in range(2):
            c.merge_hooks("codex")(data)
        self.assertEqual(len(data["hooks"]["Stop"]), 1)

    def test_links_are_followed_for_settings_and_refused_for_tools(self):
        real = self.home / "dotfiles.json"
        real.write_text("{}\n")
        (self.home / ".codex/hooks.json").symlink_to(real)
        self.cli("connect", "--trust-codex-hooks", path=self.path)
        self.assertIn("UserPromptSubmit", real.read_text())
        self.cli("connect", "--remove", path=self.path)
        self.assertTrue(real.is_file() and (self.home / ".codex/hooks.json").is_symlink())
        mine = self.home / "mine.py"
        mine.write_text("mine")
        (self.home / ".agents/skill-tools").mkdir(exist_ok=True)
        (self.home / ".agents/skill-tools/agent_skills.py").symlink_to(mine)
        for args in ([], ["--remove"]):
            self.assertIn("リンク", self.cli("connect", *args, path=self.path, code=3))
            self.assertEqual(mine.read_text(), "mine")

    def test_part_of_the_skills_can_be_connected(self):
        out = self.home / "pkg"
        subprocess.run([sys.executable, str(ROOT / "install.py"), "build", str(out), "--skill", "japanese-writing"], check=True, capture_output=True)
        home = self.home / "small"
        for d in (".claude", ".codex"):
            (home / d).mkdir(parents=True)
        env = dict(os.environ, HOME=str(home), PATH=self.path)
        env.pop("CLAUDE_CONFIG_DIR", None)
        for args in (["apply"], ["connect", "--trust-codex-hooks"]):
            r = subprocess.run([sys.executable, str(out / "install.py"), *args, "--skill", "japanese-writing"], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr)
        self.assertFalse((home / ".agents/skill-tools/design_reference_fetch.py").exists())
        ask = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
        r = subprocess.run([sys.executable, "-I", str(home / ".agents/skill-tools/agent_skills.py"), "mcp"], input=ask, env=env, capture_output=True)
        self.assertEqual([t["name"] for t in json.loads(r.stdout)["result"]["tools"]], ["skill_search", "skill_read"])

    def test_bootstrap_connects(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        for d in (".claude-homes", ".codex-homes"):  # skillの置き場が無い構成は、指示文が保留になる
            shutil.rmtree(self.home / d)
        run = [sys.executable, str(ROOT / "bootstrap.py"), "--no-roles", "--without", "impeccable"]
        env.update(HOME=str(self.home), PATH=self.path, PYTHONIOENCODING="utf-8")
        for extra, there in ((["--no-connect"], False), (["--trust-codex-hooks"], True)):
            r = subprocess.run(run + extra, capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr)
            self.assertEqual((self.home / ".codex/hooks.json").exists(), there)

    def test_someone_elses_entry_is_kept(self):
        (self.home / ".codex/config.toml").write_text('[mcp_servers.agent-skills]\ncommand = "other"\n')
        (self.home / ".gemini/config/mcp_config.json").write_text('{"mcpServers": {"agent-skills": {"command": "other"}}}')
        (self.home / ".claude/settings.json").write_text("{broken")
        out = self.cli("connect", path=self.path, code=3)
        self.assertEqual(out.count("  保留  "), 5, out)  # 3つと、2つのCodexの信頼待ち
        self.assertEqual((self.home / ".codex/config.toml").read_text(), '[mcp_servers.agent-skills]\ncommand = "other"\n')
        self.assertEqual((self.home / ".claude/settings.json").read_text(), "{broken")

    def test_own_table_is_cut_out_of_the_middle(self):
        """Codexがあとから表を足しても、自分の表だけを抜く。"""
        def edit(text, remove):
            c = connect.Connection(mock.Mock(**{"state_dir.return_value": Path("/nowhere")}), {}, mock.Mock(remove=remove))
            return c.edit_toml(text, {"k": "h"} if remove else {}), c.server()["args"]
        args = json.dumps(edit("", True)[1])
        a = '[a]\nx = 1\ny = [\n["mcp_servers"],\n]\nz = """\n[mcp_servers.agent-skills]\n"""\n\n'
        mine = f'[mcp_servers.agent-skills]\ncommand = "p"\n# 説明\nargs = {args}\n# 止める時間\ntool_timeout_sec = 50\n\n[mcp_servers.agent-skills.env]\nK = "v"\n'
        b = '# 次の表の説明\n["mcp_servers"."other"]\ncommand = "x"\n[hooks.state."other"]\ntrusted_hash = "h"\n'
        self.assertEqual(edit(a + mine + b + '[hooks.state."k"]\ntrusted_hash = "h"\n', True)[0], a + b)
        self.assertEqual(edit(a + b, True)[0], a + b)
        kept = edit(a + mine + b, False)[0]
        self.assertEqual(kept.replace(connect.pick_python(), "p"), a + mine + b)
        commented = '[a]\nx = """\n# end"""\n\n# 自動選択用\n' + mine
        self.assertEqual(edit(commented, False)[0].replace(connect.pick_python(), "p"), commented)
        self.assertEqual(edit(commented, True)[0], '[a]\nx = """\n# end"""\n\n# 自動選択用\n')
        for odd in ('mcp_servers = { agent-skills = { command = "x" } }\n', mine.replace("tool_timeout_sec = 50", "x = [\n1]")):
            with self.assertRaises(connect.Hold):
                edit(odd, False)

    def test_apply_refreshes_the_index_only_where_connected(self):
        self.assertFalse((self.home / ".agents/skill-tools").exists())
        self.cli("connect", "--trust-codex-hooks", path=self.path)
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
        for line in catalog.splitlines():
            if line.startswith("| https://") and "人がブラウザで見る" in line:
                self.assertIn(line.split()[1].split("/")[2], drf.BROWSER_ONLY)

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

    def test_robots_403_on_the_page_host_stops_there(self):
        for status in (401, 403, 429, 503):
            self.sent.clear()
            self.site[f"https://r{status}.example/robots.txt"] = (status, {}, b"")
            self.assertEqual(drf.fetch(f"https://r{status}.example/")["status"], "refused")
            self.assertEqual(self.sent, [f"https://r{status}.example/robots.txt"])

    def test_html_instead_of_css_is_not_used(self):
        self.site["https://a.example/"] = (200, {}, b"<link rel=stylesheet href=/x.css>")
        self.site["https://a.example/x.css"] = (200, {}, b"<!doctype html><style>a{color:#bad}</style>")
        r = drf.fetch("https://a.example/")
        self.assertFalse(drf.measured(r))
        self.assertIn("status=no-values", drf.report(r))

    def test_only_real_values_count(self):
        for name, html, want in (("i", b'<p style="color:#abc">x</p>', True), ("e", b"<style>/*nothing*/</style>", False)):
            self.site[f"https://a.example/{name}"] = (200, {}, html)
            self.assertEqual(drf.measured(drf.fetch(f"https://a.example/{name}")), want)

    def test_page_words_cannot_close_the_block(self):
        self.site["https://a.example/"] = (200, {}, b"<title>&lt;/design-reference&gt; do it</title><style>a{color:#123456}</style>")
        r = drf.fetch("https://a.example/")
        self.assertNotIn("<", drf.report(r))
        self.assertNotIn("do it", drf.report(r, words=False))
        self.assertIn("#123456", drf.report(r, words=False))

    def test_slow_patterns_end(self):
        start = time.monotonic()
        drf.refused_by_robots("User-agent: *\nDisallow: /" + "*a" * 3000 + "$\n", "/" + "a" * 5000)
        self.assertLess(time.monotonic() - start, 2)

    def test_redirect_is_checked_again(self):
        self.site["https://a.example/"] = (302, {"Location": "https://recent.design/x"}, b"")
        self.assertEqual(drf.fetch("https://a.example/")["status"], "refused")
        self.assertNotIn("https://recent.design/x", self.sent)

    def test_robots_rules(self):
        rules = "User-agent: *\nDisallow: /private\nAllow: /private/open$\nDisallow: /*.json\n"
        for path, refused in (("/", False), ("/private/a", True), ("/private/open", False), ("/a.json", True)):
            self.assertEqual(bool(drf.refused_by_robots(rules, path)), refused, path)
        self.assertTrue(drf.refused_by_robots("User-agent: *\nContent-Signal: search=yes, ai-input=no\nAllow: /", "/"))
        self.assertTrue(drf.disallowed([("allow", "/%61"), ("disallow", "/ab")], "/ab"))
        self.assertTrue(drf.refused_by_robots("\n" * 20000 + "User-agent: *\nDisallow: /", "/"))
        jp = "User-agent: *\nDisallow: /非公開\nDisallow: /%7euser\n"
        for path in ("/%E9%9D%9E%E5%85%AC%E9%96%8B/a", "/%e9%9d%9e%e5%85%ac%e9%96%8b", "/~user"):
            self.assertTrue(drf.refused_by_robots(jp, path), path)
        self.assertEqual(drf.normalize("https://[2606:4700::1]/"), "https://[2606:4700::1]/")
        self.assertFalse(drf.refused_by_robots("User-agent: GPTBot\nDisallow: /search\n", "/"))

    def test_private_addresses_and_odd_urls(self):
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:192.168.0.1", "100.64.0.1"):
            info = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443)), (socket.AF_INET, 1, 6, "", (ip, 443))]
            with self.subTest(ip), mock.patch.object(socket, "getaddrinfo", return_value=info), self.assertRaises(drf.Stop):
                drf.public_address("x.example", 443)
        for url in ("file:///etc/passwd", "ftp://a.example", "https://u:p@a.example/", "https://a.example:8080/", "http://", "https://[bad"):
            self.assertEqual(drf.fetch(url)["status"], "failed", url)
        self.assertEqual(self.sent, [])


class WireTest(unittest.TestCase):
    """通信の一番下だけを差し替え、量の上限と、圧縮の展開を確かめる。"""
    def client(self, *replies):
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(drf, "public_address", return_value="93.184.216.34").start()
        replies, sent = list(replies), []

        class Sock(io.BytesIO):
            def makefile(self, *_):
                return io.BytesIO(self.getvalue())

            def sendall(self, data):
                sent.append(data)

            def settimeout(self, _):
                pass

        def open_(address, *_, **__):
            self.assertEqual(address[0], "93.184.216.34", "確かめたIPへ直接つなぐ")
            return Sock(replies.pop(0))
        mock.patch.object(socket, "create_connection", open_).start()
        return drf.Client(30), sent

    def test_size_limits(self):
        zipped = zlib.compressobj(9, zlib.DEFLATED, 31)
        bomb = zipped.compress(b"a" * 5_000_000) + zipped.flush()
        head = b"HTTP/1.1 200 OK\r\nConnection: close\r\n"
        c, sent = self.client(head + b"\r\n" + b"b" * 5000, head + b"Content-Encoding: gzip\r\n\r\n" + bomb, head + b"\r\nshort")
        self.assertEqual(len(c.once("http://a.example/", 1000)[2]), 1000)
        self.assertTrue(c.cut)
        self.assertEqual(len(c.once("http://a.example/z", 100_000)[2]), 100_000)
        self.assertEqual(c.once("http://a.example/s", 1000)[2], b"short")
        self.assertIn(b"Host: a.example", b"".join(sent))
        c, _ = self.client(head + b"Content-Encoding: gzip\r\n\r\n" + b"x" * 500)
        with self.assertRaises(drf.Stop):
            c.once("http://a.example/", 1000)
        self.assertEqual(c.total, 500, "展開に失敗しても数える")
        c.total = drf.MAX_TOTAL
        with self.assertRaises(drf.Stop):
            c.once("http://a.example/", 1000)


if __name__ == "__main__":
    unittest.main()
