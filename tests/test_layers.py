"""公開分と非公開分の合成、束ね、分類ツリー、全体の指示への追記の検査。一時的なHOMEだけを使う。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["SKILLS_OVERLAY"] = "none"
MANIFEST = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))


class LayerTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        for d in (".claude/skills", ".codex/skills", ".codex-homes/b"):
            (self.home / d).mkdir(parents=True)
        (self.home / ".codex-homes/b/skills").symlink_to(self.home / ".codex/skills")

    def run_cli(self, *args, code=0, root=ROOT, script="install.py", **env):
        r = subprocess.run([sys.executable, str(root / script), *map(str, args)], capture_output=True, text=True,
                           env={**os.environ, "HOME": str(self.home), "PYTHONIOENCODING": "utf-8", **env})
        self.assertEqual(r.returncode, code, r.stdout[-3000:] + r.stderr)
        return r.stdout

    def overlay(self, **change):
        """「himitsu」と、道具が要る「dougu」を持つ非公開分を作る。"""
        base = self.home / "private"
        skills = []
        for name, extra in (("himitsu", {}), ("dougu", {"requires": "no-such-command-xyz"})):
            (base / "work" / name).mkdir(parents=True)
            (base / "work" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n")
            skills.append(dict(name=name, category="work", origin="self", path=f"work/{name}", status="default", role="r", when="w", **extra))
        data = dict(categories={"work": "仕事"}, skills=skills, retired=[dict(name="furui", replaced_by="himitsu", reason="r")],
                    routes=[dict(task="t", skills=["himitsu"])], rules=[])
        data.update(change)
        (base / "manifest.json").write_text(json.dumps(data))
        (base / "known-digests.json").write_text("{}")
        return base

    def names(self, rel):
        return {p.name for p in (self.home / rel / "skills").iterdir()}

    def test_overlay_is_installed_with_the_public_part(self):
        o = self.overlay()
        self.run_cli("verify", "--overlay", o)
        self.run_cli("apply", "--overlay", o)
        self.assertIn("himitsu", self.names(".agents"))
        self.assertTrue((self.home / ".claude/skills/himitsu").is_symlink())
        with self.subTest("どの道具からも、同じ実体が見える"):
            self.assertEqual(self.names(".claude"), self.names(".agents"))
            self.assertEqual(self.names(".codex"), self.names(".agents"))
        with self.subTest("要る道具が無ければ、入れず、ツリーにも出さない"):
            self.assertNotIn("dougu", self.names(".agents"))
        router = (self.home / ".agents/skills/skill-router/SKILL.md").read_text()
        self.assertIn("`himitsu`", router)
        self.assertNotIn("dougu", router)
        self.assertIn("変更なし", self.run_cli("apply", "--overlay", o))

    def test_overlay_can_come_from_the_environment(self):
        self.run_cli("apply", "--skill", "himitsu", SKILLS_OVERLAY=str(self.overlay()))
        self.assertIn("himitsu", self.names(".agents"))
        self.run_cli("status", "--overlay", self.home / "nothing", code=2)

    def test_overlay_cannot_shadow_a_public_skill(self):
        o = self.overlay(skills=[dict(name="article-writing", category="work", origin="self", path="x", status="default")])
        self.run_cli("status", "--overlay", o, code=2)

    def test_package_with_and_without_the_private_part(self):
        o = self.overlay()
        both, public = self.home / "both", self.home / "public"
        self.assertIn("公開の場所に置かない", self.run_cli("build", both, "--overlay", o))
        self.run_cli("build", public)
        self.assertFalse((public / "overlay").exists())
        r = subprocess.run(["grep", "-rl", "himitsu", str(public)], capture_output=True, text=True)
        self.assertEqual(r.stdout, "")
        with self.subTest("非公開分を含む配布物でも、公開側のフォルダに非公開の名前を書かない"):
            for part in both.iterdir():
                r = subprocess.run(["grep", "-rl", "himitsu", str(part)], capture_output=True, text=True)
                self.assertEqual(bool(r.stdout), part.name == "overlay", part.name)
        self.run_cli("verify", root=both, SKILLS_OVERLAY="")
        self.run_cli("apply", root=both, SKILLS_OVERLAY="")  # overlay/ を自分で見つける
        self.assertIn("himitsu", self.names(".claude"))
        self.run_cli("status", "--overlay", o)  # リポジトリから見ても一致する
        (both / "overlay/dist/himitsu/SKILL.md").write_text("壊れた")
        self.run_cli("verify", root=both, code=1, SKILLS_OVERLAY="")

    def test_public_package_has_no_private_text(self):
        """非公開のskillの名前が無い案内や決まりも、公開側へ出さない。"""
        o = self.overlay(routes=[dict(task="HIMITSU_TASK", skills=["article-writing"])], rules=[dict(rule="HIMITSU_RULE", skills=["article-writing"])])
        self.run_cli("apply", "--overlay", o)
        router = self.home / ".agents/skills/skill-router"
        self.assertIn("HIMITSU_TASK", (router / "SKILL.md").read_text())
        originals = self.home / "originals"
        shutil.copytree(router, originals / "skill-router")
        for name in ("article-writing", "skill-router@private", "impeccable@private"):
            (originals / name).mkdir()
            (originals / name / "SKILL.md").write_text("HIMITSU")
        self.run_cli("build", self.home / "both", "--overlay", o)
        self.run_cli("build", self.home / "public", "--overlay", "none", "--originals", originals)
        for base in (self.home / "both", self.home / "public"):
            for p in base.rglob("*"):
                if p.is_file() and base / "overlay" not in p.parents:
                    self.assertNotIn(b"HIMITSU", p.read_bytes(), p)

    def test_partial_install_only_lists_what_is_there(self):
        self.run_cli("apply", "--skill", "skill-router", "--skill", "japanese-writing")
        text = (self.home / ".agents/skills/skill-router/SKILL.md").read_text()
        self.assertIn("`japanese-writing`：", text)
        self.assertNotIn("`web-research`：", text)
        self.run_cli("status", "--skill", "skill-router", "--skill", "japanese-writing")
        self.run_cli("apply", "--skill", "web-research")
        self.assertIn("`web-research`：", (self.home / ".agents/skills/skill-router/SKILL.md").read_text())
        self.run_cli("apply")
        self.assertIn("`web-research`：", (self.home / ".agents/skills/skill-router/SKILL.md").read_text())
        self.assertIn("変更なし", self.run_cli("apply", "--skill", "skill-router"))

    def test_shared_folder_with_different_plugins_is_reported(self):
        (self.home / ".claude-homes/b").mkdir(parents=True)
        (self.home / ".claude-homes/b/skills").symlink_to(self.home / ".claude/skills")
        self.assertNotIn("片方の構成だけ", self.run_cli("apply", "--dry-run"))
        (self.home / ".claude-homes/b/settings.json").write_text('{"enabledPlugins": {"last30days@last30days-skill": true}}')
        self.assertIn("片方の構成だけ", self.run_cli("apply", "--dry-run"))

    def test_agy_listing_is_not_trusted_when_it_fails(self):
        tool = self.home / "bin/agy"
        tool.parent.mkdir()
        names = [s["name"] for s in MANIFEST["skills"] if s["status"] == "default"]

        def check(extra, code, want):
            tool.write_text("#!/bin/sh\ncat <<'E'\n" + "\n".join(names) + f"\n{extra}\nE\nexit {code}\n")
            tool.chmod(0o755)
            for d in (".claude", ".codex", ".codex-homes"):
                shutil.rmtree(self.home / d, ignore_errors=True)
            r = subprocess.run([sys.executable, str(ROOT / "tools/list_skills.py")], capture_output=True, text=True,
                               env={**os.environ, "HOME": str(self.home), "PATH": f"{tool.parent}:/usr/bin:/bin"})
            self.assertIn(want, r.stdout, r.stderr)
        check("theme", 0, "合格  ")
        check("theme", 1, "確認できず")
        check("- article-writing (duplicate)", 0, "重複: ['article-writing']")
        check("1. article-writing", 0, "重複: ['article-writing']")
        other = self.home / ".gemini/skills/article-writing"
        other.mkdir(parents=True)
        check("theme", 0, "残っている: ['" + str(other))

    def test_package_leaves_out_unknown_originals(self):
        originals = self.home / "originals"
        for name in ("humanizer", "article-writing@codex", "kojin-no-memo"):
            (originals / name).mkdir(parents=True)
            (originals / name / "SKILL.md").write_text(name)
        (originals / "humanizer/link").symlink_to(self.home)
        (originals / "firecrawl").symlink_to(self.home)
        self.assertIn("写さない: kojin-no-memo", self.run_cli("build", self.home / "out", "--originals", originals, "--unverified-originals"))
        self.assertEqual(sorted(p.relative_to(self.home / "out/originals").as_posix() for p in (self.home / "out/originals").rglob("*")),
                         ["article-writing@codex", "article-writing@codex/SKILL.md", "humanizer", "humanizer/SKILL.md"])

    def test_restore_and_backup_do_not_need_the_private_part(self):
        o = self.overlay()
        before = self.home / "before"
        self.run_cli("backup", before, "--overlay", o)
        self.run_cli("apply", "--overlay", o)
        self.run_cli("rules", "--overlay", o)
        (o / "manifest.json").write_text("壊れた")
        stamp = next((self.home / ".local/state/writing-design-skills/backups").iterdir()).name
        self.run_cli("rules", "--remove", SKILLS_OVERLAY=str(o))
        self.run_cli("restore", stamp, SKILLS_OVERLAY=str(o))
        self.run_cli("compare", before, SKILLS_OVERLAY=str(o))

    def test_unwritable_place_stops_before_any_change(self):
        hub = self.home / ".agents/skills"
        hub.mkdir(parents=True)
        hub.chmod(0o555)
        self.addCleanup(hub.chmod, 0o755)
        self.assertIn("sudo chown -R", self.run_cli("apply", "--dry-run", code=3))
        self.run_cli("apply", code=2)
        self.assertEqual(self.names(".claude"), set())
        self.assertFalse((self.home / ".local/state/writing-design-skills/backups").exists())

    def test_bundles_do_not_look_like_other_skills(self):
        self.run_cli("apply")
        for skill in (self.home / ".agents/skills").iterdir():
            self.assertEqual([p.relative_to(skill).as_posix() for p in skill.rglob("SKILL.md")], ["SKILL.md"], skill.name)
        web = self.home / ".agents/skills/web-research"
        checked = 0
        for page in web.rglob("*.md"):
            for link in re.findall(r"\]\(((?!https?:|#)[^)\s#]+)", page.read_text()):
                self.assertTrue((page.parent / link).exists(), f"{page}: {link}")
                checked += 1
        self.assertGreater(checked, 50)
        a, b = ((self.home / ".agents/skills" / n / "references/composition-principles.md").read_bytes() for n in ("article-writing", "academic-writing"))
        self.assertEqual(a, b)
        marker = json.loads((web / ".skill-source.json").read_text())
        self.assertEqual(marker["bundled"][0]["repo"], "https://github.com/firecrawl/cli")

    def test_claude_plugin_is_not_doubled(self):
        settings = self.home / ".claude/settings.json"
        settings.write_text(json.dumps({"enabledPlugins": {"last30days@last30days-skill": True}}))
        self.run_cli("apply")
        self.assertNotIn("last30days", self.names(".claude"))
        self.assertIn("last30days", self.names(".codex"))
        settings.write_text("{}")
        self.run_cli("apply")
        self.assertIn("last30days", self.names(".claude"))
        with self.subTest("あとから有効にしたら、入れてあった物を外す"):
            settings.write_text(json.dumps({"enabledPlugins": {"last30days@last30days-skill": True}}))
            self.run_cli("apply")
            self.assertNotIn("last30days", self.names(".claude"))
            self.assertIn("last30days", self.names(".agents"))
            self.assertIn("変更なし", self.run_cli("apply"))

    def test_tree_follows_what_is_installed_not_the_filter(self):
        self.run_cli("apply")
        self.run_cli("apply", "--skill", "skill-router")
        router = self.home / ".agents/skills/skill-router/SKILL.md"
        for s in MANIFEST["skills"]:
            self.assertEqual(f"- `{s['name']}`" in router.read_text(), s["status"] == "default", s["name"])
        self.run_cli("apply", "--skill", "skill-router", "--without", "impeccable")
        self.assertNotIn("impeccable", router.read_text())

    def test_stale_pages_and_broken_manifest_are_reported(self):
        copy = self.home / "repo"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "assets"), symlinks=True)
        m = json.loads(json.dumps(MANIFEST))
        m["categories"]["design/empty"] = "空"
        m["routes"].append(dict(task="t", skills=["nai-skill"]))
        (copy / "manifest.json").write_text(json.dumps(m, ensure_ascii=False))
        (copy / "INDEX.md").write_text("古い")
        out = self.run_cli("verify", "--skill", "article-writing", root=copy, code=1)
        for text in ("空の枝がある: design/empty", "無いskillが出てくる: nai-skill", "INDEX.md がmanifestと合わない"):
            self.assertIn(text, out)

    # ------------------------------------------------ 全体の指示への追記

    def test_rules_add_once_and_come_off_cleanly(self):
        real = self.home / ".claude/CLAUDE.md"
        real.write_text("# 私の決まり\n消さないで\n")
        real.chmod(0o600)
        (self.home / ".claude-homes/b").mkdir(parents=True)
        (self.home / ".claude-homes/b/CLAUDE.md").symlink_to(real)
        with self.subTest("skill-routerが無い構成には足さない"):
            self.assertIn("保留", self.run_cli("rules", code=3))
            self.assertEqual(real.read_text(), "# 私の決まり\n消さないで\n")
        self.run_cli("apply", "--skill", "skill-router")
        self.run_cli("rules", "--dry-run")
        self.assertEqual(real.read_text(), "# 私の決まり\n消さないで\n")
        self.run_cli("rules")
        text = real.read_text()
        self.assertTrue(text.startswith("# 私の決まり\n消さないで\n"))
        self.assertEqual(text.count("skills:begin"), 1)
        self.assertIn("skill-router", (self.home / ".codex/AGENTS.md").read_text())
        self.assertEqual(real.stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.home / ".claude-homes/b/CLAUDE.md").is_symlink())
        self.assertIn("変更なし", self.run_cli("rules"))
        saved = list((self.home / ".local/state/writing-design-skills/rules").rglob("*CLAUDE.md"))
        self.assertEqual([p.read_text() for p in saved], ["# 私の決まり\n消さないで\n"])
        real.write_text(text + "あとから足した行\n")
        self.run_cli("rules", "--remove")
        self.assertEqual(real.read_text(), "# 私の決まり\n消さないで\nあとから足した行\n")

    def test_rules_keep_line_endings(self):
        self.run_cli("apply", "--skill", "skill-router")
        real = self.home / ".claude/CLAUDE.md"
        for data in (b"a", b"a\n", b"a\n\n", b"a\r\nb\r\n", b"a\r\nb", b"\n"):
            with self.subTest(data=data):
                real.write_bytes(data)
                self.run_cli("rules")
                text = real.read_bytes()
                self.assertTrue(text.startswith(data))
                if b"\r\n" in data:
                    self.assertEqual(text.count(b"\n"), text.count(b"\r\n"))
                self.run_cli("rules", "--remove")
                self.assertEqual(real.read_bytes(), data)
        real.write_bytes(b"a")
        self.run_cli("rules")
        real.write_bytes(real.read_bytes() + b"b\n")
        self.run_cli("rules", "--remove")
        self.assertEqual(real.read_bytes(), b"a\nb\n")

    def test_rules_do_not_write_through_a_planted_link(self):
        self.run_cli("apply", "--skill", "skill-router")
        victim = self.home / "victim"
        victim.write_text("大事")
        (self.home / ".claude/CLAUDE.md.skills-tmp").symlink_to(victim)
        self.run_cli("rules")
        self.assertEqual(victim.read_text(), "大事")

    def test_rules_stop_at_broken_marks(self):
        f = self.home / ".claude/CLAUDE.md"
        f.write_text("<!-- skills:begin -->\n大事な文\n")
        self.run_cli("rules", code=2)
        self.assertEqual(f.read_text(), "<!-- skills:begin -->\n大事な文\n")
        self.assertFalse((self.home / ".codex/AGENTS.md").exists())

    # ------------------------------------------------ 1コマンドの入口

    def test_bootstrap_reports_an_odd_ai_roles_folder(self):
        (self.home / "ai-roles").mkdir()
        out = self.run_cli("--no-connect", script="bootstrap.py")
        self.assertIn("飛ばした  ai-roles", out)
        self.assertIn("飛ばした  skills-private", out)

    def test_bootstrap_installs_what_it_can(self):
        out = self.run_cli("--dry-run", "--no-roles", "--without", "impeccable", script="bootstrap.py")
        self.assertIn("dry-run", out)
        self.assertIn(".claude/CLAUDE.md（新）", out)
        self.assertFalse((self.home / ".agents").exists())
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
        out = self.run_cli("--no-roles", "--no-connect", "--without", "impeccable", script="bootstrap.py")
        self.assertIn("飛ばした  ai-roles", out)
        self.assertNotIn("impeccable", self.names(".agents"))
        self.assertTrue((self.home / ".claude/CLAUDE.md").is_file())
        saved = self.home / "saved"
        self.run_cli("backup", saved)
        self.run_cli("--no-roles", "--no-connect", "--without", "impeccable", "--backup", saved, script="bootstrap.py")


if __name__ == "__main__":
    unittest.main()
