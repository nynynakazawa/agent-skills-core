"""install.pyの検査。一時的なHOMEだけを使い、本物の導入先には触れない。

  python3 -m unittest discover -s tests
"""
import contextlib
import errno
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
os.environ["SKILLS_OVERLAY"] = "none"  # 手元の非公開分に左右されないようにする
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
        self.assertTrue((self.home / ".codex/skills/frontend-design").is_symlink())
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
        also = self.put(".codex/skills/frontend-design", "別の物\n")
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
        other = self.put(".agents/skills/not-in-manifest")
        before = snapshot(self.home / ".agents")
        out = self.run_cli("apply")
        self.assertFalse((self.home / ".agents/skills/gpt-taste").exists())
        self.assertFalse((self.home / ".agents/skills/design-taste-frontend").exists())
        self.assertFalse((self.home / ".agents/skills/full-output-enforcement").exists())
        self.assertTrue(other.is_dir())
        self.run_cli("restore", out.split("退避ID: ")[1].split()[0])
        self.assertEqual(before, snapshot(self.home / ".agents"))

    def test_category_limits_and_does_not_retire(self):
        self.run_cli("apply", "--category", "writing/composition", "--category", "writing/academic")
        names = {p.name for p in (self.home / ".agents/skills").iterdir()}
        self.assertEqual(names, {"article-writing", "academic-writing", "japanese-tech-writing", "cognitive-rhythm-writing"})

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
        (out / "dist/frontend-design/SKILL.md").write_text("壊れた")
        self.run_cli("verify", root=out, code=1)

    # ------------------------------------------------ 失敗したときの動き

    def load(self):
        """途中で失敗させる試験用に、同じプロセスで動かす。"""
        spec = importlib.util.spec_from_file_location("install_under_test", ROOT / "install.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        self.enterContext_(mock.patch.dict(os.environ, HOME=str(self.home)))
        return m

    def enterContext_(self, cm):  # unittest.enterContextはPython 3.11から
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)

    def inside(self, m, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["install.py", *argv]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = m.main()
        return code, out.getvalue()

    def edited(self, rel, text="手直しした物\n"):
        return self.put(rel, "---\nname: x\ndescription: y\n---\n" + text)

    def make_known(self, m, *names):
        """試験用の中身を、棚卸し済みの物として扱わせる。"""
        known = m.known_digests()
        for rel in names:
            known.setdefault(Path(rel).name, []).append(m.digest(m.read_tree(self.home / rel), modes=False))
        self.enterContext_(mock.patch.object(m, "known_digests", lambda *roots: known))

    def backup_id(self):
        return max(p.name for p in (self.home / ".local/state/writing-design-skills/backups").iterdir())

    def test_restore_reports_missing_item_and_can_retry(self):
        m = self.load()
        for n in ("stop-slop", "writing-guidelines"):
            self.put(".claude/skills/" + n)
        self.make_known(m, ".claude/skills/stop-slop", ".claude/skills/writing-guidelines")
        before = snapshot(self.home / ".claude")
        self.assertEqual(self.inside(m, "apply", "--skill", "stop-slop", "--skill", "writing-guidelines")[0], 0)
        ident = self.backup_id()
        backup = self.home / ".local/state/writing-design-skills/backups" / ident
        item = next(p for p in (backup / "items").iterdir() if p.name.endswith("stop-slop"))
        item.rename(self.home / "elsewhere")
        code, out = self.inside(m, "restore", ident)
        self.assertEqual(code, 3, out)
        self.assertIn(str(self.home / ".claude/skills/stop-slop"), out)
        self.assertIn("2件のうち1件", out)
        self.assertFalse((backup / "restored").exists())
        self.assertTrue((self.home / ".claude/skills/writing-guidelines/SKILL.md").is_file())
        # 中身が違う物を戻しても、成功とは言わない
        item.mkdir()
        (item / "SKILL.md").write_text("別の物")
        self.assertEqual(self.inside(m, "restore", ident)[0], 3)
        shutil.rmtree(item)
        (self.home / "elsewhere").rename(item)
        code, out = self.inside(m, "restore", ident)
        self.assertEqual(code, 0, out)
        self.assertEqual(before, snapshot(self.home / ".claude"))
        self.assertEqual(self.inside(m, "restore", ident)[0], 2)

    def test_restore_can_be_closed_with_missing_item(self):
        m = self.load()
        self.put(".claude/skills/stop-slop")
        self.make_known(m, ".claude/skills/stop-slop")
        self.inside(m, "apply", "--skill", "stop-slop")
        backup = self.home / ".local/state/writing-design-skills/backups" / self.backup_id()
        shutil.rmtree(next((backup / "items").iterdir()))
        self.assertEqual(self.inside(m, "restore", backup.name, "--accept-missing")[0], 3)
        self.assertIn("stop-slop", (backup / "restored").read_text())

    def test_restore_reads_first_journal_format(self):
        backup = self.home / ".local/state/writing-design-skills/backups/20260101-000000-000000"
        (backup / "items").mkdir(parents=True)
        (backup / "items/0-a").mkdir()
        entries = [dict(path=str(self.home / ".claude/skills" / n), saved=f"items/{i}-{n}", op="retire") for i, n in enumerate("ab")]
        (backup / "journal.json").write_text(json.dumps(entries))
        self.assertIn("skills/b", self.run_cli("restore", backup.name, code=3))
        self.assertTrue((self.home / ".claude/skills/a").is_dir())
        (backup / "items/1-b").mkdir()
        self.run_cli("restore", backup.name)
        self.assertTrue((self.home / ".claude/skills/b").is_dir())

    def test_every_interruption_point_can_be_restored(self):
        """台帳の書き込みと移動を、1回目から順に1か所ずつ失敗させる。どこで止まっても元に戻る。"""
        m = self.load()
        self.put(".agents/skills/frontend-design")
        self.put(".claude/skills/stop-slop")
        self.make_known(m, ".agents/skills/frontend-design", ".claude/skills/stop-slop")
        before = snapshot(self.home)
        args = ("apply", "--skill", "frontend-design", "--skill", "stop-slop", "--skill", "impeccable")
        for owner, name in ((m.json, "dump"), (m.os, "rename"), (m.os, "replace"), (m.os, "fsync")):
            real, n = getattr(owner, name), 0
            while True:
                n, calls = n + 1, []

                def flaky(*a, **k):
                    calls.append(1)
                    if len(calls) == n:
                        raise OSError(errno.ENOSPC, "No space left on device")
                    return real(*a, **k)

                with self.subTest(point=f"{name} {n}回目"):
                    with mock.patch.object(owner, name, flaky):
                        code, out = self.inside(m, *args)
                    if len(calls) < n:
                        self.assertEqual(code, 0, out)
                    else:
                        self.assertEqual(code, 2, out)
                    root = self.home / ".local/state/writing-design-skills/backups"
                    if any(root.iterdir()):
                        code, out = self.inside(m, "restore", self.backup_id())
                        self.assertEqual(code, 0, out)
                    else:
                        self.assertIn("何も変えていない", out)
                    shutil.rmtree(self.home / ".local")
                    self.assertEqual(before, snapshot(self.home))
                if len(calls) < n:
                    break
            self.assertGreater(n, 3)

    def test_move_across_filesystems(self):
        m = self.load()
        old = self.put(".claude/skills/stop-slop")
        (old / "link").symlink_to("SKILL.md")
        self.make_known(m, ".claude/skills/stop-slop")
        before = snapshot(self.home / ".claude")
        real = os.rename

        def exdev(src, dst):
            if Path(src).parent != Path(dst).parent:
                raise OSError(errno.EXDEV, "Cross-device link")
            real(src, dst)

        with mock.patch.object(m.os, "rename", exdev):
            self.assertEqual(self.inside(m, "apply")[0], 0)
            self.assertEqual(self.inside(m, "status")[0], 0)
            self.assertEqual(self.inside(m, "restore", self.backup_id())[0], 0)
        self.assertEqual(before, snapshot(self.home / ".claude"))

    def test_restore_removes_only_folders_it_made(self):
        shutil.rmtree(self.home / ".agents")
        self.run_cli("apply")
        self.run_cli("restore", self.backup_id())
        self.assertFalse((self.home / ".agents").exists())
        self.assertTrue((self.home / ".claude/skills").is_dir())

    def test_restore_refuses_when_folder_points_elsewhere(self):
        for n in ("a", "b"):
            (self.home / n / "skills").mkdir(parents=True)
        shutil.rmtree(self.home / ".claude")
        (self.home / ".claude").mkdir()
        (self.home / ".claude/skills").symlink_to(self.home / "a/skills")
        self.run_cli("apply", "--skill", "frontend-design")
        (self.home / ".claude/skills").unlink()
        (self.home / ".claude/skills").symlink_to(self.home / "b/skills")
        other = self.put("b/skills/frontend-design", "無関係な物")
        out = self.run_cli("restore", self.backup_id(), code=3)
        self.assertIn("別の場所", out)
        self.assertEqual((other / "SKILL.md").read_text(), "無関係な物")

    def test_restore_leaves_recreated_folder_alone(self):
        self.run_cli("apply", "--skill", "frontend-design")
        (self.home / ".claude/skills").rename(self.home / "old-skills")
        other = self.put(".claude/skills/frontend-design", "無関係な物")
        self.assertIn("作り直されている", self.run_cli("restore", self.backup_id(), code=3))
        self.assertEqual((other / "SKILL.md").read_text(), "無関係な物")

    def test_first_journal_format_leaves_unplaced_and_unreadable_items(self):
        backup = self.home / ".local/state/writing-design-skills/backups/20260101-000000-000000"
        (backup / "staging/2").mkdir(parents=True)
        (backup / "items/1-good").mkdir(parents=True)
        os.mkfifo(backup / "items/0-bad")
        folder = self.home / ".claude/skills"
        (backup / "journal.json").write_text(json.dumps([
            dict(path=str(folder / "bad"), saved="items/0-bad", op="retire"),
            dict(path=str(folder / "good"), saved="items/1-good", op="retire"),
            dict(path=str(folder / "new"), saved=None, op="add")]))
        other = self.put(".claude/skills/new", "無関係な物")
        self.assertIn("skills/bad", self.run_cli("restore", backup.name, code=3))
        self.assertTrue((folder / "good").is_dir())
        self.assertEqual((other / "SKILL.md").read_text(), "無関係な物")

    def test_first_journal_format_survives_interrupted_restore(self):
        m = self.load()
        backup = self.home / ".local/state/writing-design-skills/backups/20260101-000000-000000"
        (backup / "items/0-a").mkdir(parents=True)
        (backup / "items/0-a/SKILL.md").write_text("元の物")
        (backup / "journal.json").write_text(json.dumps([dict(path=str(self.home / ".claude/skills/a"), saved="items/0-a", op="retire")]))
        real = m.move

        def stop(*args):
            real(*args)
            raise KeyboardInterrupt

        with mock.patch.object(m, "move", stop), self.assertRaises(KeyboardInterrupt):
            self.inside(m, "restore", backup.name)
        self.assertEqual(self.inside(m, "restore", backup.name)[0], 0)
        self.assertEqual((self.home / ".claude/skills/a/SKILL.md").read_text(), "元の物")

    def test_lost_item_is_not_hidden_by_a_new_file(self):
        m = self.load()
        self.put(".claude/skills/stop-slop")
        self.make_known(m, ".claude/skills/stop-slop")
        real, calls = os.replace, []

        def second_fails(src, dst):
            calls.append(1)
            if len(calls) > 1:
                raise OSError(errno.ENOSPC, "No space left on device")
            real(src, dst)

        with mock.patch.object(m.os, "replace", second_fails):
            self.assertEqual(self.inside(m, "apply", "--skill", "stop-slop")[0], 2)
        backup = self.home / ".local/state/writing-design-skills/backups" / self.backup_id()
        self.assertEqual(json.loads((backup / "journal.json").read_text())["entries"][0]["state"], "planned")
        shutil.rmtree(next((backup / "items").iterdir()))
        self.put(".claude/skills/stop-slop", "あとから作った別の物")
        self.assertEqual(self.inside(m, "restore", backup.name)[0], 3)

    # ------------------------------------------------ 要確認の物を広げない

    def test_conflicting_source_is_not_published(self):
        self.edited(".agents/skills/frontend-design")
        out = self.run_cli("apply", "--skill", "frontend-design", "--dry-run", code=3)
        self.assertIn("保留", out)
        self.assertIn("変更なし", self.run_cli("apply", "--skill", "frontend-design", code=3))
        for d in (".claude", ".codex", ".codex-homes/c"):
            self.assertFalse(os.path.lexists(self.home / d / "skills/frontend-design"), d)
        self.run_cli("apply", "--skill", "frontend-design", "--target", "claude", code=3)
        self.assertFalse(os.path.lexists(self.home / ".claude/skills/frontend-design"))

    def test_partial_apply_says_so(self):
        self.edited(".agents/skills/frontend-design")
        for flags in (["--dry-run"], []):
            out = self.run_cli("apply", *flags, code=3)
            self.assertIn("一部だけ", out)
            self.assertIn(str(self.home / ".agents/skills/frontend-design"), out)
        self.assertTrue((self.home / ".claude/skills/article-writing/SKILL.md").is_file())

    def test_forced_plan_matches_what_happens(self):
        self.edited(".agents/skills/frontend-design")
        self.edited(".claude/skills/writing-guidelines")
        args = ("apply", "--force-known-name", "--skill", "frontend-design", "--skill", "writing-guidelines")
        dry = self.run_cli(*args, "--dry-run")
        real = self.run_cli(*args)
        self.assertNotIn("触らない", dry + real)
        self.assertIn("強制更新  frontend-design", dry)
        self.assertIn("強制撤去  writing-guidelines", dry)
        plan = lambda text: text.split("合計: ")[0]
        self.assertEqual(plan(dry), plan(real))
        self.assertFalse((self.home / ".claude/skills/writing-guidelines").exists())
        self.assertTrue((self.home / ".claude/skills/frontend-design/SKILL.md").is_file())

    def test_diff_shows_edits(self):
        self.edited(".claude/skills/writing-guidelines", "ここを手直しした\n")
        self.assertIn("+ここを手直しした", self.run_cli("diff", "--skill", "writing-guidelines"))
        # 原本があれば、編集した行だけを出す
        originals = self.home / "originals"
        (originals / "writing-guidelines").mkdir(parents=True)
        (originals / "writing-guidelines/SKILL.md").write_text("---\nname: x\ndescription: y\n---\n")
        out = self.home / "pkg"
        self.run_cli("build", str(out), "--originals", str(originals), "--unverified-originals")
        text = self.run_cli("diff", "--skill", "writing-guidelines", root=out)
        self.assertIn("+ここを手直しした", text)
        self.assertNotIn("+name: x", text)

    def test_target_filter_checks_source(self):
        for flags in (["--dry-run"], []):
            self.run_cli("apply", "--target", "codex", "--skill", "frontend-design", *flags, code=2)
        self.run_cli("apply")
        self.run_cli("status", "--target", "codex", "--skill", "frontend-design")
        (self.home / ".agents/skills/frontend-design").rename(self.home / "moved")
        self.assertIn("無い", self.run_cli("status", "--target", "codex", "--skill", "frontend-design", code=1))

    def test_target_that_links_to_another_target(self):
        shutil.rmtree(self.home / ".codex/skills")
        (self.home / ".codex/skills").symlink_to(self.home / ".agents/skills")
        self.run_cli("apply", "--skill", "frontend-design", "--target", "codex")
        self.assertTrue((self.home / ".codex/skills/frontend-design/SKILL.md").is_file())
        r = subprocess.run([sys.executable, str(ROOT / "install.py"), "apply", "--skill", "article-writing", "--target", "codex"],
                           capture_output=True, text=True, env={**os.environ, "HOME": str(self.home) + "/"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.home / ".codex/skills/article-writing/SKILL.md").is_file())

    def test_without(self):
        self.run_cli("apply")
        self.run_cli("apply", "--without", "impeccable", "--without", "impeccable")
        for d in (".agents", ".claude", ".codex"):
            self.assertEqual({p.name for p in (self.home / d / "skills").iterdir()}, DEFAULT - {"impeccable"})
        self.run_cli("status", "--without", "impeccable")

    # ------------------------------------------------ 丸ごとの保存

    def test_backup_keeps_links_and_covers_every_target(self):
        self.put(".claude-homes/other/skills/mine")
        (self.home / ".claude/skills/broken").symlink_to("/nowhere/at/all")
        (self.home / ".claude/skills/empty").mkdir()
        nested = self.put(".codex/skills/nested/.git")
        os.link(nested / "SKILL.md", nested / "hard")
        saved = self.home / "saved"
        self.run_cli("backup", str(saved))
        listing = json.loads((saved / "LISTING.json").read_text())
        self.assertEqual(listing["files"][".claude/skills/broken"], ["link", None, "/nowhere/at/all"])
        self.assertEqual(listing["files"][".claude-homes/b/skills"][0], "link")
        for rel in (".claude-homes/other/skills/mine/SKILL.md", ".claude/skills/empty", ".codex/skills/nested/.git/hard"):
            self.assertIn(rel, listing["files"])
        with self.subTest("applyが変える場所は、すべて保存した導入先の中にある"):
            before = snapshot(self.home)
            self.run_cli("apply", "--backup", str(saved))
            journal = json.loads(next((self.home / ".local/state/writing-design-skills/backups").glob("*/journal.json")).read_text())
            places = [str(self.home / p["path"]) for p in listing["places"]]
            for e in journal["entries"]:
                self.assertIn(str(Path(e["path"]).parent), places)
            self.run_cli("compare", str(saved), code=1)
            self.run_cli("apply", "--backup", str(saved), code=2)
            self.run_cli("restore", self.backup_id())
            self.run_cli("compare", str(saved))
            shutil.rmtree(self.home / ".local")
            self.assertEqual(before, snapshot(self.home))
        with self.subTest("取り出すと、元と同じになる"):
            out = self.home / "extracted"
            out.mkdir()
            subprocess.run(["tar", "-xzf", str(saved / "skills.tar.gz"), "-C", str(out)], check=True)
            self.assertEqual(snapshot(out / ".codex/skills"), snapshot(self.home / ".codex/skills"))
            self.assertEqual(os.readlink(out / ".claude/skills/broken"), "/nowhere/at/all")

    def test_backup_stops_when_something_cannot_be_read(self):
        locked = self.put(".codex/skills/locked") / "SKILL.md"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        if os.access(locked, os.R_OK):
            self.skipTest("rootでは読めてしまう")
        self.run_cli("backup", str(self.home / "saved"), code=2)
        self.assertEqual([p.name for p in self.home.glob("saved*")], [])

    def test_damaged_backup_is_rejected(self):
        self.put(".codex/skills/mine")
        saved = self.home / "saved"
        self.run_cli("backup", str(saved))
        listing = json.loads((saved / "LISTING.json").read_text())
        listing["files"][".codex/skills/mine/lost"] = ["file", 0o644, "0"]
        (saved / "LISTING.json").write_text(json.dumps(listing))
        self.run_cli("apply", "--backup", str(saved), code=2)
        self.assertFalse((self.home / ".codex/skills/frontend-design").exists())

    def test_truncated_backup_is_rejected(self):
        self.put(".codex/skills/mine")
        self.run_cli("backup", str(self.home / "saved"))
        archive = self.home / "saved/skills.tar.gz"
        archive.write_bytes(archive.read_bytes()[:-8])
        self.run_cli("compare", str(self.home / "saved"), code=2)

    def test_backup_leaves_other_folders_alone(self):
        self.put("saved.partial", "無関係な物")
        self.run_cli("backup", str(self.home / "saved"))
        self.assertTrue((self.home / "saved.partial/SKILL.md").is_file())
        self.assertEqual(len(list(self.home.glob("saved*"))), 2)


if __name__ == "__main__":
    unittest.main()
