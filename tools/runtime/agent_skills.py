#!/usr/bin/env python3
"""依頼文に合うskillを選ぶ部品。hookとMCPサーバーの両方から使う。install.py connect が ~/.agents/skill-tools に置く。

  agent_skills.py hook --agent claude|codex|agy --event prompt|stop|compact   hookとして動く（標準入力にJSON）
  agent_skills.py mcp                                                          MCPサーバーとして動く（stdio）
  agent_skills.py search "依頼文"                                              何が選ばれるかを端末で見る

hookは、失敗しても必ず終了コード0で終わり、依頼を止めない。AGENT_SKILLS_HOOK=off で何もしなくなる。
標準ライブラリだけで動く（Python 3.8以上）。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
STATE = Path(os.environ.get("AGENT_SKILLS_STATE") or Path.home() / ".cache/agent-skills/state")
LIMIT = 9000         # 1回に足す文字数の上限。Claude Codeは1万字を超えると本文を渡さない
BODY = 6000          # そのうちSKILL.mdの本文に使う分。続きは道を書いて読ませる
FETCH_SECONDS = 12   # 依頼文のURLを先に取りに行く時間
DESIGN = {"site-app-design-workflow", "reference-site-analysis", "frontend-design", "impeccable"}
MARK = re.compile(r"DRF-[0-9a-f]{10} status=ok")  # 値が取れた結果だけに付く印
URL = re.compile(r"https?://[a-z0-9\[][\w.~:/?#\[\]@!$&*+,;=%-]*", re.I | re.A)
HANDS_OFF = re.compile(r"(?:開か|アクセスし|取得し|取りに行か|見に行か|調べ|使わ|見)(?:ない|なく|ず)|(?:取得|アクセス|(?:外部)?(?:通信|接続)|調べ(?:もの)?)(?:は|も|を)?(?:不要|禁止|せず|しない|なし)|(?:do not|don't|without) (?:open|fetch|access|visit|brows)", re.I)
DOMAIN = re.compile(r"(?<![a-z0-9_@./-])((?:[a-z0-9-]+\.)+(?:com|co\.jp|ne\.jp|or\.jp|jp|net|org|io|dev|app|design|ai|shop|tokyo|studio))(?![a-z0-9_-]|\.[a-z0-9])(/[\w.~/%-]*)?([?#]\S*)?", re.I | re.A)
# URLと同じ文にこの語があれば、参考にするサイトと見なす。納品先や不具合の報告にあるURLは開かない
REFER = re.compile(r"参考|参照|みたい|のよう|っぽ|風|雰囲気|感じ|真似|まね|寄せ|分析|作り|配色|色|余白|フォント|書体|文字|デザイン|レイアウト|CSS|\blike\b|inspir|reference|style", re.I)


CAN_FETCH = (HERE / "design_reference_fetch.py").is_file()  # 参照を調べるskillを入れていない構成には無い


def load_index():
    return json.loads((HERE / "index.json").read_text(encoding="utf-8"))


def skill_dir(skill, agent):
    """そのエージェントが使う置き場。Claude用に中身が違うskillがある。"""
    for base in ([Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills"] if agent == "claude" else []) + [Path.home() / ".agents/skills"]:
        if (base / skill["name"] / "SKILL.md").is_file():
            return base / skill["name"]
    return None


# ---------------------------------------------------------------- 選ぶ

def own_words(prompt):
    """依頼した本人の言葉だけにする。貼り付けた資料やコードの中の語では選ばない。"""
    text = re.sub(r"<pasted_content\b[^>]*>.*?</pasted_content\b[^>]*>", " ", prompt, flags=re.S)
    text = re.sub(r"<system-reminder>.*?</system-reminder>", " ", text, flags=re.S)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    if not text.strip():
        text = prompt
    text = unicodedata.normalize("NFKC", text)
    return text if len(text) <= 4000 else text[:3000] + "\n" + text[-1000:]


def choose(prompt, index, limit=3):
    """[(skill, 一致した語)]。一致の多い物に絞り、依頼文に出てくる順に並べる。先に書かれた作業から始めることが多いため。"""
    text, found = own_words(prompt), []
    for order, s in enumerate(index["skills"]):
        if any(re.search(p, text, re.I) for p in s.get("triggers_not", [])):
            continue
        hits = [m for p in s.get("triggers", []) for m in [re.search(p, text, re.I | re.S)] if m]
        if hits:
            found.append((-len(hits), order, min(m.start() for m in hits), s, [" ".join(m.group(0).split())[:30] for m in hits]))
    found = sorted(found, key=lambda x: x[:2])[:limit]
    return [(s, hits) for _, _, _, s, hits in sorted(found, key=lambda x: (x[2], x[0], x[1]))]


def follow(names, index):
    """重ねる順番の表から、選んだskillで始まる行を探し、続けて読む物を返す。"""
    best = None
    for r in index["routes"]:
        if r["skills"][0] in names:
            score = sum(n in names for n in r["skills"])
            if best is None or score > best[0]:
                best = (score, r)
    return best[1] if best else None


def similar(request, index, limit):
    """語が一致しないときの補助。使う場面の説明と、2文字ずつの重なりで並べる。MCPの検索だけで使う。"""
    def pairs(t):
        t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", t).lower())
        return {t[i:i + 2] for i in range(len(t) - 1) if not re.fullmatch(r"[ぁ-ん、。]{2}", t[i:i + 2])}
    want = pairs(request)
    scored = [(len(want & pairs(s["when"] + s["description"])) / (len(want) or 1), s) for s in index["skills"]]
    return [(s, []) for score, s in sorted(scored, key=lambda x: -x[0])[:limit] if score > 0.12]


# ---------------------------------------------------------------- 会話ごとの記録

class Session:
    """同じ会話で、同じ本文を何度も足さないための記録。依頼の文章は残さない。"""

    LISTS = ("given", "listed", "fetched", "urls")

    def __init__(self, key):
        self.named = bool(key)  # 会話を見分けられなければ、記録を残さない。別の会話と混ざるため
        self.path = STATE / (hashlib.sha256(str(key).encode()).hexdigest()[:20] + ".json")
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.named else {}
        except (OSError, ValueError):
            self.data = {}
        self.loaded = dict(self.data)

    def save(self, merge=True):
        if not self.named:
            return
        try:
            STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
            with open(STATE / ".lock", "w") as lock:
                if fcntl:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                self.write(merge)
        except OSError:
            pass

    def write(self, merge):
        """同時に動いた別のhookが足した分を、消さずに合わせてから書く。"""
        if merge:
            try:
                now = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                now = {}
            for k in now:
                if k not in self.LISTS and self.data.get(k) == self.loaded.get(k):
                    self.data[k] = now[k]
            for k in self.LISTS:
                self.data[k] = list(dict.fromkeys(now.get(k, []) + self.data.get(k, [])))
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf-8")
        os.replace(tmp, self.path)
        for p in STATE.glob("*.json"):
            if time.time() - p.stat().st_mtime > 14 * 24 * 3600:
                p.unlink()


# ---------------------------------------------------------------- 依頼の直前

def excerpt(path, room):
    """frontmatterを除いた本文。長ければ見出しの切れ目で止め、続きの行番号を返す。"""
    text = path.read_text(encoding="utf-8")
    body = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    if len(body) <= room:
        return body.strip(), 0
    cut = max(body.rfind("\n## ", 0, room), body.rfind("\n### ", 0, room))
    if cut < room // 3:
        cut = body.rfind("\n", 0, room)
    return body[:cut].strip(), text[:len(text) - len(body) + cut].count("\n") + 2


def urls_in(prompt):
    """先に取りに行ってよいURL。開かないでほしいと書かれた依頼、鍵や招待の印が入りうる「?」付きのURLは除く。"""
    text, out, near = own_words(prompt), [], False
    if HANDS_OFF.search(text):
        return []
    kept = []
    for part in re.split(r"[。！\n]|(?<=[^\x00-\x7f])[?!]", text):
        words = re.sub(r"https?://[\x21-\x7e]+", " ", part)
        if re.search(r"\w", re.sub(DOMAIN, " ", words)):  # URLだけの行は、前の行の続きと見なす
            near = REFER.search(words) is not None
        kept.append(part if near else "")
    text = "\n".join(kept)
    for m in URL.finditer(text):
        # 日本語のパスは途中で切れる。続きが助詞でなければ、どこまでがURLか決められないので開かない
        if re.match(r"[^\x00-\x7f]", text[m.end():]) and not re.match(r"[をのみにがはともやでっ、。）」』】・]|(?:風|など|から|参考)", text[m.end():]):
            continue
        out.append(m.group(0).rstrip(".,;:!?*"))
    for m in DOMAIN.finditer(re.sub(r"https?://\S+", " ", text)):
        out.append("https://" + m.group(0))
    return [u for u in dict.fromkeys(out) if not re.search(r"[?@#]", u)][:2]


def context(prompt, agent, session, index):
    if re.match(r"\s*(?:[/$][\w:-]+|<(?:task-notification|command-|local-command))", prompt):
        return ""
    chosen = [(s, hits, d) for s, hits in choose(prompt, index) for d in [skill_dir(s, agent)] if d]
    if not chosen:
        return ""  # 「B案で進めて」のような続きの依頼では、前の状態を保つ
    names = [s["name"] for s, _, _ in chosen]
    session.data["design"] = design = CAN_FETCH and bool(DESIGN & set(names))
    given, listed = session.data.setdefault("given", []), session.data.setdefault("listed", [])
    found = prefetch(prompt, session) if CAN_FETCH and "reference-site-analysis" in names else []
    # 本文は、まだ渡していない物を1つだけ足す。呼び出し側が名指ししていれば、自分で読むので足さない
    body = next((x for x in chosen if x[0]["name"] not in given and x[0]["name"] not in prompt), None)
    if set(names) <= set(listed) and not body:
        return "\n".join(found).strip()[:LIMIT]
    by_name = {s["name"]: s for s in index["skills"]}
    route = follow(names, index)
    lines = ["この依頼の言葉に合うskillを、導入済みの一覧（skill-router）から機械で選んだ結果。", ""]
    for s, hits, d in chosen:
        lines.append(f"- {s['name']}：{s['when']}（一致した語：{'、'.join(hits[:3])}）\n  {d}/SKILL.md{'（本文は前に渡した）' if s['name'] in given else ''}")
    if route:
        rest = [(n, skill_dir(by_name[n], agent)) for n in route["skills"][1:] if n in by_name and n not in names]
        rest = [f"{n}（{d}/SKILL.md）" for n, d in rest if d]
        if rest or route.get("note"):
            lines.append(f"- 「{route['task']}」の続き：{' → '.join(rest) or 'なし'}。{route.get('note', '')}")
    lines += ["", "下に本文があるskillは、それが手順になる。本文が無い物は、その工程に入るときにSKILL.mdを読む。依頼と合わない物は使わなくてよい。",
              "使ったskillは、最初の返答に「使ったskill：名前」と1行で書く。返す形式が決まっている依頼では書かない。"]
    if design:
        lines.append("参考サイトの色や寸法は、MCPサーバー agent-skills の design_reference_fetch（無ければ "
                     f"`python3 -I {HERE}/design_reference_fetch.py <URL>`）で取った値を根拠にし、使った参照には取得ID（DRF-…）を添える。")
        lines += found
    if body:
        skill, _, folder = body
        text, rest = excerpt(folder / "SKILL.md", min(BODY, LIMIT - len("\n".join(lines)) - 300))
        lines.append(f"\n<skill name=\"{skill['name']}\" base=\"{folder}\">\n{text}\n</skill>")
        if rest:
            lines.append(f"{skill['name']} の本文はここまでが前半。続きは {folder}/SKILL.md の{rest}行目から。")
        given.append(skill["name"])
    session.data["listed"] = list(dict.fromkeys(listed + names))
    return "\n".join(lines)[:LIMIT]


def prefetch(prompt, session):
    """依頼文に書かれた参考サイトは、モデルの判断を待たずに取りに行く。同じ会話で同じURLは1回だけ。"""
    seen = session.data.setdefault("urls", [])
    urls = [u for u in urls_in(prompt) if u not in seen]
    if not urls:
        return []
    from design_reference_fetch import fetch, measured, report
    end, out = time.monotonic() + FETCH_SECONDS, []
    for u in urls:
        left = end - time.monotonic()
        if left < 2:
            out.append(f"\n{u} は時間が足りず、まだ取っていない。")
            continue
        r = fetch(u, seconds=left)
        seen.append(u)
        if measured(r):
            session.data.setdefault("fetched", []).append(r["id"])
        # 自動で足す分には、ページの文章を入れない。見出しや区画は、道具を呼んだときに返す
        text, room = report(r, words=False), 2400 // len(urls)
        out.append("\n<design-reference>\n" + (text if len(text) <= room else text[:room].rsplit("\n", 1)[0]) + "\n（区画と見出しを含む全部は design_reference_fetch で見られる）\n</design-reference>")
    return out


# ---------------------------------------------------------------- 返答の直後

TOUCHES_REFERENCE = re.compile(r"参考(?:サイト|にした|に(?:する|し)|元|例)|参照(?:サイト|先|元)|実在サイト|公式サイト|(?:サイト|公式)の(?:実測|実際の)")
STATES_VALUE = re.compile(r"#[0-9a-f]{6}(?![0-9a-z])|(?<![0-9a-z.])\d+(?:\.\d+)?(?:px|rem)(?![a-z])", re.I)
SAYS_UNFETCHED = re.compile(r"未取得|取得(?:していない|していません|できな|できません|は行っていない)|参照(?:サイト)?は(?:使っていない|使っていません|見ていない|見ていません)")
REMIND = ("この返答は参考サイトに触れて色や寸法の値も書いているが、この会話には参照の値を取得できた記録（取得ID DRF-…）が無い。"
          "参照に使うURLを design_reference_fetch（無ければ python3 -I {tool} <URL>）で取り、取れた値で案を直して取得IDを添える。"
          "取れない参照は「未取得」と書き、根拠から外す。直した返答の全文を出す。")


def tail(path, size=400_000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - size))
            return f.read().decode("utf-8", "replace")
    except (OSError, TypeError):
        return ""


def last_words(text):
    """ログの最後にある、モデルの返答。agyは返答をhookに渡さないので、ログから取る。"""
    for line in reversed(text.splitlines()):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "PLANNER_RESPONSE" and isinstance(d.get("content"), str) and d["content"].strip():
            return d["content"]
    return ""


def fetched_in(log):
    """道具の実行結果に、値が取れた印があるか。利用者やモデルが書いた文章の中の印は数えない。"""
    for line in log.splitlines():
        if not MARK.search(line):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        payload, message = d.get("payload"), d.get("message")
        if isinstance(payload, dict):  # Codex
            found = payload if str(payload.get("type", "")).endswith("_output") else ""
        elif isinstance(message, dict):  # Claude Code
            content = message.get("content")
            found = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(content, list) else ""
        else:  # agy
            found = d if d.get("type") not in (None, "USER_INPUT", "PLANNER_RESPONSE") else ""
        if MARK.search(json.dumps(found, ensure_ascii=False)):
            return True
    return False


def unsupported(data, session):
    """取得の記録が無いまま参考サイトの値を書いていれば、直し方を返す。1つの会話で1回だけ。"""
    if not session.data.get("design") or session.data.get("reminded") or data.get("stop_hook_active") or data.get("continuationActive"):
        return ""
    log = tail(data.get("transcript_path") or data.get("transcriptPath"), 5_000_000)
    answer = data.get("last_assistant_message") or last_words(log)
    if not (TOUCHES_REFERENCE.search(answer) and STATES_VALUE.search(answer)) or SAYS_UNFETCHED.search(answer):
        return ""
    if session.data.get("fetched") or fetched_in(log):
        return ""
    session.data["reminded"] = True
    return REMIND.format(tool=HERE / "design_reference_fetch.py")


# ---------------------------------------------------------------- hookの入口

def run_hook(agent, event, data):
    key = data.get("session_id") or data.get("conversationId") or data.get("transcript_path") or data.get("transcriptPath")
    session = Session(key and f"{agent}:{key}")
    if event == "compact":
        # 本文と取得結果が文脈から消えたので、次の依頼でもう一度足す。/clear は別の話になるので、全部を忘れる
        session.data = {} if data.get("source") == "clear" else {k: v for k, v in session.data.items() if k not in ("given", "listed", "urls")}
        session.save(merge=False)
        return {}
    if event == "stop":
        why = unsupported(data, session) if session.named else ""
        if why:
            session.save()
        return ({"decision": "continue" if agent == "agy" else "block", "reason": why}) if why else {}
    if agent == "agy" and data.get("invocationNum", 0) != 0:
        return {}  # agyはモデルを呼ぶたびに動く。依頼の最初だけ足す
    text = context(str(data.get("prompt") or data.get("lastUserInput") or ""), agent, session, load_index())
    session.save()
    if not text:
        return {}
    if agent == "agy":
        return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}


def hook(args):
    out = {}
    try:
        if os.environ.get("AGENT_SKILLS_HOOK") != "off":
            out = run_hook(args.agent, args.event, json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}"))
    except Exception as e:  # 案内が出せないだけで、依頼は止めない
        try:
            STATE.mkdir(parents=True, exist_ok=True)
            with open(STATE / "errors.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%F %T')} {args.agent} {args.event} {type(e).__name__}: {str(e)[:200]}\n")
        except OSError:
            pass
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
    return 0


# ---------------------------------------------------------------- MCP

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}
TOOLS = [
    {"name": "skill_search", "description": "依頼文に合う導入済みのskillを、理由と読む順番を付けて返す。まとまった制作、文章、論文、セキュリティ、調査、開発を始める前に使う。",
     "inputSchema": {"type": "object", "properties": {"request": {"type": "string", "description": "依頼文、またはやりたいこと"}}, "required": ["request"]},
     "annotations": {**READ_ONLY, "openWorldHint": False}},
    {"name": "skill_read", "description": "skillの本文（SKILL.md）と、付いている参照ファイルの一覧を返す。fileを渡すと、その参照ファイルを返す。",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "file": {"type": "string", "description": "例: references/prompts.md"}}, "required": ["name"]},
     "annotations": {**READ_ONLY, "openWorldHint": False}},
    {"name": "design_reference_fetch", "description": "参考サイトのHTMLとCSSを実際に取り、色、文字、余白、角丸、CSS変数の値と、区画、見出しの並びを表で返す。デザインの参照を使うときは、記憶の値ではなくこの結果を根拠にする。robots.txtなどで断られたサイトは、その旨を返す。",
     "inputSchema": {"type": "object", "properties": {"url": {"type": "string"}, "refresh": {"type": "boolean", "description": "控えを使わず取り直す"}}, "required": ["url"]},
     "annotations": {**READ_ONLY, "openWorldHint": True}},
]
INSTRUCTIONS = "導入済みのskillの検索と本文の取得、参考サイトの色と寸法の実測を行う。デザインで実在サイトを参照するときは design_reference_fetch の値と取得IDを使う。"


def text_files(folder):
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if p.is_file() and rel.as_posix() != "SKILL.md" and not any(x.startswith(".") or x == "__pycache__" for x in rel.parts):
            yield rel.as_posix()


def call_tool(name, args):
    index = load_index()
    if name == "design_reference_fetch":
        from design_reference_fetch import fetch, report
        return report(fetch(str(args["url"]), bool(args.get("refresh"))))
    if name == "skill_search":
        request = str(args["request"])
        chosen = choose(request, index, 5)
        found = chosen or similar(request, index, 5)
        rows = [f"- {s['name']}：{s['when']}（{'一致した語：' + '、'.join(hits[:3]) if hits else '説明文が近い'}）" for s, hits in found if skill_dir(s, "")]
        route = follow([s["name"] for s, _ in chosen], index)
        if route:
            rows.append(f"読む順（{route['task']}）：{' → '.join(route['skills'])}。{route.get('note', '')}")
        return "\n".join(rows) or "合うskillは無い。使わずに進めてよい。"
    if name == "skill_read":
        skill = next((s for s in index["skills"] if s["name"] == args["name"]), None)
        folder = skill and skill_dir(skill, "")
        if not folder:
            raise ValueError("その名前のskillは無い。skill_search で探す")
        files = list(text_files(folder))
        if args.get("file"):
            if args["file"] not in files:
                raise ValueError("そのファイルは無い。一覧: " + "、".join(files[:60]))
            data = (folder / args["file"]).read_bytes()
            if b"\0" in data or len(data) > 300_000:
                raise ValueError(f"文章ではないか、大きすぎる。直接開く: {folder / args['file']}")
            return data.decode("utf-8", "replace")
        more = "\n".join(f"- {f}" for f in files[:60]) or "- なし"
        return f"場所: {folder}\n\n{(folder / 'SKILL.md').read_text(encoding='utf-8')}\n\n付いているファイル:\n{more}"
    raise ValueError(f"無い道具: {name}")


def answer(msg):
    method, params = msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        known = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        return {"protocolVersion": asked if asked in known else known[-1], "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-skills", "version": "1.0.0"}, "instructions": INSTRUCTIONS}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [t for t in TOOLS if CAN_FETCH or t["name"] != "design_reference_fetch"]}
    if method == "tools/call":
        try:
            return {"content": [{"type": "text", "text": call_tool(params.get("name"), params.get("arguments") or {})}]}
        except KeyError as e:
            return {"content": [{"type": "text", "text": f"引数が足りない: {e}"}], "isError": True}
        except Exception as e:
            return {"content": [{"type": "text", "text": str(e)[:500]}], "isError": True}
    raise LookupError(method)


def mcp(_):
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict):
                raise ValueError
            if "id" not in msg or "method" not in msg:
                continue  # 通知には返事をしない
            reply["id"] = msg["id"]
            reply["result"] = answer(msg)
        except LookupError as e:
            reply["error"] = {"code": -32601, "message": f"Method not found: {e}"}
        except ValueError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("hook")
    p.add_argument("--agent", choices=("claude", "codex", "agy"), required=True)
    p.add_argument("--event", choices=("prompt", "stop", "compact"), default="prompt")
    p.set_defaults(run=hook)
    sub.add_parser("mcp").set_defaults(run=mcp)
    p = sub.add_parser("search")
    p.add_argument("request")
    p.set_defaults(run=lambda a: print(call_tool("skill_search", {"request": a.request})) or 0)
    args = ap.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
