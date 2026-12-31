# 配布物で入れる手順

GitHubに届かないPCや、非公開分を一緒に入れたいPCで使う。リポジトリから入れるなら、READMEの「新しいPCに入れる」だけでよい。

配布物は `python3 install.py build <出力先>` で作る。**非公開分を含む配布物は、公開の場所に置かない。** 公開する物は `--overlay none` を付けて作る。

要る物は、Python 3.8以上と `tar`。どの手順も、書いてあるとおりの結果が出なければ、そこで止める。以下の `python3` のコマンドは、すべて展開したフォルダで動かす。

## 1. 照合して展開する

Linuxは `sha256sum -c SHA256SUMS`、macOSは `shasum -a 256 -c SHA256SUMS` で、全部がOKになることを確かめる。空のフォルダに展開し、検査する。

```bash
python3 install.py verify     # 「N件に問題なし」
```

## 2. 今の状態を保存する

```bash
BACKUP=~/skills-backup-$(date +%Y%m%d)
python3 install.py backup "$BACKUP"; echo "exit $?"     # 0
```

保存には、対象外のskillも入る。外へ送らない。

## 3. 予定を見る

```bash
python3 bootstrap.py --dry-run --backup "$BACKUP"; echo "exit $?"
```

「撤去」の行の名前が、[INDEX.md](../INDEX.md) の「外した名前」にある物だけであることを確かめる。`exit 3` は、触らない物が残るという意味である。

- **要確認**：中身が記録と違う。手直しした物かもしれないので触らない。`python3 install.py diff --skill <名前>` で中身を見る。
- **書き込めない場所**：所有者が違う。表示された `sudo chown` を動かしてから、手順3をやり直す。直すまで、適用は何も変えずに止まる。
- **保留**：リンク先の実体が「要確認」なので、リンクも張らない。

残したい内容なら、そのまま進めてよい。ほかの物は入る。要らないとわかった物だけ、名前を指定して置き換える。

```bash
python3 install.py apply --skill <名前> --force-known-name --dry-run
python3 install.py apply --skill <名前> --force-known-name
```

置き換えたら、別の名前で手順2をやり直す。最初の保存は消さない。

## 4. 入れる

```bash
python3 bootstrap.py --backup "$BACKUP"; echo "exit $?"
python3 install.py apply        # 2回目は「変更なし」
```

`ai-roles` があると、担当分けと権限設定も反映する。要らなければ `--no-roles`、`CLAUDE.md`、`AGENTS.md`、`GEMINI.md` に指示を足さないなら `--no-rules`、hookとMCPサーバーをつながないなら `--no-connect` を付ける。Codexのhookは `--trust-codex-hooks` を付けるか、Codexの `/hooks` で信頼するまで動かず、`exit 3` になる。表示される退避IDと、`ai-roles-sync` の退避の日時を控える。

## 5. 確かめる

```bash
python3 -I tools/list_skills.py; echo "exit $?"     # 全構成が「合格」で0
```

Claudeの構成ごとと、agyに、短い依頼を1回送る。続けて、skillの名前を言わずに「美容室のLPを作りたい」と頼み、`skill-router` と `site-app-design-workflow` が読まれることを確かめる。

Museの `~/workspace/custom-skills` は、この道具では確かめられない。Museの一覧に `skill-router` が出ることと、開けることを画面で確かめる。Museが作業の前に `skill-router` を読むよう、[router/global-rule.md](../router/global-rule.md) の文を、Museの常設の指示に足す。

## 6. 戻す

```bash
~/ai-roles/bin/ai-roles-sync --restore <日時>   # 担当分けと権限設定。入れた順の逆なので、最初に戻す
python3 install.py rules --remove
python3 install.py restore <退避ID>        # 複数回入れたなら、新しい順に
python3 install.py compare "$BACKUP"       # 「保存したときと同じ」
```

`restore` が `exit 3` で終わったら、「未復元」と出た場所に、表示された物を置き直して、同じコマンドをもう一度動かす。退避した物を失ったときは、手順2の `skills.tar.gz` を別のフォルダに展開し、要る物だけを戻す。
