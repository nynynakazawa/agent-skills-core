#!/usr/bin/env python3
"""依頼文に合うskillを選ぶ部品。hookとMCPサーバーの両方から使う。install.py connect が ~/.agents/skill-tools に置く。

  agent_skills.py hook --agent claude|codex|agy --event prompt|stop|compact   hookとして動く（標準入力にJSON）
  agent_skills.py mcp                                                          MCPサーバーとして動く（stdio）
  agent_skills.py search "依頼文"                                              何が選ばれるかを端末で見る

依頼の直前のhookは、次の順に決める。
  1. 依頼文の語に合うskillがあれば、その本文を渡す。
  2. 「続き」なら、この会話で使ったskillを思い出させる。要約で本文が消えていれば、もう一度渡す。
  3. 「適切なスキルを使って」や、skillがまだ1つも入っていない会話での作業の依頼なら、選定表を渡し、モデルに取りに行かせる。
  4. 雑談や質問には、何も足さない。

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
AGY_FORGETS = 1_500_000  # agyは要約を知らせない。ログがこれだけ伸びたら、渡した本文は消えたと見なす
LOG_MAX = 100_000_000  # 会話のログを1回に読む量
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


# ---------------------------------------------------------------- 語が一致しない依頼の種類

# 「手続き」「引き続きよろしく」「2日続けて」「続きが気になる」は、作業の続きではない
CONTINUE = re.compile(
    r"(?<!手)(?<!引き)(?:続き|つづき)(?:を|の?(?:作業|実装|修正|対応)を?)?[\s、]*(?:お願い|おねがい|頼|よろしく|や[っろ]|し[てよた]|進め|作|書|直|実装|始め|再開|から|で(?![すし])|は?[?？]|$|[。!！\n])"
    r"|(?:引き続き|ひきつづき)[\s、]*(?!よろしく|宜しく)\S{0,20}(?:して|進め|やって|お願い)"
    r"|残り(?:も|を|の(?:分|作業)[もを]?)[\s、]*(?:お願い|頼|よろしく|や[っろ]|して|進め)|そのまま(?:進めて|続けて|やって|お願い)"
    r"|(?<![日回度週年月間連])(?:続けて|つづけて|続行|再開)(?:して|しよう|したい|(?:くださ|下さ|ほし|欲し)い|くれ|もらえ|もらって(?:も)?(?:いい|よい|良い)|る|ます|お願い|です|か|ね|よ){0,8}(?:$|[。!！?？\n、])"
    r"|(?:さっき|先ほど|さきほど|前回|この前|こないだ|昨日)の?(?:続き|つづき|やつ|件|作業|修正|依頼|案|タスク)(?!.{0,12}(?:ありがと|助か|面白|おもしろ|よかった|良かった|どうな|どうだ|何|なん|だっけ|いつ|誰|覚えて))"
    r"|^\s*(?:次(?:に|へ)?(?:行って|いって|進んで|お願い)|(?:please )?(?:continue|carry on|keep going|go on|resume)(?: please)?)\s*[.!。！]*\s*$", re.I | re.M)
ASKS_SKILL = re.compile(
    r"(?<![ァ-ヴー])(?:skills?|スキル)\s*(?:を|も|で|から)?.{0,6}?(?:使(?:って|い(?:ながら|つつ|たい)|え|おう)|読(?:んで|み込んで)|選(?:んで|び)|呼(?:んで|び出して)|活用して|適用して|参照して|探して)(?!い|る|た|は|も(?!ら)|な[いかく])|(?<![ァ-ヴー])(?:skills?|スキル)で\s*(?:お願い|頼|やって)"
    r"|\buse (?:the |an? |any )?(?:right|appropriate|relevant|suitable|proper|best|matching)? ?skills?\b", re.I)
REFUSES_SKILL = re.compile(r"(?<![ァ-ヴー])(?:skills?|スキル)\s*(?:は|を|も)?\s*(?:使(?:わ(?:ず|な(?!いと|きゃ|ければ))|うな|う必要(?:は|も)?な|用しない)|読(?:まない|まず)|不要|いらない|要らない|(?:なし|無し)で)|(?:without|don't use|do not use) (?:any )?skills?\b", re.I)

_NOUN = ("作成|制作|製作|生成|実装|開発|設計|構築|修正|改修|改善|改良|更新|追加|変更|編集|整理|整形|分析|解析|調査|検討|検証|比較|評価|提案|立案|企画|計画|準備|用意|翻訳|要約|添削|校正|推敲|清書|執筆|"
         "レビュー|点検|チェック|監査|確認|リファクタ(?:リング)?|デザイン|レイアウト|セットアップ|設定|導入|移行|統合|連携|対応|変換|集計|計算|試算|見積(?:も?り)?|図解|リストアップ|ピックアップ|テスト|デバッグ|"
         "文字起こし|ブラッシュアップ|カスタマイズ|作業|抽出|分類|下書き|コーディング|調整|統一|削除|短縮|追記|転記|仕分け|[一-龥ァ-ヴー]{1,6}化")
_THING = ("資料|企画|提案書|議事録|スライド|レポート|報告書|見積書|請求書|契約書|手順書|マニュアル|一覧|リスト|コード|スクリプト|プログラム|ツール|ボット|機能|計画|台本|脚本|プレゼン|パワポ|エクセル|"
          "スプレッドシート|スケジュール|ロードマップ|カリキュラム|ポスター|チラシ|バナー|ロゴ|動画|テンプレ(?:ート)?|雛形|ひな形|(?<![一-龥])[表図案]|グラフ|文書|原稿|メール")
_TE = ("作って|つくって|書いて|直して|なおして|まとめて|整えて|考えて|決めて|組んで|仕上げて|進めて|調べて|比べて|訳して|探して|集めて|抜き出して|書き出して|洗い出して|作り直して|書き直して|書き換えて|(?<!どう)やって|"
       "足して|増やして|減らして|入れて|変えて|分けて|並べて|揃えて|描いて|つないで|繋いで|移して|見直して|練って|消して|外して|取り除いて|埋めて|(?:短|長|良|よ|見やす|読みやす|わかりやす|分かりやす|かっこよ)くして|(?:表|一覧|リスト|箇条書き|図|グラフ|スライド)にして|(?:" + _NOUN + ")(?:を)?して")
_STEM = "作り|つくり|書き|直し|まとめ|整え|決め|組み|仕上げ|進め|調べ|比べ|訳し|増やし|減らし|変え|描き|見直し|(?:" + _NOUN + ")(?:を)?し"
_END = r"(?=\s|$|[。、!！?？)）」…])"
WORK = re.compile(
    # 作って、作ってほしい、作ってもらえる？、作っておいて。文の途中の「作って楽しかった」は除く
    rf"(?:{_TE})(?:おいて|ちょうだい|頂戴|(?:くださ|下さ)い(?:ませ)?|くれ(?:る|ない|ます|ません)?|ほしい|欲しい|もら(?:える|えます|えない|えません|いたい|って(?:も)?(?:いい|よい|良い))|いただ(?:け|き)[ぁ-ん]{{1,6}}|です|ます|ん(?:だ|です)?|けど|が|か|ね|よ|な|の|ー){{0,8}}{_END}"
    rf"|(?:(?:{_NOUN})(?:を)?しと|作っと|書いと|直しと|まとめと|調べと|(?<!どう)やっと)(?:いて|け)[ぁ-ん]{{0,6}}{_END}"
    rf"|(?:{_STEM})(?:たい|なさい|ましょう)(?:です|ん(?:だ|です)?|けど|が|ね|よ|な|の|と思[ぁ-ん]{{1,5}}){{0,8}}{_END}"
    rf"|(?:{_THING}).{{0,15}}(?:{_TE})(?!い?[るた]|くれて|も|から|みた|よかっ|.{{0,6}}(?:疲|楽し))"
    rf"|(?:{_THING}|{_NOUN}).{{0,12}}(?:お願い|頼[むみ]|よろしく|(?:が|を)?(?:必要|ほしい|欲しい|要る))(?:です|なん|ん|し|な|ね|だ|けど){{0,8}}{_END}"
    rf"|(?:作れ|書け|直せ|まとめられ|組め|(?:{_NOUN})(?:を|って)?でき)(?:る|ます|ますか|ない|ません|ませんか)[?？]"
    r"|^\s*(?:please |can you |could you |help me |i (?:want|need|'d like) (?:you )?to |let'?s ){0,4}(?:build|create|make(?! sense| me )|write|draft|design|implement|refactor|fix|improve|add|update|analy[sz]e|review|"
    r"summari[sz]e|translate|plan|prepare|organi[sz]e|compare|convert|migrate|set up|optimi[sz]e|automate|generate|research)\s+\w", re.I | re.M)
HOW = re.compile(r"(?:どう|どこ|どの|なに|何|誰|だれ|いつ|なぜ|なんで|いくら)[^。!！\n]{0,30}(?:作れ|書け|直せ|まとめられ|組め|でき)[ぁ-ん]{1,5}[?？]")
# 読まずに済ませてよい小さな手直しと、仕事ではない話
SMALL = re.compile(r"typo|誤字|\d+行目|[1１一]行だけ|名前を?.{0,4}変え|変数名|とだけ|か(?:どうか)?(?:を)?\s*(?:確認|チェック)|(?:友達|友だち|彼女|彼氏|恋人|思い出|ご飯|ごはん|料理|カレー|弁当|ケーキ|お菓子)(?:を|でも)?(?:作|つく)", re.I)


def work_like(text):
    """作業の依頼らしいか。言い回しだけで見る。迷う物を拾っても、選定表が会話に1回入るだけで済む。"""
    return WORK.search(HOW.sub(" ", text)) is not None and not (len(text) < 60 and SMALL.search(text))


# ---------------------------------------------------------------- 会話ごとの記録

def newest(names):
    """主に使っている先頭の1件と、新しいほうから5件。"""
    first, *rest = dict.fromkeys(names)
    return [first, *rest[-5:]]


class Session:
    """同じ会話で、同じ本文を何度も足さないための記録。依頼の文章は残さない。"""

    LISTS = ("given", "listed", "opened", "fetched", "urls")
    IN_CONTEXT = ("given", "listed", "opened", "urls", "catalog", "nudged", "given_at")  # 要約されると文脈から消える物

    def __init__(self, key):
        self.named = bool(key)  # 会話を見分けられなければ、記録を残さない。別の会話と混ざるため
        self.path = STATE / (hashlib.sha256(str(key).encode()).hexdigest()[:20] + ".json")
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.named else {}
        except (OSError, ValueError):
            self.data = {}
        if self.data.get("given") and "last" not in self.data:  # 前の版の記録
            self.data["last"] = self.data["given"][::-1]
        self.loaded, self.cleared, self.switched = dict(self.data), False, False

    def forget(self, everything=False):
        """要約や/clearで文脈から消えた物を忘れる。世代を進め、先に読み込んでいた別のhookが古い記録を書き戻せないようにする。"""
        self.cleared = everything
        keep = ("read_to",) if everything else [k for k in self.data if k not in self.IN_CONTEXT]
        self.data = {**{k: self.data[k] for k in keep if k in self.data}, "generation": self.data.get("generation", 0) + 1}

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
        try:
            now = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            now = {}
        if self.cleared:
            self.data["generation"] = now.get("generation", 0) + 1
        elif now.get("generation", 0) != self.loaded.get("generation", 0):
            return
        if self.data.get("read_to", 0) >= self.loaded.get("read_to", 0):  # 相手のほうが先まで読んでいれば、そこから続ける
            self.data["read_to"] = max(now.get("read_to", 0), self.data.get("read_to", 0))
        if merge:
            mine, theirs, old = (x.get("last", []) for x in (self.data, now, self.loaded))
            if mine != old and theirs != old:  # 両方が足した。新しい作業に移った側があれば、それを先頭にする
                self.data["last"] = newest(mine + theirs if self.switched else theirs + mine)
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
    words = own_words(prompt)
    if REFUSES_SKILL.search(words):
        return ""
    chosen = [(s, hits, d) for s, hits in choose(prompt, index) for d in [skill_dir(s, agent)] if d]
    if not chosen:
        return unmatched(words, agent, session, index)
    names = [s["name"] for s, _, _ in chosen]
    session.data["design"] = design = CAN_FETCH and bool(DESIGN & set(names))
    given, listed = session.data.setdefault("given", []), session.data.setdefault("listed", [])
    found = prefetch(prompt, session) if CAN_FETCH and "reference-site-analysis" in names else []
    loaded = in_context(session)
    # 本文は、まだ文脈に無い物を1つだけ足す。呼び出し側が名指ししていれば、自分で読むので足さない
    body = next((x for x in chosen if x[0]["name"] not in loaded and x[0]["name"] not in prompt), None)
    # 続きの依頼と要約のあとで使う。本文を渡す物を先頭に置く
    session.data["last"], session.switched = list(dict.fromkeys(([body[0]["name"]] if body else []) + names)), True
    if set(names) <= set(listed) and not body:
        return "\n".join(found).strip()[:LIMIT]
    by_name = {s["name"]: s for s in index["skills"]}
    route = follow(names, index)
    lines = ["この依頼の言葉に合うskillを、導入済みの一覧（skill-router）から機械で選んだ結果。", ""]
    for s, hits, d in chosen:
        lines.append(f"- {s['name']}：{s['when']}（一致した語：{'、'.join(hits[:3])}）\n  {d}/SKILL.md{'（本文は前に渡したか、読んである）' if s['name'] in loaded else ''}")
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


def catalog(index, agent):
    """選定表。依頼文から選ぶ語が無いskillは、作業の途中やほかのエージェントが使う物なので載せない。"""
    rows, group = [], None
    for s in index["skills"]:
        if s.get("triggers") and skill_dir(s, agent):
            if s.get("group") != group:
                group = s.get("group")
                rows.append(f"【{group}】")
            rows.append(f"- {s['name']}：{s['when']}")
    return "\n".join(rows)


def in_context(session):
    """本文が、いまの文脈に残っているskill。"""
    return set(session.data.get("given", [])) | set(session.data.get("opened", []))


def used_before(session, index, agent):
    """この会話で使ったskill。[(名前, 置き場)]"""
    by_name = {s["name"]: s for s in index["skills"]}
    return [(n, d) for n in session.data.get("last", []) if n in by_name for d in [skill_dir(by_name[n], agent)] if d]


def restore(why, used, session):
    """使っていたskillの本文を、もう一度渡す。"""
    (name, folder), rest = used[0], used[1:]
    lines = [why + "この手順に従って続ける。今の作業と合わなければ使わなくてよい。"]
    if rest:
        lines.append("ほかに使っていた物（その工程に入るときに読む）：" + "、".join(f"{n}（{d}/SKILL.md）" for n, d in rest))
    text, more = excerpt(folder / "SKILL.md", min(BODY, LIMIT - len("\n".join(lines)) - 300))
    lines.append(f"\n<skill name=\"{name}\" base=\"{folder}\">\n{text}\n</skill>")
    if more:
        lines.append(f"{name} の本文はここまでが前半。続きは {folder}/SKILL.md の{more}行目から。")
    session.data["given"] = list(dict.fromkeys(session.data.get("given", []) + [name]))
    return "\n".join(lines)[:LIMIT]


def unmatched(words, agent, session, index):
    """依頼文の語では選べなかったとき。続き、skillの催促、作業の依頼のどれかなら、次にすることを渡す。"""
    data = session.data
    asks = ASKS_SKILL.search(words) and not any(s["name"] in words for s in index["skills"])
    again = CONTINUE.search(words)
    if not (asks or again or work_like(words)):
        return ""
    used, loaded = used_before(session, index, agent), in_context(session)
    names = "、".join(n for n, _ in used)
    if used and not asks:
        if used[0][0] not in loaded:
            return restore("この会話で前に使っていたskillの本文が文脈から消えたので、もう一度渡す。", used, session)
        here, gone = ("、".join(n for n, _ in used if (n in loaded) == there) for there in (True, False))
        gone = f"ほかに使っていた物：{gone}。本文は文脈に無いので、その工程に入るときに skill_read で読む。" if gone else ""
        if again:
            return f"続きの依頼。この会話で使っているskill：{here}。本文は前に渡したか、読んである。その手順の続きから進める。{gone}"
        # 途中で別の作業に移ったときのために、同じ状態につき1回だけ知らせる
        if data.get("catalog") or data.get("nudged") == sorted(loaded):
            return ""
        data["nudged"] = sorted(loaded)
        return f"この会話に入っているskill：{here}。{gone}この依頼がその続きなら、そのまま進める。別の種類の作業なら、MCPサーバー agent-skills の skill_search で合う物を探し、skill_read で読んでから始める。"
    if data.get("catalog"):
        return "選定表は前に渡した。依頼に合うskillをそこから選び、skill_read で本文を取得してから始める。合う物が無ければ使わずに進める。" if asks or again else ""
    table = catalog(index, agent)
    if not table:
        return ""
    data["catalog"] = True
    if asks:
        why = "skillを使うように頼まれた。依頼の中身が書かれていなければ、直前までの作業に合わせて選ぶ。それもわからなければ、何をするかをユーザーに聞く。"
    elif again:
        why = "続きの依頼だが、この会話には使ったskillの記録が無い。先に、会話、作業フォルダ、残っている記録から前の作業の中身を確かめ、それに合わせて選ぶ。わからなければユーザーに聞く。"
    else:
        why = "作業の依頼だが、この会話にはskillの手順がまだ入っていない。"
    base = next(d for s in index["skills"] for d in [skill_dir(s, agent)] if d).parent
    return "\n".join([
        why, "作業を始める前に、次の順でskillを取得する。",
        "1. 下の選定表から、依頼の中身に合う物を選ぶ。迷うときは、MCPサーバー agent-skills の skill_search に依頼の中身を渡す。",
        f"2. 選んだ物の本文を skill_read（name に名前）で取得し、読んでから始める。道具が無ければ {base}/<名前>/SKILL.md を開く。",
        "3. 使ったskillは、最初の返答に「使ったskill：名前」と1行で書く。返す形式が決まっている依頼では書かない。",
        "短い依頼でも、表に合う物があれば取得を省かない。自分の知識だけで始めてよいのは、表に合う物が無いときだけ。" + (f"この会話で前に使った物：{names}。" if names else ""),
        "", "選定表", table])[:LIMIT]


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


def log_size(data):
    try:
        return os.path.getsize(data.get("transcript_path") or data.get("transcriptPath"))
    except (OSError, TypeError, ValueError):
        return 0


def note_opened(data, session, index):
    """モデルが自分で読んだskillを、前回の続きから読んで記録する。数えるのは道具の呼び出しだけ。"""
    names, found, lines, failed = {s["name"] for s in index["skills"]} - {"skill-router"}, [], [], set()
    try:
        with open(data.get("transcript_path") or data.get("transcriptPath"), "rb") as f:
            size, at = f.seek(0, 2), session.data.get("read_to", 0)
            if at > size:  # ログが作り直された
                at = 0
                session.data.pop("given_at", None)
            at = f.seek(max(at, size - LOG_MAX))
            for line in f:
                if not line.endswith(b"\n"):
                    break  # 書いている途中の行は、次に読む
                at += len(line)
                if b"SKILL.md" in line or b"skill_read" in line or b'"Skill"' in line or b'"is_error":true' in line.replace(b" ", b""):
                    lines.append(line)
            session.data["read_to"] = at
    except (OSError, TypeError, ValueError):
        return
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        payload, message = d.get("payload"), d.get("message")
        if isinstance(payload, dict):  # Codex
            calls = [payload] if str(payload.get("type", "")).endswith("_call") else []
        elif isinstance(message, dict):  # Claude Code
            content = message.get("content")
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            calls = [b for b in blocks if b.get("type") == "tool_use"]
            failed |= {b.get("tool_use_id") for b in blocks if b.get("is_error")}
        else:  # agy
            calls = d.get("tool_calls") or []
        for call in calls:
            found += [(n, whole, call.get("id")) for n, whole in skills_read_by(call)]
    found = [(n, whole) for n, whole, call_id in found if n in names and not (call_id and call_id in failed)]
    if found:
        whole = [n for n, w in found if w]
        if whole:
            session.data["opened"] = list(dict.fromkeys(session.data.get("opened", []) + whole))
            session.data.setdefault("given_at", at)
        session.data["last"] = newest(session.data.get("last", []) + [n for n, _ in found])


SHELLS = {"Bash", "exec", "exec_command", "shell", "shell_command", "local_shell", "run_command"}


def skills_read_by(call):
    """道具の呼び出し1つから、読んだskillを返す。[(名前, 全文か)]。端末のコマンドは一部しか読まないことがあるので、全文とは数えない。"""
    def plain(v):  # 引数は、JSONを文字にした形や、もう一度引用符で囲んだ形でも来る
        try:
            return json.loads(v) if isinstance(v, str) else v
        except ValueError:
            return v
    if not isinstance(call, dict):
        return []
    name, args = str(call.get("name")), plain(call.get("input") or call.get("arguments") or call.get("args") or {})
    if name == "call_mcp_tool" and isinstance(args, dict):  # agy
        name, args = str(plain(args.get("ToolName"))), plain(args.get("Arguments"))
    text = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    paths = re.findall(r"([\w-]+)[\\/]+SKILL\.md", text)
    if isinstance(args, dict):
        if name == "Skill":
            return [(str(args.get("skill")), True)]
        if name.endswith("skill_read"):
            return [(str(args.get("name")).strip('"'), not args.get("file"))]
        if name in ("Read", "read_file", "view_file"):
            return [(p, not re.search(r"(?i)\"(?:limit|offset|startline|endline)", text)) for p in paths]
    if name not in SHELLS or len(text) > 2000 or "<<" in text:
        return []
    # Codexは、道具を呼ぶ短いプログラムを exec に渡す
    found = [(m[1], not re.search(r"\bfile\b", o)) for o in re.findall(r"skill_read\s*\(\s*\{([^}]*)\}", text) for m in [re.search(r"\bname\W{1,8}([\w-]+)", o)] if m]
    if re.search(r"\b(?:cat|sed|head|nl|less|bat)\b", text) and not re.search(r"sed -i|(?:>|\btee\b)\s*\S*SKILL", text):
        found += [(p, False) for p in paths]
    return found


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
    if agent == "agy" and event == "prompt" and data.get("invocationNum", 0) != 0:
        return {}  # agyはモデルを呼ぶたびに動く。依頼の最初だけ足す
    index = load_index()
    forgot = session.named and agent == "agy" and event == "prompt" and "given_at" in session.data and not 0 <= log_size(data) - session.data["given_at"] <= AGY_FORGETS  # 縮んでいれば、作り直されたログ
    if forgot:
        session.forget()
    if session.named:
        note_opened(data, session, index)
    if event == "compact" and data.get("source") == "clear":
        session.forget(everything=True)  # 別の話になる
        session.save(merge=False)
        return {}
    if event == "compact":
        # 本文と取得結果が文脈から消えた。作業の途中で要約されることもあるので、次の依頼を待たずに本文を戻す
        session.forget()
        used = used_before(session, index, agent)
        text = restore("会話が要約されたので、使っていたskillの本文をもう一度渡す。", used, session) if used else ""
        session.save(merge=False)
        return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}} if text else {}
    if event == "stop":
        why = unsupported(data, session) if session.named else ""
        session.save()
        return ({"decision": "continue" if agent == "agy" else "block", "reason": why}) if why else {}
    text = context(str(data.get("prompt") or data.get("lastUserInput") or ""), agent, session, index)
    if in_context(session) or session.data.get("catalog"):  # 文脈にある物のうち、いちばん古い物の位置
        session.data.setdefault("given_at", session.data.get("read_to", 0))
    session.save(merge=not forgot)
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
        if not chosen:  # 文字の重なりで当てに行くと外れる。表を見て、意味で選んでもらう
            return "語の一致で選べるskillは無い。下の選定表から、依頼の中身に合う物を選んで skill_read で読む。合う物が無ければ、使わずに進めてよい。\n\n" + catalog(index, "")
        rows = [f"- {s['name']}：{s['when']}（一致した語：{'、'.join(hits[:3])}）" for s, hits in chosen if skill_dir(s, "")]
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
