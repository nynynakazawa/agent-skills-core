#!/usr/bin/env python3
"""impeccableの本体（エンジン）を、初回の通信なしで使えるように先に置く。

  python3 -I tools/place_impeccable_engine.py                 # この端末に要るファイルの名前とURLを出す
  python3 -I tools/place_impeccable_engine.py <取ったファイル>  # 照合して置く

このスクリプトは通信しない。エンジンも実行しない。
照合には、入れたskillに付いている engine-checksums.txt を使う。合わなければ置かない。
"""
import hashlib
import os
import platform
import shutil
import sys
from pathlib import Path

HOME = Path.home()


def main():
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    folders = [HOME / ".agents/skills/impeccable/scripts", HOME / ".claude/skills/impeccable/scripts"]
    scripts = next((p for p in folders if (p / "VERSION").is_file()), None)
    if scripts is None:
        sys.exit("impeccableが入っていない。先に install.py apply を行う")
    version = (scripts / "VERSION").read_text().split()[0]
    system = {"Darwin": "darwin", "Linux": "linux"}.get(platform.system())
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(platform.machine().lower())
    if not system or not machine:
        sys.exit(f"この端末は対象外: {platform.system()} {platform.machine()}")
    asset = f"impeccable-{system}-{machine}"
    rows = [line.split() for line in (scripts / "engine-checksums.txt").read_text().splitlines() if not line.startswith("#")]
    want = next((r[2] for r in rows if r[:2] == [version, asset]), None)
    if want is None:
        sys.exit(f"照合値が無い: {version} {asset}")
    dest = Path(os.environ.get("IMPECCABLE_HOME") or HOME / ".impeccable") / "bin" / version / "impeccable"
    if len(sys.argv) == 1:
        print(f"ファイル: {asset}\nURL:      https://github.com/pbakaus/impeccable/releases/download/engine-v{version}/{asset}\n"
              f"SHA-256:  {want}\n置く場所: {dest}{'（もうある）' if dest.exists() else ''}")
        return
    got = hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest()
    if got != want:
        sys.exit(f"SHA-256が合わないので置かない\n  期待: {want}\n  実際: {got}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name("impeccable.part")
    shutil.copyfile(sys.argv[1], part)
    part.chmod(0o755)
    os.replace(part, dest)
    print(f"照合して置いた: {dest}")


if __name__ == "__main__":
    main()
