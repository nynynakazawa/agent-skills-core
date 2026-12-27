# VMへ入れる手順

配布物は次の4つである。

| ファイル | 中身 |
|---|---|
| `writing-design-skills-dist.tar.gz` | 導入用。展開すればネットワークなしで適用できる。通常は、これと `SHA256SUMS` だけを使う |
| `design-taste-frontend-dist.tar.gz` | 今回は使わない。あとで `design-taste-frontend` を足したくなったときの物（末尾の「あとで足す、外す」） |
| `writing-design-skills.bundle` | リポジトリ本体（履歴つき）。VMでも編集や版上げをするときに使う |
| `SHA256SUMS` | 照合用 |

要る物は、Python 3.8以上、`tar`、`sha256sum`。手順5では、入っている `claude` と `codex` も動かす。Gitが要るのは、手順2の保存をGitにも残す場合と、リポジトリとして使う場合だけである。

設定ファイルと、`manifest.json` に名前が無いskillには触らない。`~/.agents/skills` が無ければ作る。

どの手順も、書いてあるとおりの結果が出なければ、そこで止めて報告する。

## 0. 決まっていること

次の2つは決定済みなので、適用のときに改めて尋ねない。

- 下の「外すもの」の4つを外す。`design-taste-frontend` は任意導入に変えたので、今回は入れない。
- `impeccable` が最初に使われたとき、本体のプログラム（約25〜31MB）をGitHubから取るのを許す。照合値の確認が付いている。先に置く作業は要らない。通信の中身は [impeccable-network.md](impeccable-network.md) にある。

入るのは12件になる。

## 1. 照合して展開する

配布物を置いたフォルダで動かす。

```bash
sha256sum -c --ignore-missing SHA256SUMS   # 転送した分がすべてOKになる
mkdir -p ~/workspace/writing-design-skills-dist
tar -xzf writing-design-skills-dist.tar.gz -C ~/workspace/writing-design-skills-dist
cd ~/workspace/writing-design-skills-dist
```

続けて、保存先を決め、配布物を検査する。

```bash
BACKUP=~/workspace/skills-backup
python3 install.py verify
```

`verify` は「12件に問題なし」と出る。以下の手順は、すべてこのフォルダで動かす。シェルを開き直したら、`cd` と `BACKUP` の定義をやり直す。

## 2. 今の状態を保存する

```bash
python3 install.py backup "$BACKUP"; echo "exit $?"
```

`exit 0` と「元と一致することを確かめた」が出たときだけ、次へ進む。読めないファイルがある、保存した中身が元と違う、保存中に導入先が変わった、のどれかが起きると、保存先を作らずに `exit 2` で止まる。`$BACKUP` のフォルダがあれば、保存は最後まで終わっている。

どの導入先を保存するかは、`apply` が見る導入先と同じ一覧から決まる。保存した導入先は画面に出る。`~/.claude-homes/` と `~/.codex-homes/` の下は、b、c以外の構成があればそれも入る。

リンクは、リンクのまま保存する。リンク切れがあっても止まらない。リンク先が導入先の外にあるskillは、リンクだけを保存する。`apply` は、そのリンク先の中身を変えない。

保存先には対象外のskillも入るので、外へ送らない。Gitにも残すなら、続けて動かす。

```bash
cd "$BACKUP" && git init -q && git add -A &&
  git -c user.name=backup -c user.email=backup@localhost commit -qm "整理前のskill" &&
  git show HEAD:skills.tar.gz | cmp - skills.tar.gz && echo "gitにも残した"
cd ~/workspace/writing-design-skills-dist
```

## 3. 予定を見る

```bash
python3 install.py diff --stat
python3 install.py apply --dry-run --backup "$BACKUP"; echo "exit $?"
```

`exit 0` になり、「要確認」と「保留」が出ないことを確かめる。撤去の行に出る名前は、下の「外すもの」の4つだけになるはずである（導入先ごとに出るので、行の数はもっと多い）。`apply` は、`manifest.json` の撤去一覧にある14件の名前を全部の導入先で探すので、VMにほかの名前が残っていれば、それも出る。これ以外の名前が出たら、適用せずに報告する。

`exit 3` は、触らない物が残るという意味である。

- **要確認**：中身が、棚卸しのときの記録と違う。誰かが手直しした物かもしれないので触らない。
- **保留**：リンク先の実体が「要確認」なので、リンクも張らない。

次のコマンドで、編集された箇所が原本との差分で出る。

```bash
python3 install.py diff --skill <名前>
```

残したい内容なら、適用せずに報告する。残す必要が無いとわかった場合だけ、名前を指定して置き換える。先に予定を見て、「強制」と付いた行がその名前だけであることと、「強制更新」（新しい版に置き換える）か「強制撤去」（外す）かが、決めたとおりであることを確かめる。

```bash
python3 install.py apply --skill <名前> --force-known-name --dry-run
python3 install.py apply --skill <名前> --force-known-name
```

終わりに出る退避IDを控える。強制で置き換えると、導入先が手順2の保存と変わるので、保存先を変えて手順2をやり直し、手順3の最初から進める。最初の保存は消さない。

```bash
BACKUP=~/workspace/skills-backup-2
```

## 4. 適用する

```bash
python3 install.py apply --backup "$BACKUP"; echo "exit $?"   # 0になる
python3 install.py apply      # 2回目は「変更なし」になる
python3 install.py status; echo "exit $?"   # 0になる
```

`--backup` を付けると、手順2の保存が壊れていないことと、保存してから導入先が変わっていないことを確かめ、違えば何もせずに止まる。

1回目の最後に出る退避IDを控える。「途中で止まった」と出たら、一緒に出る `restore` のコマンドで戻す。

## 5. 一覧に出るか確かめる

```bash
python3 -I tools/list_skills.py; echo "exit $?"
```

全部の構成が「合格」になり、`exit 0` で終わる。Claudeの構成ごとに短い依頼を1回送る。Codexはモデルを呼ばない。「確認できず」と出た構成は、いつもの起動方法（`claudeb` や `codexb`）で、使えるskill名を挙げさせて確かめる。

Museの `~/workspace/custom-skills` は、この道具では確かめられない。Museの一覧に12件が出ることと、`article-writing` を開けることを、Museの画面で確かめる。どちらかでもできなければ「入れた」と報告せず、手順7で戻す。

## 6. 使われ方を測る（任意）

```bash
python3 -I tools/usage_report.py
```

一覧に載っただけのログと、使った記録があるログを分けて数える。結果は件数だけで、会話の中身は出さない。

## 7. 戻す

```bash
python3 install.py restore <退避ID>; echo "exit $?"
python3 install.py compare "$BACKUP"; echo "exit $?"
```

どちらも `exit 0` なら、手順4の前と同じ状態に戻っている。

手順3で強制の置き換えもしていて、それより前まで戻すなら、手順4の退避ID、強制のときの退避IDの順に `restore` し、最初の保存（`~/workspace/skills-backup`）と `compare` する。

`restore` が `exit 3` で終わったら、「未復元」と出た場所はまだ戻っていない。原因は1件ずつ表示される。たとえば「退避した物が無い」なら、表示された `items/` の下の場所にその物を置き直す。そのあと同じ `restore` をもう一度動かすと、残りだけをやり直す。

`compare` は、適用のあとにエージェントやほかの作業が変えた物も、違いとして出す。

退避IDを控え忘れたときは `ls ~/.local/state/writing-design-skills/backups/` で見る。

退避した物そのものを失った場合は、手順2の保存から取り出す。導入先へ直接展開せず、別のフォルダに出して、要る物だけを戻す。

```bash
mkdir ~/workspace/skills-extracted
tar -xzf "$BACKUP/skills.tar.gz" -C ~/workspace/skills-extracted
```

## 外すもの

どれも削除はせず、`~/.local/state/writing-design-skills/backups/<退避ID>/` に移す。

| 名前 | あった場所 | 代わり | 引き継がない機能 |
|---|---|---|---|
| `stop-slop` | Claude、Codexの全構成 | `humanizer` | 5項目で採点し、35点未満なら書き直させる手順。ダッシュの扱いも違う |
| `writing-guidelines` | Claude、Codexの全構成 | なし（英文の推敲だけなら `humanizer`） | 文書をVercelの文章規則に照らし、違反をファイル名と行番号で返すこと |
| `design-taste-frontend` | Claude、Codexの全構成 | `frontend-design` | LPの制作キットと、付属の画像や検査スクリプト。要るときは末尾の「あとで足す、外す」で入れる |
| `japanese-natural-writing` | Museの `custom-skills` | `article-writing` | 独立した名前での呼び出し。文体の原則と例は `references/japanese-natural-style.md` に移した |

この表は、前回VMへ入れた内容の記録から作った。

`~/workspace/skill-sources/` の8つのcloneは、導入先ではないので触らない。要らなくなったら、中を見てから消す。

## あとで足す、外す

`design-taste-frontend` を足すときは、`design-taste-frontend-dist.tar.gz` を別のフォルダに展開し、手順1の `verify` から手順5までのコマンドのうち、`verify`、`diff`、`apply`、`status`、`tools/list_skills.py` のすべてに `--with design-taste-frontend` を付ける。件数は13になる。手順2の保存先は新しい名前にする。

`impeccable` を使わないことにしたときは、同じコマンドに `--without impeccable` を付ける。件数は11になる。

どちらも、次に `apply` するときに付け忘れると、元の12件に戻る。

## リポジトリとして使う場合

```bash
git clone https://github.com/nynynakazawa/writing-design-skills.git ~/workspace/writing-design-skills
cd ~/workspace/writing-design-skills
python3 install.py fetch      # 大元からsubmoduleを取る。ネットワークが要る
```

GitHubに届かないときは、URLの代わりに `writing-design-skills.bundle` からcloneし、あとで `git remote set-url origin <URL>` で直す。以後の使い方はREADMEにある。
