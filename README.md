# writing-design-skills

文章系とデザイン系のskillを1か所で管理し、Claude Code、Codex、Museの全導入先へ同じ内容で入れるリポジトリ。

自作のskillと `japanese-writing` は、このリポジトリに直接置く。`japanese-writing` は公開リポジトリ [nynynakazawa/anti-slop-writing](https://github.com/nynynakazawa/anti-slop-writing)（MIT）の版に、ほかのskillとの分担を書き足したものである。他者のskillはGitのsubmoduleで大元を参照し、コミットを固定する。由来、ライセンス、評価、導入先は [manifest.json](manifest.json) にまとめてある。

## 枝分かれ

```text
design/                      デザイン系
├─ workflow/                 制作の進め方
│  ├─ site-app-design-workflow      自作  新規制作の入口。ヒアリング→一枚絵→了承→実装
│  └─ reference-site-analysis       自作  特定の参考サイトを詳しく調べる
├─ build/                    画面を作る
│  ├─ frontend-design               大元  anthropics/skills
│  ├─ impeccable                    大元  pbakaus/impeccable
│  └─ design-taste-frontend         大元  Leonxlnx/taste-skill（任意導入）
└─ review/                   点検する
   ├─ web-design-guidelines         大元  vercel-labs/agent-skills
   ├─ accessibility-engineering     大元  addyosmani/agent-skills
   └─ make-interfaces-feel-better   大元  jakubkrehel/make-interfaces-feel-better
writing/                     文章系
├─ japanese/                 日本語系
│  └─ japanese-writing              公開版あり  nynynakazawa/anti-slop-writing を手直し
├─ english/                  英語系
│  └─ humanizer                     大元  blader/humanizer
└─ rules/                    文章生成ルール系
   ├─ academic/              論文系
   │  └─ japanese-tech-writing      大元  k16shikano氏のGist
   └─ general/               汎用系
      ├─ article-writing            自作  記事と本の構成、声、校正
      └─ cognitive-rhythm-writing   大元  k16shikano氏のGist
```

## 使い方

```bash
git clone https://github.com/nynynakazawa/writing-design-skills.git
cd writing-design-skills
```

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
```

同じ内容で何度 `apply` しても、2回目からは何も変わらない。終了コードは、0が完了、1が差分や問題あり、2がエラーで停止、3が「一部だけ済み、触っていない物が残っている」を表す。

一部だけを入れるときは `--category writing/japanese`、`--skill humanizer`、`--target codex` で絞る。`--category` を付けたときは、撤去を行わない。

任意導入の `design-taste-frontend` は、次のように全コマンドへ `--with` を付ける。付けずに `apply` すると外れる。

```bash
python3 install.py fetch --with design-taste-frontend
python3 install.py apply --with design-taste-frontend
```

入れたくない物は `--without impeccable` のように書く。入っていれば退避して外す。これも全コマンドに付ける。

## 入れ方

実体は `~/.agents/skills` に1つだけコピーし、Claude CodeとCodexの置き場にはそこへのシンボリックリンクを置く。

Codexは `~/.agents/skills` と `~/.codex/skills` の両方を読む。両方にコピーを置くと同じ名前が一覧に2回出るが、片方がリンクなら1回になる（codex-cli 0.180.0-alpha.5.1で確認）。リポジトリへ直接リンクしないのは、ブランチの切り替えや未取得のsubmoduleで、使用中のskillが消えるのを避けるためである。

例外は2つある。`impeccable` は大元がClaude用とCodex用を分けて配っているので、Claude側にはClaude用のコピーを置く。Museの `~/workspace/custom-skills` は、リンクを読めるか未確認なのでコピーにする。

## 消えないようにしていること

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

ClaudeとCodexの構成ごとに、起動時の一覧に各skillが1回ずつ出るかを調べる。Gitを使わず、配布物で別のマシンへ入れる手順は [docs/vm-install.md](docs/vm-install.md) にある。

## impeccableの通信

`impeccable` は、最初に使ったときに本体のプログラムをGitHubから取る。環境変数では止まらない。先に置いて避ける方法と、使わない場合の指定は [docs/impeccable-network.md](docs/impeccable-network.md) にある。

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

`--originals` は省ける。付けると、配布物の `diff` が、手直しされた箇所を原本との差分で出せる。

## ライセンス

自作の物（`install.py`、`tools/`、`tests/`、`docs/`、`site-app-design-workflow`、`reference-site-analysis`、`article-writing`、`japanese-writing`）は [MIT](LICENSE) とする。`japanese-writing` の本文の一部は、k16shikano氏のGist（[Unlicense](licenses/k16shikano-gist-Unlicense.txt)）と一致する。`licenses/` には、大元から写したライセンス文を置く。submoduleで参照する物に、このリポジトリのMITは及ばない。

他者のskillは、それぞれのライセンスに従う。導入時に、各skillのフォルダへライセンス文と `.skill-source.json`（大元、コミット、変更の有無）を入れる。`web-design-guidelines` の大元にはLICENSEファイルが無く、READMEに「MIT」とだけ書かれている。
