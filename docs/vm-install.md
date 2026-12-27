# VMへ入れる手順

配布物は `skill-unification-20261227/vm-package/` にある。

| ファイル | 中身 |
|---|---|
| `writing-design-skills-dist.tar.gz` | 導入用。展開すればネットワークなしで適用できる。通常はこれだけを使う |
| `design-taste-frontend-dist.tar.gz` | 任意導入の `design-taste-frontend` も入れたいときに、上の代わりに使う |
| `writing-design-skills.bundle` | リポジトリ本体（履歴つき）。VMでも編集や版上げをするときに使う |
| `SHA256SUMS` | 照合用 |

必要なのはPython 3.8以上だけで、`~/.agents/skills` を新しく作る。設定ファイルと、一覧に無いskillには触らない。

## 1. 照合して展開する

配布物を置いたフォルダで動かす。

```bash
sha256sum -c --ignore-missing SHA256SUMS   # 転送した分がすべてOKになる
mkdir -p ~/workspace/writing-design-skills-dist
tar -xzf writing-design-skills-dist.tar.gz -C ~/workspace/writing-design-skills-dist
```

## 2. 今の状態をgitに残す

`cp -RL` は、リンクの先まで中身としてコピーする。同じフォルダへのリンクになっている導入先も、別々に残る。

```bash
B=~/workspace/skills-backup-$(date +%Y%m%d-%H%M)
mkdir -p "$B" && cd "$B" && git init -q
for d in .claude/skills .codex/skills .agents/skills \
         .claude-homes/claudeb/skills .claude-homes/claudec/skills \
         .codex-homes/codexb/skills .codex-homes/codexc/skills \
         workspace/custom-skills; do
  if [ -d "$HOME/$d" ]; then mkdir -p "$B/$(dirname "$d")"; cp -RL "$HOME/$d" "$B/$d"; fi
done
git add -A -f && git -c user.name=backup -c user.email=backup@localhost commit -qm "整理前のskill" && git status --short | wc -l
ls -la ~/.claude/skills ~/.codex/skills ~/.claude-homes/*/skills ~/.codex-homes/*/skills ~/workspace/custom-skills > "$B/../skills-listing-before.txt"
```

最後の行の前に `0` と出れば、保存できている。このフォルダには対象外のskillも入るので、外へpushしない。

## 3. 予定を見る

```bash
cd ~/workspace/writing-design-skills-dist
python3 install.py verify
python3 install.py diff --stat
python3 install.py apply --dry-run
```

`verify` は「12件に問題なし」（任意導入を含む配布物なら、`--with design-taste-frontend` を付けて13件）と出る。

`apply --dry-run` で確かめること：

- 撤去の行に、下の「外すもの」以外の名前が無い
- 「要確認」が0件である

「要確認」は、中身が棚卸しのときの記録と違うという意味で、そのままでも上書きはしない。`python3 install.py diff --skill <名前>` で違いを見て、VMで手直しした内容なら、適用せずに報告する。残す必要が無いとわかった場合だけ、`apply --force-known-name` で置き換える。

## 4. 適用する

```bash
python3 install.py apply
python3 install.py apply      # 2回目は「変更なし」になる
python3 install.py status; echo "exit $?"   # 0になる
```

1回目の最後に出る退避IDを控える。

## 5. 一覧に出るか確かめる

```bash
python3 -I tools/list_skills.py
```

Claudeの構成ごとに短い依頼を1回送る。Codexはモデルを呼ばない。「確認できず」と出た構成は、いつもの起動方法（`claudeb` や `codexb`）で、使えるskill名を挙げさせて確かめる。

Museの `~/workspace/custom-skills` は、この道具では確かめられない。Museの一覧に12件が出ることと、`article-writing` を開けることを、Museの画面で確かめる。出なければ「入れた」と報告せず、手順7で戻す。

## 6. 使われ方を測る（任意）

```bash
python3 -I tools/usage_report.py
```

一覧に載っただけの回数と、実際に使われた回数を分けて出す。結果は件数だけで、会話の中身は出さない。

## 7. 戻す

```bash
python3 install.py restore <退避ID>
```

退避IDを控え忘れたときは `ls ~/.local/state/writing-design-skills/backups/` で見る。手順2の保存先からも戻せる。

## 外すもの

どれも削除はせず、`~/.local/state/writing-design-skills/backups/<退避ID>/` に移す。

| 名前 | あった場所 | 代わり |
|---|---|---|
| `stop-slop` | Claude、Codexの全構成 | `humanizer` |
| `writing-guidelines` | Claude、Codexの全構成 | `humanizer` |
| `design-taste-frontend` | Claude、Codexの全構成 | `frontend-design`。残すなら任意導入の配布物を使う |
| `japanese-natural-writing` | Museの `custom-skills` | `article-writing`（全文を `references/japanese-natural-style.md` に収めた） |

`~/workspace/skill-sources/` の8つのcloneは、導入先ではないので触らない。要らなくなったら、中を見てから消す。

## 任意導入の design-taste-frontend も入れる場合

`design-taste-frontend-dist.tar.gz` を同じように展開し、`verify`、`diff`、`apply`、`status`、`tools/list_skills.py` のすべてに `--with design-taste-frontend` を付ける。付けずに `apply` すると外れる。

## リポジトリとして使う場合

```bash
git clone writing-design-skills.bundle ~/workspace/writing-design-skills
cd ~/workspace/writing-design-skills
git remote remove origin
python3 install.py fetch      # 大元からsubmoduleを取る。ネットワークが要る
```

以後の使い方はREADMEにある。
