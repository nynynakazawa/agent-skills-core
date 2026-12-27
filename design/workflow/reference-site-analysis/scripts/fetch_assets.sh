#!/usr/bin/env bash
# list_assets.py の一覧から、指定した種類のファイルだけを取る。
# 使い方: bash fetch_assets.sh <css|img|font|js。「css,img」のように並べてもよい> <一覧.tsv> [保存先(既定 reference/assets)]
# 終了コード: 0=すべて取れた、1=取れないファイルがあった、3=相手に断られたので残りを取らずに止めた、130など=中断した
# 保存先は host/path の形で、クエリは落とす。同じ名前になる別のURLには番号を足す。
# どのURLをどこに保存したかは、保存先の隣の saved.tsv に「種類<TAB>URL<TAB>ファイル」で残す。取得済みのURLは取り直さない。
# アクセス解析の配信元は取らない。
set -u
kinds="${1:?種類を指定する}"; list="${2:?一覧のファイルを指定する}"; out="${3:-reference/assets}"
here="$(cd "$(dirname "$0")" && pwd)"
[ -r "$list" ] || { echo "一覧を読めない: $list" >&2; exit 1; }
mkdir -p "$out" || exit 1
saved="$(dirname "$out")/saved.tsv"
touch "$saved" || exit 1
failed=0
while IFS=$'\t' read -r kind url; do
  case "$url" in
    *googletagmanager.com*|*google-analytics.com*|*clarity.ms*|*hotjar.com*|*connect.facebook.net*)
      echo "skip(計測) $url"; continue;;
  esac
  have=$(awk -F'\t' -v u="$url" '$2==u{print $3; exit}' "$saved")
  if [ -n "$have" ] && [ -f "$have" ]; then echo "skip(取得済み) $url"; continue; fi
  path="${url#*://}"; path="${path%%#*}"; path="${path%%\?*}"
  case "/$path" in */../*|*/..|*/) echo "skip(パス) $url"; continue;; esac
  dest="$out/$path"
  if [ -e "$dest" ] || ! mkdir -p "$(dirname "$dest")" 2>/dev/null; then
    id=$(printf '%s' "$url" | cksum | cut -d' ' -f1); name="${path##*/}"
    case "$name" in ?*.*) name="${name%.*}-$id.${name##*.}";; *) name="$name-$id";; esac
    dest="$out/_same-name/${path%%/*}/$name"
  fi
  bash "$here/fetch_one.sh" "$url" "$dest"; result=$?
  case "$result" in
    0) printf '%s\t%s\t%s\n' "$kind" "$url" "$dest" >> "$saved";;
    3) exit 3;;
    1) failed=1;;
    *) exit "$result";;
  esac
  sleep 0.5
done < <(awk -F'\t' -v t=",$kinds," 'index(t, ","$1",")' "$list" | sort -u)
exit "$failed"
