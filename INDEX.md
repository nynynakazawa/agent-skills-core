# 分類の索引

`python3 install.py tree --write` が `manifest.json` から作る。直接書き換えない。

## router（入口）

### skill-router

分類: `router`（入口）。本文は自作

- 使う場面: まとまった作業を始める前。合うskillが無くて探すときも
- 役割: どのskillを読むかを決める入口。分類ツリー、重ねる順番、優先順位を持つ

## design（デザイン）

### site-app-design-workflow

分類: `design/workflow`（制作の進め方）。本文は自作

- 使う場面: サイト、LP、アプリの画面を新しく作る、または全面的に作り直す。最初に読む
- 役割: 新規制作の入口。ヒアリング、一枚絵、了承、実装の順を守らせる

### reference-site-analysis

分類: `design/workflow`（制作の進め方）。本文は自作

- 使う場面: 参考にしたいサイトのURLが決まっていて、作り方を詳しく調べる
- 役割: 特定の参考サイトのHTML、CSS、素材を集めて調べる

### frontend-design

分類: `design/build/direction`（見た目の方向を決める）。大元は [anthropics/skills](https://github.com/anthropics/skills)（Apache-2.0）

- 使う場面: 新しい画面の色、書体、構図の方向を決める
- 役割: 画面の美術の方向（色、書体、構図）

### design-taste-frontend

分類: `design/build/direction`（見た目の方向を決める）。大元は [Leonxlnx/taste-skill](https://github.com/Leonxlnx/taste-skill)（MIT）。任意導入

- 使う場面: ユーザーが design-taste-frontend か tasteskill を名指しした
- 役割: LPとサイトの制作キット（任意導入）

### impeccable

分類: `design/build/polish`（作り込みと仕上げ）。大元は [pbakaus/impeccable](https://github.com/pbakaus/impeccable)（Apache-2.0）

- 使う場面: 方向が決まった画面を実装する。既存の画面を講評する、仕上げる、動きを付ける
- 役割: 了承された絵からの実装、講評、点検、仕上げ、動き

### make-interfaces-feel-better

分類: `design/build/polish`（作り込みと仕上げ）。大元は [jakubkrehel/make-interfaces-feel-better](https://github.com/jakubkrehel/make-interfaces-feel-better)（MIT）

- 使う場面: 既存の部品の違和感（余白、影、アイコン、動き、反応）を細かく直す
- 役割: 角丸、影、アイコン、動きの細部

### web-design-guidelines

分類: `design/review/guidelines`（UIの一般的な指針）。大元は [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills)（MIT）

- 使う場面: UIのコードが一般的な指針に沿うかを点検する。コードは直さない
- 役割: UI実装を一般的な指針と照合する

### accessibility-engineering

分類: `design/review/accessibility`（アクセシビリティ）。大元は [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills)（MIT）

- 使う場面: アクセシビリティを監査する、違反を直す
- 役割: WCAG 2.2 AAの監査と修正

## writing（文章）

### article-writing

分類: `writing/composition`（構成と声（記事と本））。本文は自作

- 使う場面: 記事、本、エッセイ、note、技術ブログを書く、構成から直す
- 役割: 記事と本の構成、声、校正の回し方（日英）

### cognitive-rhythm-writing

分類: `writing/composition`（構成と声（記事と本））。大元は [k16shikano/eb2929f13ed19c97188393d297be8432](https://gist.github.com/k16shikano/eb2929f13ed19c97188393d297be8432)（Unlicense）

- 使う場面: 正しいのに平坦な解説文や記事に、緩急を付ける
- 役割: 説明文の緩急

### academic-writing

分類: `writing/academic`（論文と技術書）。本文は自作

- 使う場面: 修論、卒論、論文、学会原稿、研究レポートを書く、推敲する。最初に読む
- 役割: 論文の節の役割、考察の組み立て、主張の強さ、引用

### japanese-tech-writing

分類: `writing/academic`（論文と技術書）。大元は [k16shikano/fd287c3133457c4fd8f5601d34aa817d](https://gist.github.com/k16shikano/fd287c3133457c4fd8f5601d34aa817d)（Unlicense）

- 使う場面: 日本語の技術書、技術解説、論文で、段落と論証を組み立てる
- 役割: 論文、技術書の段落と論証

### japanese-writing

分類: `writing/japanese`（日本語の語句と表記）。本文は自作

- 使う場面: 日本語の文章全般（報告、README、記事、論文）の語句と記号を整える。短い文章ならこれだけでよい
- 役割: 日本語の語句、記号、表記

### english-writing

分類: `writing/english`（英語の語句と表記）。本文は自作。束ねた外部資料は [blader/humanizer](https://github.com/blader/humanizer)（MIT）

- 使う場面: 英語の文章を書く、推敲する。AIらしい英文を直す
- 役割: 英語の語句、記号、AIらしい型の除去

## security（セキュリティ（防御と点検））

### security-audit

分類: `security/audit`（脆弱性を探す）。大元は [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill)（MIT）

- 使う場面: 自分が権限を持つコードやAPIの脆弱性を点検する、差分をセキュリティの観点でレビューする
- 役割: コードベースと差分の脆弱性点検、報告書

### security-best-practices

分類: `security/coding`（安全な書き方）。大元は [openai/skills](https://github.com/openai/skills)（Apache-2.0）

- 使う場面: Python、JavaScript/TypeScript、Goで、安全な書き方を確かめながら実装する
- 役割: Python、JavaScript/TypeScript、Goの枠組みごとの安全な書き方

### supply-chain-risk-auditor

分類: `security/supply-chain`（依存と外部の部品）。大元は [trailofbits/skills](https://github.com/trailofbits/skills)（CC-BY-SA-4.0）

- 使う場面: プロジェクトの依存パッケージの危険を調べる
- 役割: 依存パッケージの既知の脆弱性、放棄、導入時スクリプトの点検

### skill-scanner

分類: `security/supply-chain`（依存と外部の部品）。大元は [getsentry/skills](https://github.com/getsentry/skills)（Apache-2.0）

- 使う場面: 外部のskillを入れる前に、中身が安全かを調べる
- 役割: skillの中の不審な指示、スクリプト、権限の点検

## research（調査）

### web-research

分類: `research/web`（Web全般）。本文は自作。束ねた外部資料は [firecrawl/cli](https://github.com/firecrawl/cli)（ISC）

- 使う場面: Webで調べる、URLを読む、サイトのページをまとめて集める、項目を抜き出す
- 役割: 検索、取得、収集の道具選びと、出典の確かめ方

### literature-review

分類: `research/academic`（学術文献）。大元は [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills)（MIT）

- 使う場面: 先行研究を探す、文献レビューを作る、引用が実在するかを確かめる
- 役割: 文献の検索式、選別、記録、引用の確認

### last30days

分類: `research/trends`（直近の評判）。大元は [mvanhorn/last30days-skill](https://github.com/mvanhorn/last30days-skill)（MIT）

- 使う場面: 製品や話題について、最近の評判や反応を調べる
- 役割: 直近30日のSNS、掲示板、動画、GitHubの反応を集める

## dev（開発）

### systematic-debugging

分類: `dev/debugging`（不具合の原因を突き止める）。大元は [obra/superpowers](https://github.com/obra/superpowers)（MIT）

- 使う場面: バグ、テストの失敗、予想と違う動きを直す。直し方を考える前に読む
- 役割: 原因を確かめてから直す手順

### verification-before-completion

分類: `dev/verification`（終わったと言う前の確認）。大元は [obra/superpowers](https://github.com/obra/superpowers)（MIT）

- 使う場面: 実装や修正を「できた」「直った」と報告する前、コミットの前
- 役割: 完了と言う前に、確認コマンドの結果を見る

### playwright-cli

分類: `dev/browser`（ブラウザの操作とテスト）。大元は [microsoft/playwright-cli](https://github.com/microsoft/playwright-cli)（Apache-2.0）

- 使う場面: ブラウザを操作して画面を確かめる、フォームを試す、Playwrightのテストを書く
- 役割: 実際のブラウザの操作、画面の確認、E2Eテスト

## 組み合わせ方

### 重ねる順番

| 作業 | 読む順 |
|---|---|
| サイト、LP、アプリの新規制作 | `site-app-design-workflow` → `frontend-design` → `impeccable` → `accessibility-engineering`。`frontend-design` は手順4で案を出す前に読む。一枚絵が了承されるまで実装しない。`impeccable` は了承のあと、`accessibility-engineering` は実装のあとに読む |
| 参考サイトに寄せた制作 | `site-app-design-workflow` → `reference-site-analysis` → `frontend-design` → `impeccable` → `accessibility-engineering`。`reference-site-analysis` は、手順2で参照を選ぶときに読む。ほかは新規制作と同じ |
| 既存画面の手直し | `impeccable` → `make-interfaces-feel-better`。一部品の違和感だけなら後者だけでよい。ダッシュボードや管理画面が「AIで作ったように見える」ときは、先に `site-app-design-workflow` の `references/dashboard-polish.md` だけを読む |
| 記事、本、note（日本語） | `article-writing` → `japanese-writing`。平坦なら `cognitive-rhythm-writing` を間に挟む |
| 記事（英語） | `article-writing` → `english-writing` |
| 修論、論文（日本語） | `academic-writing` → `japanese-tech-writing` → `japanese-writing` |
| 論文（英語） | `academic-writing` → `english-writing` |
| 先行研究の調査から執筆まで | `literature-review` → `academic-writing` |
| 技術書、技術解説（日本語） | `article-writing` → `japanese-tech-writing` → `japanese-writing` |
| 脆弱性の点検 | `security-audit` → `supply-chain-risk-auditor`。依存が無ければ後者は省く |
| 外部のskillの導入 | `skill-scanner` |
| 製品や技術の比較調査 | `web-research` → `last30days`。最近の評判が要らなければ後者は省く |
| 不具合の修正 | `systematic-debugging` → `verification-before-completion` |
| Web画面の動作確認 | `playwright-cli` → `verification-before-completion` |

### 食い違ったとき

ユーザーの指示、プロジェクトの規則、下の決まり、各skillの本文の順に従う。

- 画面作りの主導権は、了承まで `site-app-design-workflow`、美術の方向は `frontend-design`、了承後の実装と仕上げは `impeccable` が持つ。同じことを2つのskillに決めさせない。
- `design-taste-frontend` は、ユーザーが名指ししたときだけ、`frontend-design` の代わりに使う。
- アクセシビリティの判定は `accessibility-engineering` に従う。`web-design-guidelines` と `impeccable` の指摘は参考にとどめる。
- 論文の構成と声は `academic-writing` が決める。`article-writing` の場面描写、親近感、弱さの告白、有料記事の構成は論文に使わない。両者に共通する原則は、同じ `composition-principles.md` にある。
- 全体の指示で `japanese-tech-writing` と `cognitive-rhythm-writing` を読むと決まっている環境では、両方を読む。そのうえで、記事と本の構成と声は `article-writing`、論文は `academic-writing` を優先する。論文では演出を足さない。
- ダッシュなどの記号と語句は、日本語なら `japanese-writing`、英語なら `english-writing` に従う。投稿先や発注者の書式があれば、それを優先する。
- 調査の入口は、学術文献なら `literature-review`、直近の評判なら `last30days`、それ以外は `web-research` とする。
- 脆弱性を探すのは `security-audit`、安全に書くための規則は `security-best-practices` に従う。点検は、ユーザーが権限を持つ対象に限り、直すかどうかはユーザーが決める。
- テストを先に書くかどうかは、プロジェクトの規則に従う。`systematic-debugging` の再現テストは、作れるときに作る。
- 公開ページの内容を集めるのは `web-research`、画面の操作とテストは `playwright-cli` を使う。

## 外した名前

| 名前 | 代わり | 理由と、引き継がない機能 |
|---|---|---|
| `design-taste-frontend-v1` | `frontend-design` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した |
| `gpt-taste` | `frontend-design` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した |
| `high-end-visual-design` | `frontend-design` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した |
| `minimalist-ui` | `frontend-design` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した |
| `industrial-brutalist-ui` | `frontend-design` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した |
| `redesign-existing-projects` | `impeccable` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した |
| `stitch-design-taste` | `site-app-design-workflow` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した。DESIGN.mdの作成は新しい制作手順に含む。Google Stitchの画面生成に渡すための書式と手順は引き継いでいない |
| `image-to-code` | `site-app-design-workflow` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した。絵を先に作る流れは新しい制作手順に含む |
| `imagegen-frontend-web` | `site-app-design-workflow` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した。区画ごとに1枚という決まりが、一枚絵で了承を取る手順と合わない |
| `imagegen-frontend-mobile` | `site-app-design-workflow` | tasteskillの旧版。サーバーのログで利用の記録0件。大元も2026-10-19に本体から外した。絵を先に作る流れは新しい制作手順に含む。端末の枠に入れたアプリ画面の画像だけを作る用途は引き継いでいない |
| `design-taste-frontend` | `frontend-design` | 新規制作の役割がfrontend-designと重なり、評価はfrontend-designが上。任意導入として残す |
| `stop-slop` | `english-writing` | 英文のAIらしい型の除去で役割が同じ。スター数と更新日は、english-writingに束ねたhumanizerのほうが上。5項目で採点し、35点未満なら書き直させる手順は引き継いでいない。ダッシュの扱いも違う |
| `writing-guidelines` | `english-writing` | 使うたびに、版を固定していないURLから指示文を取るため外す。文書をVercelの文章規則に照らし、違反をファイル名と行番号で返す機能は、english-writingでは代わりにならない |
| `japanese-natural-writing` | `article-writing` | 文体の原則と例をarticle-writingのreferencesへ移した。見出しと導入文は書き換え、校正に使うモデルの指定は親のarticle-writingに移した。独立した名前では呼べなくなる |
| `humanizer` | `english-writing` | 本文を丸ごとenglish-writingのreferences/humanizer.mdに束ねた。独立した名前では呼べなくなる。ダッシュの扱いはenglish-writingの規則を優先する |
| `firecrawl` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。 |
| `firecrawl-agent` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。 |
| `firecrawl-crawl` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。 |
| `firecrawl-download` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。 |
| `firecrawl-map` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。 |
| `firecrawl-scrape` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。 |
| `firecrawl-search` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。 |
| `firecrawl-browser` | `web-research` | firecrawlの各skillを1件にまとめた。大元の最新版（v1.32.0）の本文をreferences/firecrawl/に束ねる。独立した名前では呼べなくなる。大元がこのコマンドをinteractに置き換えたので、firecrawl-interactを使う。保存した接続先を使い回す手順は、大元の新しい書き方に従う |
| `find-skills` | `skill-router` | 探し方と、入れる前の確認を「合うskillが無く、探したいとき」に移した。見つけたskillを `npx skills add -g -y` でその場で入れる手順は、端末ごとに中身がずれるので引き継がない |
| `full-output-enforcement` | `skill-router` | 省略と仮置きを禁じる規則を「どの作業にも当てはまること」に移した。禁止する言い回しの一覧と、途中で切れたときの決まった文面は引き継がない |
| `playwright` | `playwright-cli` | OpenAI版の導入手順から、大元のMicrosoft版に替えた。npxで包む専用スクリプトは無くなる。`playwright-cli` が無くても、`npx --no-install playwright --version` でPlaywright 1.59以降を確かめられれば `npx playwright cli` で動く |
| `playwright-interactive` | `playwright-cli` | 前提の `js_repl` がCodexから無くなり、動かない。ブラウザの操作は `playwright-cli` を使う。Electronのアプリを開いたまま操作する手順は引き継がない |
