#!/usr/bin/env bash
# 1つのURLを取り、HTTPステータスを確かめてから保存する。
# 使い方: bash fetch_one.sh <URL> <保存先>
# 終了コード: 0=保存した、1=取れなかった（404、通信の失敗など）、3=相手に断られた、130=中断した
# 断られたら reference/.refused に記録する。それがある間は、どのURLにも送らない。
set -u
url="${1:?URLを指定する}"; dest="${2:?保存先を指定する}"
refused="reference/.refused"
if [ -e "$refused" ]; then
  echo "中止: 前に取得を断られている（$(head -1 "$refused")）。ユーザーに相談する" >&2; exit 3
fi
case "$url" in http://*|https://*) ;; *) echo "NG httpかhttpsのURLではない: $url"; exit 1;; esac
mkdir -p reference "$(dirname "$dest")" || exit 1
part=$(mktemp "$(dirname "$dest")/.fetch.XXXXXX") || exit 1
trap 'rm -f "$part"' EXIT
stopped=""
trap 'stopped=1' INT TERM HUP   # 断られたことを記録してから止まる
# -q: 利用者の.curlrcを読まない（再試行の設定などを避ける）。-g: URLの [1-3] や {a,b} を展開させず、1回だけ送る
status=$(curl -q -g -sL --compressed --max-time 30 -A "${UA:-Mozilla/5.0}" -w '%{http_code}' -o "$part" -- "$url"); result=$?
case "$status" in
  401|403|407|429|451|5??)
    echo "$status $url" > "$refused"
    echo "中止 $status $url  相手が断っているか、応答できない状態。残りは取らない" >&2; exit 3;;
esac
if [ -n "$stopped" ]; then echo "中断 $url" >&2; exit 130; fi
if [ "$result" -ne 0 ]; then echo "NG 通信の失敗（curl $result、$status） $url"; exit 1; fi
case "$status" in
  2[0-9][0-9]) chmod 644 "$part" && mv -f "$part" "$dest" && echo "ok $status $url";;
  *) echo "NG $status $url"; exit 1;;
esac
