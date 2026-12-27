# impeccableの通信

`impeccable` は、`scripts/impeccable` という起動用スクリプトから本体のプログラム（エンジン）を動かす。エンジンはskillに含まれていないので、最初に動かしたときに通信が起きる。`install.py apply` でskillを置いただけでは、通信しない。

## 起きる通信

| いつ | 何を | 止め方 |
|---|---|---|
| 最初に `scripts/impeccable` を動かしたとき | エンジン（約25〜31MB）をGitHub Releasesから取り、SHA-256を照合して `~/.impeccable/bin/<版>/` に置く | **環境変数では止まらない。** 下の「先に置く」で避ける |
| `context` を動かしたとき | 新しい版があるかを1日1回確かめる | `IMPECCABLE_NO_UPDATE_CHECK=1` か `IMPECCABLE_OFFLINE=1` |
| 新しい画面の方向を決めるとき | デザインの方向の一覧をimpeccable.styleから取る | `IMPECCABLE_OFFLINE=1` |
| 同上 | どの方向を選んだかを匿名で送る。最初に一度尋ねられ、承諾するまで送らない | `DO_NOT_TRACK=1` か `IMPECCABLE_NO_TELEMETRY=1` |

`IMPECCABLE_OFFLINE=1` と `DO_NOT_TRACK=1` を読むのはエンジンのほうで、起動用スクリプトは見ていない。両方を設定しても、エンジンの取得は行われる（skill-v4.13.21、エンジン0.1.56で確認）。

## 選び方

1. **初回の取得を許す。** 何もしなくてよい。取得先はGitHubで、照合値はskillに付いている。
2. **先に置く。** 取得の時期と経路を自分で決めたいとき、またはエージェントに通信させたくないときに選ぶ。手順は下にある。
3. **`impeccable` を使わない。** `install.py` の `verify`、`diff`、`apply`、`status` と、`tools/list_skills.py` のすべてに `--without impeccable` を付ける。入っていれば、旧版も含めて退避して外す。付けずに `apply` すると、また入る。講評と仕上げは `web-design-guidelines` と `make-interfaces-feel-better` で行う。

## 先に置く

`install.py apply` のあと、リポジトリか展開した配布物のフォルダで動かす。

```bash
python3 -I tools/place_impeccable_engine.py                # 要るファイルの名前、URL、SHA-256が出る
```

出たURLのファイルを、通信できる端末で取り、この端末に運ぶ。

```bash
python3 -I tools/place_impeccable_engine.py <取ったファイル> &&
  ~/.agents/skills/impeccable/scripts/impeccable engine-probe
```

SHA-256が一致したときだけ置き、続けて「impeccable-engine <版>」と出る。一致しなければ置かずに止まる。そのときは起動用スクリプトを動かさない。動かすと、GitHubへの取得が始まる。

更新の確認、方向の一覧の取得、匿名の送信も止めるなら、エージェントを起動する環境に `IMPECCABLE_OFFLINE=1` と `DO_NOT_TRACK=1` を設定する。

エンジンは版ごとに要る。`impeccable` の版を上げてエンジンの版が変わったら、同じ手順で置き直す。
