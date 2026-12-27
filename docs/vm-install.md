# VMへ入れる手順

配布物は `skill-unification-20261227/vm-package/` にある。

| ファイル | 中身 |
|---|---|
| `writing-design-skills-dist.tar.gz` | 導入用。展開すればネットワークなしで適用できる。通常はこれだけを使う |
| `design-taste-frontend-dist.tar.gz` | 任意導入の `design-taste-frontend` も入れたいときに、上の代わりに使う |
| `writing-design-skills.bundle` | リポジトリ本体（履歴つき）。VMでも編集や版上げをするときに使う |
| `SHA256SUMS` | 照合用 |

要る物は、Python 3.8以上、`tar`、`sha256sum`。手順6では、入っている `claude` と `codex` も動かす。Gitが要るのは、リポジトリとして使う場合だけである。

設定ファイルと、一覧に無いskillには触らない。`~/.agents/skills` が無ければ作る。

どの手順も、書いてあるとおりの結果が出なければ、そこで止めて報告する。

## 1. 照合して展開する

配布物を置いたフォルダで動かす。

```bash
sha256sum -c --ignore-missing SHA256SUMS   # 転送した分がすべてOKになる
mkdir -p ~/workspace/writing-design-skills-dist
tar -xzf writing-design-skills-dist.tar.gz -C ~/workspace/writing-design-skills-dist
cd ~/workspace/writing-design-skills-dist
python3 install.py verify
```

`verify` は「12件に問題なし」と出る。以下の手順は、すべてこのフォルダで動かす。

## 2. 今の状態を保存する

```bash
python3 install.py backup ~/workspace/skills-backup; echo "exit $?"
```

`exit 0` と「元と一致することを確かめた」が出たときだけ、次へ進む。読めないファイルがある、保存した中身が元と違う、保存中に導入先が変わった、のどれかが起きると、保存先を作らずに `exit 2` で止まる。`~/workspace/skills-backup` があれば、保存は最後まで終わっている。

保存する場所は、`apply` が見る導入先と同じ一覧から決まる。一覧は画面に出る。`~/.claude-homes/` と `~/.codex-homes/` の下は、b、c以外の構成があればそれも入る。

リンクは、リンクのまま保存する。リンク切れがあっても止まらない。リンク先が導入先の外にあるskillは、リンクだけを保存する。`apply` は、そのリンク先の中身を変えない。

保存先には対象外のskillも入るので、外へ送らない。Gitにも残すなら、続けて動かす。

```bash
cd ~/workspace/skills-backup && git init -q && git add -A &&
  git -c user.name=backup -c user.email=backup@localhost commit -qm "整理前のskill" &&
  git show HEAD:skills.tar.gz | cmp - skills.tar.gz && echo "gitにも残した"
cd ~/workspace/writing-design-skills-dist
```

## 3. 予定を見る

```bash
python3 install.py diff --stat
python3 install.py apply --dry-run --backup ~/workspace/skills-backup; echo "exit $?"
```

`exit 0` になり、「要確認」と「保留」が出ないことを確かめる。撤去の行は、下の「外すもの」の4件だけになるはずである。`apply` は、`manifest.json` の撤去一覧にある14件の名前を全部の導入先で探すので、VMにほかの名前が残っていれば、それも出る。4件以外が出たら、適用せずに報告する。

`exit 3` は、触らない物が残るという意味である。

- **要確認**：中身が、棚卸しのときの記録と違う。誰かが手直しした物かもしれないので触らない。
- **保留**：リンク先の実体が「要確認」なので、リンクも張らない。

次のコマンドで、編集された箇所が原本との差分で出る。

```bash
python3 install.py diff --skill <名前>
```

残したい内容なら、適用せずに報告する。残す必要が無いとわかった場合だけ、名前を指定して置き換える。先に予定を見て、「強制」と付いた行がその名前だけであることを確かめる。

```bash
python3 install.py apply --skill <名前> --force-known-name --dry-run
python3 install.py apply --skill <名前> --force-known-name
```

強制で置き換えたあとは、導入先が手順2の保存と変わる。手順2を別の保存先でやり直してから、手順4へ進む。

## 4. 適用する

```bash
python3 install.py apply --backup ~/workspace/skills-backup; echo "exit $?"   # 0になる
python3 install.py apply      # 2回目は「変更なし」になる
python3 install.py status; echo "exit $?"   # 0になる
```

`--backup` を付けると、手順2の保存が壊れていないことと、保存してから導入先が変わっていないことを確かめ、違えば何もせずに止まる。

1回目の最後に出る退避IDを控える。「途中で止まった」と出たら、一緒に出る `restore` のコマンドで戻す。

## 5. impeccableの通信を決める

`impeccable` は、最初に使ったときに本体のプログラムをGitHubから取る。環境変数では止まらない。許すか、先に置くか、使わないかを、ユーザーに選んでもらう。それぞれのやり方は [impeccable-network.md](impeccable-network.md) にある。

## 6. 一覧に出るか確かめる

```bash
python3 -I tools/list_skills.py
```

Claudeの構成ごとに短い依頼を1回送る。Codexはモデルを呼ばない。「確認できず」と出た構成は、いつもの起動方法（`claudeb` や `codexb`）で、使えるskill名を挙げさせて確かめる。

Museの `~/workspace/custom-skills` は、この道具では確かめられない。Museの一覧に12件（`design-taste-frontend` も入れた場合は13件）が出ることと、`article-writing` を開けることを、Museの画面で確かめる。出なければ「入れた」と報告せず、手順8で戻す。

## 7. 使われ方を測る（任意）

```bash
python3 -I tools/usage_report.py
```

一覧に載っただけのログと、使った記録があるログを分けて数える。結果は件数だけで、会話の中身は出さない。

## 8. 戻す

```bash
python3 install.py restore <退避ID>; echo "exit $?"
python3 install.py compare ~/workspace/skills-backup; echo "exit $?"
```

どちらも `exit 0` なら、適用前と同じ状態に戻っている。`restore` が `exit 3` で終わったら、「未復元」と出た場所はまだ戻っていない。出た説明のとおりに退避した物を戻し、同じコマンドをもう一度動かす。戻った分はそのままで、残りだけをやり直す。

`compare` の違いには、適用のあとにエージェントやほかの作業が変えた物も出る。

退避IDを控え忘れたときは `ls ~/.local/state/writing-design-skills/backups/` で見る。

退避した物そのものを失った場合は、手順2の保存から取り出す。導入先へ直接展開せず、別のフォルダに出して、要る物だけを戻す。

```bash
mkdir ~/workspace/skills-extracted
tar -xzf ~/workspace/skills-backup/skills.tar.gz -C ~/workspace/skills-extracted
```

## 外すもの

どれも削除はせず、`~/.local/state/writing-design-skills/backups/<退避ID>/` に移す。

| 名前 | あった場所 | 代わり | 引き継がない機能 |
|---|---|---|---|
| `stop-slop` | Claude、Codexの全構成 | `humanizer` | 5項目で採点し、35点未満なら書き直させる手順。ダッシュの扱いも違う |
| `writing-guidelines` | Claude、Codexの全構成 | なし（英文の推敲だけなら `humanizer`） | 文書をVercelの文章規則に照らし、違反をファイル名と行番号で返すこと |
| `design-taste-frontend` | Claude、Codexの全構成 | `frontend-design` | LPの制作キットと、付属の画像や検査スクリプト。残すなら任意導入の配布物を使う |
| `japanese-natural-writing` | Museの `custom-skills` | `article-writing` | 独立した名前での呼び出し。文体の原則と例は `references/japanese-natural-style.md` に移した |

この表は、2026-12-02にVMへ入れた内容の記録から作った。

`~/workspace/skill-sources/` の8つのcloneは、導入先ではないので触らない。要らなくなったら、中を見てから消す。

## 任意導入の design-taste-frontend も入れる場合

`design-taste-frontend-dist.tar.gz` を同じように展開し、`verify`、`diff`、`apply`、`status`、`tools/list_skills.py` のすべてに `--with design-taste-frontend` を付ける。`verify` は「13件に問題なし」と出て、撤去は3件になる。付けずに `apply` すると外れる。

## リポジトリとして使う場合

```bash
git clone writing-design-skills.bundle ~/workspace/writing-design-skills
cd ~/workspace/writing-design-skills
git remote remove origin
python3 install.py fetch      # 大元からsubmoduleを取る。ネットワークが要る
```

以後の使い方はREADMEにある。
