# writing-design-skills

文章系とデザイン系のskillを1か所で管理し、Claude Code、Codex、Museの全導入先へ同じ内容で入れるリポジトリ。

自作のskillはこのリポジトリに直接置く。他者のskillはGitのsubmoduleで大元を参照し、コミットを固定する。由来、ライセンス、評価、導入先は [manifest.json](manifest.json) にまとめてある。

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
│  └─ japanese-writing              自作  語句、記号、表記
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

Python 3.8以上とGitだけで動く。

```bash
python3 install.py fetch             # submoduleを固定した版で取る（最初と、版を変えたとき）
python3 install.py verify            # 版、ライセンス、SKILL.mdを検査する
python3 install.py status            # 導入先ごとの状態
python3 install.py diff --stat       # 変わるファイル。--statを外すと中身の差分
python3 install.py apply --dry-run   # 変更の予定だけ
python3 install.py apply             # 適用
python3 install.py restore <退避ID>  # 適用前に戻す
```

同じ内容で何度 `apply` しても、2回目からは何も変わらない。

一部だけを入れるときは `--category writing/japanese`、`--skill humanizer`、`--target codex` で絞る。`--category` を付けたときは、撤去を行わない。

任意導入の `design-taste-frontend` は、次のように全コマンドへ `--with` を付ける。付けずに `apply` すると外れる。

```bash
python3 install.py fetch --with design-taste-frontend
python3 install.py apply --with design-taste-frontend
```

## 入れ方

実体は `~/.agents/skills` に1つだけコピーし、Claude CodeとCodexの置き場にはそこへのシンボリックリンクを置く。

Codexは `~/.agents/skills` と `~/.codex/skills` の両方を読む。両方にコピーを置くと同じ名前が一覧に2回出るが、片方がリンクなら1回になる（codex-cli 0.180.0-alpha.5.1で確認）。リポジトリへ直接リンクしないのは、ブランチの切り替えや未取得のsubmoduleで、使用中のskillが消えるのを避けるためである。

例外は2つある。`impeccable` は大元がClaude用とCodex用を分けて配っているので、Claude側にはClaude用のコピーを置く。Museの `~/workspace/custom-skills` は、リンクを読めるか未確認なのでコピーにする。

## 消えないようにしていること

- 置き換える物と外す物は、`~/.local/state/writing-design-skills/backups/<退避ID>/` に移す。削除はしない。
- 中身が棚卸し時の記録（`known-digests.json`）にも、このリポジトリが入れた記録にも一致しない物は、「要確認」として触らない。手元で直したskillを上書きしないためである。中身を確かめたうえで置き換えるなら `--force-known-name` を付ける。
- manifestに名前が無いskillには触らない。

## 一覧に出るか確かめる

```bash
python3 -I tools/list_skills.py
```

ClaudeとCodexの構成ごとに、起動時の一覧に各skillが1回ずつ出るかを調べる。VMへ入れる手順は [docs/vm-install.md](docs/vm-install.md) にある。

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

skillの一覧に名前が載っただけの回数と、実際に使われた回数を分けて出す。

## ライセンス

他者のskillは、それぞれのライセンスに従う。導入時に、各skillのフォルダへライセンス文と `.skill-source.json`（大元、コミット、変更の有無）を入れる。`web-design-guidelines` の大元にはLICENSEファイルが無く、READMEに「MIT」とだけ書かれている。
