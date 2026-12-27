"""install.pyの検査。一時的なHOMEだけを使い、本物の導入先には触れない。

  python3 -m unittest discover -s tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
DEFAULT = {s["name"] for s in MANIFEST["skills"] if s["status"] == "default"}


def snapshot(base):
    """導入先だけを写し取る。macOSのPythonがHOMEに作るLibrary/Cachesは対象外。"""
    out = {}
    for p in sorted(Path(base).rglob("*")):
        rel = p.relative_to(base).as_posix()
        if rel.split("/")[0] == "Library":
            continue
        out[rel] = os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
    return out


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        for d in (".claude/skills", ".codex/skills", ".agents/skills", ".claude-homes/b", ".codex-homes/b", ".codex-homes/c/skills"):
            (self.home / d).mkdir(parents=True)
        (self.home / ".claude-homes/b/skills").symlink_to(self.home / ".claude/skills")
        (self.home / ".codex-homes/b/skills").symlink_to(self.home / ".codex/skills")

    def run_cli(self, *args, code=0, root=ROOT):
        r = subprocess.run([sys.executable, str(root / "install.py"), *args], capture_output=True, text=True,
                           env={**os.environ, "HOME": str(self.home), "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(r.returncode, code, r.stdout[-3000:] + r.stderr)
        return r.stdout

    def put(self, rel, text="---\nname: x\ndescription: y\n---\n"):
        p = self.home / rel
        p.mkdir(parents=True)
        (p / "SKILL.md").write_text(text)
        return p

    def test_apply_everywhere_and_idempotent(self):
        other = self.put(".codex/skills/goal note")
        self.run_cli("apply")
        for d in (".agents", ".claude", ".codex", ".claude-homes/b", ".codex-homes/b", ".codex-homes/c"):
            names = {p.name for p in (self.home / d / "skills").iterdir()} - {"goal note"}
            self.assertEqual(names, DEFAULT, d)
            for n in names:
                self.assertTrue((self.home / d / "skills" / n / "SKILL.md").is_file(), f"{d}/{n}")
        self.assertTrue((self.home / ".codex/skills/humanizer").is_symlink())
        self.assertFalse((self.home / ".claude/skills/impeccable").is_symlink())
        self.assertIn(".claude/skills/impeccable", (self.home / ".claude/skills/impeccable/SKILL.md").read_text())
        self.assertTrue(os.access(self.home / ".agents/skills/impeccable/scripts/impeccable", os.X_OK))
        self.assertTrue(other.is_dir())
        before = snapshot(self.home)
        self.assertIn("変更なし", self.run_cli("apply"))
        self.assertEqual(before, snapshot(self.home))
        self.run_cli("status")

    def test_dry_run_and_diff_change_nothing(self):
        before = snapshot(self.home)
        self.assertIn("追加", self.run_cli("apply", "--dry-run"))
        self.run_cli("diff", "--stat")
        self.assertEqual(before, snapshot(self.home))

    def test_unknown_content_is_kept(self):
        mine = self.put(".agents/skills/gpt-taste", "自分で直した物\n")
        also = self.put(".codex/skills/humanizer", "別の物\n")
        self.assertIn("要確認", self.run_cli("apply", code=3))
        self.assertEqual((mine / "SKILL.md").read_text(), "自分で直した物\n")
        self.assertEqual((also / "SKILL.md").read_text(), "別の物\n")

    def test_local_edit_is_kept_then_forced_and_restored(self):
        self.run_cli("apply")
        f = self.home / ".agents/skills/article-writing/SKILL.md"
        f.write_text(f.read_text() + "\n手元の追記\n")
        before = snapshot(self.home / ".agents")
        self.assertIn("要確認", self.run_cli("apply", code=3))
        self.assertIn("手元の追記", f.read_text())
        out = self.run_cli("apply", "--force-known-name")
        self.assertNotIn("手元の追記", f.read_text())
        self.run_cli("restore", out.split("退避ID: ")[1].split()[0])
        self.assertEqual(before, snapshot(self.home / ".agents"))

    def test_retire_known_and_restore(self):
        backup = Path(os.environ.get("SKILLS_BACKUP", "/nonexistent")) / "server/agents-skills"
        if not backup.is_dir():
            self.skipTest("棚卸し時の保存が無い")
        for n in ("gpt-taste", "design-taste-frontend", "full-output-enforcement"):
            shutil.copytree(backup / n, self.home / ".agents/skills" / n)
        before = snapshot(self.home / ".agents")
        out = self.run_cli("apply")
        self.assertFalse((self.home / ".agents/skills/gpt-taste").exists())
        self.assertFalse((self.home / ".agents/skills/design-taste-frontend").exists())
        self.assertTrue((self.home / ".agents/skills/full-output-enforcement").exists())
        self.run_cli("restore", out.split("退避ID: ")[1].split()[0])
        self.assertEqual(before, snapshot(self.home / ".agents"))

    def test_category_limits_and_does_not_retire(self):
        self.run_cli("apply", "--category", "writing/rules")
        names = {p.name for p in (self.home / ".agents/skills").iterdir()}
        self.assertEqual(names, {"article-writing", "japanese-tech-writing", "cognitive-rhythm-writing"})

    def test_link_needs_hub(self):
        self.run_cli("apply", "--target", "codex", code=2)
        self.assertEqual(list((self.home / ".codex/skills").iterdir()), [])

    def test_muse_gets_copies(self):
        (self.home / "workspace/custom-skills").mkdir(parents=True)
        self.run_cli("apply")
        for p in (self.home / "workspace/custom-skills").iterdir():
            self.assertFalse(p.is_symlink())

    def test_dist_package_matches_and_detects_damage(self):
        out = self.home / "pkg"
        self.run_cli("build", str(out))
        self.run_cli("verify", root=out)
        self.run_cli("apply", root=out)
        self.run_cli("status")  # リポジトリから見ても一致する
        (out / "dist/humanizer/SKILL.md").write_text("壊れた")
        self.run_cli("verify", root=out, code=1)


if __name__ == "__main__":
    unittest.main()
