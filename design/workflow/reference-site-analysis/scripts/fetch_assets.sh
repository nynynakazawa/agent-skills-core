#!/usr/bin/env bash
# list_assets.py の一覧から、指定した種類のファイルだけを取る。
# 使い方: bash fetch_assets.sh <css|img|font|js> <一覧.tsv> [保存先(既定 reference/assets)]
# 保存先は host/path の形。クエリは落とす。アクセス解析の配信元は取らない。
set -u
kind="${1:?種類を指定する}"; list="${2:?一覧のファイルを指定する}"; out="${3:-reference/assets}"
ua="${UA:-Mozilla/5.0}"
awk -F'\t' -v t="$kind" '$1==t{print $2}' "$list" | sort -u | while IFS= read -r url; do
  case "$url" in
    *googletagmanager.com*|*google-analytics.com*|*clarity.ms*|*hotjar.com*|*connect.facebook.net*)
      echo "skip(計測) $url"; continue;;
  esac
  dest="${url#*://}"; dest="${dest%%\?*}"; dest="${dest%%#*}"
  case "/$dest" in */../*|*/..|*/) echo "skip(パス) $url"; continue;; esac
  mkdir -p "$out/$(dirname "$dest")"
  if curl -sfL --compressed --max-time 30 -A "$ua" -o "$out/$dest" -- "$url"; then echo "ok $url"; else echo "NG $url"; fi
  sleep 0.5
done
