# agent-skills-core

デザイン、文章、セキュリティ、調査、開発のskillを1つの分類ツリーで管理し、Claude Code、Codex、Museの全導入先へ同じ内容で入れるリポジトリ。Antigravity（agy）からも同じ物が見える。作業を頼むと、入口の `skill-router` がツリーをたどって、合うskillを選ぶ。

自作のskillは、このリポジトリに直接置く。`japanese-writing` と `english-writing` は、公開リポジトリ [nynynakazawa/anti-slop-writing](https://github.com/nynynakazawa/anti-slop-writing)（MIT）の版に、ほかのskillとの分担を書き足したものである。他者のskillはGitのsubmoduleで大元を参照し、コミットを固定する。由来、ライセンス、評価、導入先は [manifest.json](manifest.json) にまとめてある。

## 枝分かれ

使う場面、重ねる順番、外した名前は [INDEX.md](INDEX.md) にある。どちらも `manifest.json` から作る。

<!-- tree:begin -->
```text
router/                                     入口
└─ skill-router                             自作
design/                                     デザイン
├─ workflow/                                制作の進め方
│  ├─ site-app-design-workflow              自作
│  └─ reference-site-analysis               自作
├─ build/                                   画面を作る
│  ├─ direction/                            見た目の方向を決める
│  │  ├─ frontend-design                    大元 anthropics/skills
│  │  └─ design-taste-frontend              大元 Leonxlnx/taste-skill（任意導入）
│  └─ polish/                               作り込みと仕上げ
│     ├─ impeccable                         大元 pbakaus/impeccable
│     └─ make-interfaces-feel-better        大元 jakubkrehel/make-interfaces-feel-better
└─ review/                                  点検する
   ├─ guidelines/                           UIの一般的な指針
   │  └─ web-design-guidelines              大元 vercel-labs/agent-skills
   └─ accessibility/                        アクセシビリティ
      └─ accessibility-engineering          大元 addyosmani/agent-skills
writing/                                    文章
├─ composition/                             構成と声（記事と本）
│  ├─ article-writing                       自作
│  └─ cognitive-rhythm-writing              大元 k16shikano氏のGist
├─ academic/                                論文と技術書
│  ├─ academic-writing                      自作
│  └─ japanese-tech-writing                 大元 k16shikano氏のGist
├─ japanese/                                日本語の語句と表記
│  └─ japanese-writing                      自作
└─ english/                                 英語の語句と表記
   └─ english-writing                       自作（blader/humanizer を束ねる）
security/                                   セキュリティ（防御と点検）
├─ audit/                                   脆弱性を探す
│  └─ security-audit                        大元 cloudflare/security-audit-skill
├─ coding/                                  安全な書き方
│  └─ security-best-practices               大元 openai/skills
└─ supply-chain/                            依存と外部の部品
   ├─ supply-chain-risk-auditor             大元 trailofbits/skills
   └─ skill-scanner                         大元 getsentry/skills
research/                                   調査
├─ web/                                     Web全般
│  └─ web-research                          自作（firecrawl/cli を束ねる）
├─ academic/                                学術文献
│  └─ literature-review                     大元 K-Dense-AI/scientific-agent-skills
└─ trends/                                  直近の評判
   └─ last30days                            大元 mvanhorn/last30days-skill
dev/                                        開発
├─ debugging/                               不具合の原因を突き止める
│  └─ systematic-debugging                  大元 obra/superpowers
├─ verification/                            終わったと言う前の確認
│  └─ verification-before-completion        大元 obra/superpowers
└─ browser/                                 ブラウザの操作とテスト
   └─ playwright-cli                        大元 microsoft/playwright-cli
```
<!-- tree:end -->

## 新しいPCに入れる

```bash
git clone https://github.com/nynynakazawa/agent-skills-core.git
cd agent-skills-core
python3 install.py fetch                     # 他者のskillを、固定した版で取る
python3 install.py backup ~/skills-backup    # 今の状態を保存する
python3 bootstrap.py --dry-run               # 予定を見る
python3 bootstrap.py                         # 入れる（Codexのhookも信頼するなら --trust-codex-hooks を付ける）
```

非公開分も使う端末では、`fetch` の前に、隣のフォルダへ取っておく（権限が要る）。フォルダの名前は、公開分のフォルダの名前に `-private` を付けた物にする。違う名前だと見つからない。

```bash
git clone https://github.com/nynynakazawa/agent-skills-private.git ../agent-skills-core-private
```

`bootstrap.py` は、[registry.json](registry.json) の構成要素を、入れられる物から順に入れる。

| 構成要素 | 役割 | 無いとき |
|---|---|---|
| このリポジトリ | skillの分類と導入 | |
| `agent-skills-private`（非公開） | 事業、個人用途、連携のskill。隣の `agent-skills-core-private` フォルダにあれば重ねて入れる | 飛ばす |
| `ai-roles`（非公開） | モデルの担当分けと、Claude Code、Codex、agyの権限設定 | 飛ばす |
| [bindery](https://github.com/nynynakazawa/bindery) | エージェントが共有する記憶 | 入れ方を案内する |

それぞれ独立した版管理を持ち、合併はしない。非公開の物に届かないPCでも、このリポジトリだけで導入は完結する。`ai-roles` を入れると、3つのツールが承認を求めずに動くようになる。要らなければ `--no-roles` を付ける。

## 作業に合うskillが選ばれる仕組み

指示文だけだと、短い依頼ではモデルが読み飛ばすことがある。そこで、指示文のほかに、モデルの判断を通らない仕組みを2つつなぐ。どちらも `bootstrap.py`（または `install.py connect`）が設定する。

| 仕組み | すること | モデルの判断 |
|---|---|---|
| 依頼の直前のhook | 下の順に、依頼に合う案内を足す。依頼文の語（`manifest.json` の `triggers`）からskillを選び、読む順番と、最初のskillの本文を文脈に足す。デザインの依頼に参考サイトのURLがあれば、HTMLとCSSを先に取って値の表も足す | 通らない |
| 返答の直後のhook | デザインの返答に参考サイトの話と色や寸法の値があるのに、その会話で値を取れた記録が1つも無ければ、1回だけ直させる。どのサイトの値かまでは照合しない | 通らない |
| MCPサーバー `agent-skills` | `skill_search`、`skill_read`、`design_reference_fetch` の3つの道具を出す | 使うかはモデルが決める |
| 指示文 | `skill-router` を読み、使ったskillを最初に書く | モデルが従う |

```bash
python3 install.py connect --dry-run              # 予定
python3 install.py connect --trust-codex-hooks    # つなぐ
python3 install.py connect --remove               # 外す
python3 ~/.agents/skill-tools/agent_skills.py search "カフェのLPを作りたい"   # 何が選ばれるかを見る
```

依頼の直前のhookは、次の順に決める。

| 依頼 | 足す物 |
|---|---|
| `triggers` の語がある（「カフェのLPを作りたい」） | 合うskillの本文と、読む順番 |
| 「続きお願い」「さっきのやつ直して」など | この会話で使ったskillの名前。本文が文脈から消えていれば本文。記録が無い会話では選定表 |
| 「適切なスキル使って」など | 選定表と、`skill_read` で本文を取ってから始める指示 |
| どれでもないが、作業の依頼らしい（「会議の議事録まとめて」） | 会話にskillがまだ無ければ、選定表と同じ指示。別のskillが入っていれば、探し直し方を1行 |
| 雑談、質問、1か所の小さな手直し、「スキルは使わないで」 | 何も足さない |

- 選定表は、入れたskillの名前と使う場面の一覧で、1つの会話に1回だけ渡す。40件で約1,700字ある。作業の依頼かどうかは、「〜して」「〜したい」「〜お願い」などの言い回しで見分ける。
- 会話が要約されると、使っていたskillの本文をすぐに渡し直す。agyは要約を知らせないので、ログが約1.5MB伸びたら、次の依頼で渡し直す。使ったskillには、モデルが自分で読んだ物も含む。会話のログにある道具の呼び出しから拾い、依頼の文章は記録しない。
- 本文を足すのは、会話ごと、skillごとに1回だけで、1回に9,000字までとする（要約のあとは数え直す）。`AGENT_SKILLS_HOOK=off` で止まる。
- `skill_search` は、語の一致が無ければ選定表を返す。
- hookは、失敗しても依頼を止めない。失敗は `~/.cache/agent-skills/state/errors.log` に残る。
- 依頼文にあるURLは、参考サイトとして選ばれたときだけ、モデルが読む前に取りに行く。会話の途中で足したURLも、1回ずつ取る。「開かないで」と書かれた依頼、`?` 付きのURL、手元や社内のアドレスは開かない。
- Codexは、信頼したhookだけを動かす。`--trust-codex-hooks` は、このリポジトリが作る3件だけを信頼済みとして記録する。付けなければ、Codexで `/hooks` を開いて自分で信頼する。信頼はhookのコマンドに対する物なので、`~/.agents/skill-tools/` の中身を更新しても聞き直されない。付ける前に `tools/runtime/` を読む。
- 書き換える前の設定は `~/.local/state/writing-design-skills/connect/` に残る。変えるのは、このリポジトリが足した項目の起動コマンドだけで、そこに自分で足した設定（`enabled = false` など）は残る。ほかのhook、MCPサーバー、権限の設定には触らない。形を読み取れない設定ファイルは、書かずに「保留」と出す。
- サブエージェントへの依頼文には、Claude Codeの依頼直前のhookが動かない。任せる側が、使うskillを依頼文に書く。

指示文と、選ぶ元になる情報は次のとおり。

1. `bootstrap.py`（または `install.py rules`）が、`CLAUDE.md` と `AGENTS.md`、agyがあれば `GEMINI.md` の末尾に、作業の前に `skill-router` を読む指示を足す。印の外は変えない。足すのは `skill-router` が入っている構成だけである。前の版は `~/.local/state/writing-design-skills/rules/` に残る。`install.py rules --remove` で外れる。
2. `skill-router` には、その環境に入れたskillだけのツリー、重ねる順番、食い違ったときの決まりが入っている。導入のたびに `manifest.json` から作る。
3. エージェントはツリーから葉を選び、そのSKILL.mdを読んで始める。

指示文を足すのは、Codex（codex-cli 0.180.0-alpha.5.1で確認）が、起動時の一覧にskillの名前しか出さないためである。説明文を整えるだけでは、名前から用途がわからないskillが選ばれない。

## コマンド

`apply` は、`manifest.json` の `retired` にある名前のskillも退避して外す。先に `apply --dry-run` で予定を確かめる。

Python 3.8以上とGitで動く。`tools/list_skills.py` は `claude` と `codex` も使う。

```bash
python3 install.py fetch             # submoduleを固定した版で取る（最初と、版を変えたとき）
python3 install.py verify            # 版、ライセンス、SKILL.mdを検査する
python3 install.py status            # 導入先ごとの状態
python3 install.py diff --stat       # 変わるファイル。--statを外すと中身の差分
python3 install.py apply --dry-run   # 変更の予定だけ
python3 install.py apply             # 適用
python3 install.py restore <退避ID>  # 適用前に戻す
python3 install.py backup <保存先>   # 導入先を丸ごと保存し、元と照合する
python3 install.py compare <保存先>  # その保存と今の導入先を比べる
python3 install.py tree --write      # manifestを直したあと、READMEのツリーとINDEX.mdを作り直す
python3 install.py rules --dry-run   # CLAUDE.md、AGENTS.md、GEMINI.mdに足す指示を見る
python3 install.py connect --dry-run # hookとMCPサーバーの設定を見る
```

同じ内容で何度 `apply` しても、2回目からは何も変わらない。終了コードは、0が完了、1が差分や問題あり、2がエラーで停止、3が「一部だけ済み、触っていない物が残っている」を表す。

一部だけを入れるときは `--category writing/japanese`、`--skill article-writing`、`--target codex` で絞る。`--category` を付けたときは、撤去を行わない。

任意導入の `design-taste-frontend` は、次のように全コマンドへ `--with` を付ける。付けずに `apply` すると外れる。

```bash
python3 install.py fetch --with design-taste-frontend
python3 install.py apply --with design-taste-frontend
```

入れたくない物は `--without impeccable` のように書く。入っていれば退避して外す。これも全コマンドに付ける。

## 入れ方

実体は `~/.agents/skills` に1つだけコピーし、Claude CodeとCodexの置き場にはそこへのシンボリックリンクを置く。

agyも `~/.agents/skills` を直接読むので、専用の置き場やラッパーは要らない（agy 1.6.4で確認）。`~/.gemini` 側に同じ名前の物があると、そちらが優先される。

Codexは `~/.agents/skills` と `~/.codex/skills` の両方を読む。両方にコピーを置くと同じ名前が一覧に2回出るが、片方がリンクなら1回になる（codex-cli 0.180.0-alpha.5.1で確認）。リポジトリへ直接リンクしないのは、ブランチの切り替えや未取得のsubmoduleで、使用中のskillが消えるのを避けるためである。

例外は2つある。`impeccable` は大元がClaude用とCodex用を分けて配っているので、Claude側にはClaude用のコピーを置く。Museの `~/workspace/custom-skills` は、リンクを読めるか未確認なのでコピーにする。

`last30days` は、Claude Codeで同じ名前のプラグインが有効なら、Claude側には入れない。あとから有効にしたときは、次の `apply` がClaude側のリンクを退避して外す。両方入れると一覧に2回出る。

別のリポジトリのskillを1つに束ねた物（`web-research`、`english-writing`）では、中の `SKILL.md` を `GUIDE.md` に改名し、リンクも合わせる。そのまま入れると、別のskillとして一覧に出るおそれがある。

## 消えないようにしていること

保存先のフォルダ名と導入済みの印には、改名前の名前 `writing-design-skills` を使い続けている。変えると、前に入れた物を見分けられなくなるためである。

- 置き換える物と外す物は、`~/.local/state/writing-design-skills/backups/<退避ID>/` に移す。削除はしない。
- 適用は、入れる物をすべて用意し、元の状態を台帳に書いてから始める。台帳は別名で書き切ってから置き換えるので、途中で止まっても `restore` で戻せる。
- `restore` は、退避した物が無い、または中身が変わっていると、その場所を「未復元」と示して終了コード3で終わる。退避した物を戻せば、同じコマンドで続きができる。
- 中身が棚卸し時の記録（`known-digests.json`）にも、このリポジトリが入れた記録にも一致しない物は、「要確認」として触らない。その実体へのリンクも、新しくは張らない（「保留」）。ほかの物は適用するので、残った物の一覧を最後に出す。
- 「要確認」の物は `diff --skill <名前>` で中身を確かめる。置き換えるなら `apply --skill <名前> --force-known-name` を使う。`--dry-run` を付けると、強制で置き換える物が「強制更新」「強制撤去」と出る。`--skill` を付けないと、「要確認」の全部が対象になる。
- manifestに名前が無いskillには触らない。

## 一覧に出るか確かめる

```bash
python3 -I tools/list_skills.py
```

ClaudeとCodexの構成ごとと、agyの一覧に、各skillが1回ずつ出るかを調べる。agyには一覧を出すコマンドが無いので、本人に答えさせた結果を数える。Gitを使わず、配布物で別のマシンへ入れる手順は [docs/package-install.md](docs/package-install.md) にある。

## impeccableの通信

`impeccable` は、最初に使ったときに本体のプログラムをGitHubから取る。環境変数では止まらない。先に置いて避ける方法と、使わない場合の指定は [docs/impeccable-network.md](docs/impeccable-network.md) にある。

## skillを足す

1. スター数、導入数、更新日、ライセンスを大元のページで確かめる。`skill-scanner` で中身を調べ、自分でも読む。
2. 分類に合う場所へ、自作ならフォルダを作り、他者の物なら `git submodule add` で置く。
3. `manifest.json` に、分類（`category`）、役割（`role`）、使う場面（`when`）、依頼文から選ぶための語（`triggers`、正規表現。選ばない語は `triggers_not`）を書く。ほかと重なるなら、`routes`（重ねる順番）と `rules`（食い違ったときの決まり）も書く。
4. `python3 install.py tree --write` と `python3 install.py verify` を通す。空の枝、案内に出てくる無い名前、READMEとの食い違いは `verify` が見つける。

個人、事業、私生活に関わるskillは、公開のこのリポジトリに入れず、非公開分に入れる。

## 大元の版を上げる

1. submoduleのフォルダで新しいコミットを取り、差分を読む。skillは指示文なので、知らない通信やコマンドが増えていないかを見る。
2. `manifest.json` の `ref`、`commit`、`rating` を直し、`git add <submodule>` で版を登録する。
3. `python3 install.py verify` と `python3 -m unittest discover -s tests` を通す。
4. `diff` で変わる中身を確かめてから `apply` する。

大元に加える変更は `manifest.json` の `transforms` に書く。置き換える箇所の数が想定と違えば止まるので、大元が変わったことに気づける。

## 使われ方を測る

```bash
python3 -I tools/usage_report.py
```

skillの一覧に名前が載っただけのログと、使った記録があるログを分けて数える。数え方と、数えられない形は、スクリプトの先頭に書いてある。

## 配布物を作る

```bash
python3 install.py build <出力先> --originals <棚卸し時の原本のフォルダ>
```

隣に非公開分があると、配布物の `overlay/` に一緒に入る。公開する配布物は、必ず `--overlay none` を付けて作る。

`--originals` は省ける。付けると、配布物の `diff` が、手直しされた箇所を原本との差分で出せる。中身が棚卸しの記録と違う原本は入らない。非公開の配布物に入れるなら `--unverified-originals` を付ける。

## ライセンス

自作の物（`install.py`、`connect.py`、`bootstrap.py`、`router/`、`tools/`、`tests/`、`docs/`、`writing/shared/` と、分類ツリーで「自作」と付いたskillの本文）は [MIT](LICENSE) とする。`japanese-writing` の本文の一部は、k16shikano氏のGist（[Unlicense](licenses/k16shikano-gist-Unlicense.txt)）と一致する。`licenses/` には、大元から写したライセンス文を置く。submoduleで参照する物に、このリポジトリのMITは及ばない。

他者のskillは、それぞれのライセンスに従う。導入時に、各skillのフォルダへライセンス文と `.skill-source.json`（大元、コミット、変更の有無）を入れる。`web-design-guidelines` の大元にはLICENSEファイルが無く、READMEに「MIT」とだけ書かれている。`firecrawl/cli` も同じで、`package.json` に「ISC」とだけ書かれている。どちらも、その記載を写した通知を `licenses/` に置き、導入時に同梱する。`supply-chain-risk-auditor` はCC BY-SA 4.0なので、本文を変えて配るなら同じ条件にする。
