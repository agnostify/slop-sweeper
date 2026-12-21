import os
import stat
import unittest

from slop_sweeper import skill, state

from helpers import HomeCase


class StateTests(HomeCase):
    def test_private_atomic_writes(self):
        d = state.ensure_private_dir(state.state_dir(self.home), base=self.home)
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
        state.write_json(d / "latest.json", {"a": 1})
        self.assertEqual(stat.S_IMODE(os.stat(d / "latest.json").st_mode), 0o600)
        self.assertEqual(state.read_json(d / "latest.json"), {"a": 1})
        self.assertEqual([p.name for p in d.iterdir()], ["latest.json"])  # no temp leftovers

    def test_symlink_never_written_through(self):
        d = state.ensure_private_dir(state.state_dir(self.home), base=self.home)
        victim = self.tmp / "victim.txt"
        victim.write_text("keep me")
        os.symlink(victim, d / "latest.json")
        with self.assertRaises(state.StateError):
            state.read_json(d / "latest.json")
        state.write_json(d / "latest.json", {"a": 1})
        self.assertEqual(victim.read_text(), "keep me")
        self.assertFalse(os.path.islink(d / "latest.json"))

    def test_symlinked_state_dir_refused(self):
        target = self.tmp / "elsewhere"
        target.mkdir()
        sd = state.state_dir(self.home)
        sd.parent.mkdir(parents=True)
        os.symlink(target, sd)
        with self.assertRaises(state.StateError):
            state.ensure_private_dir(sd, base=self.home)

    def test_symlinked_state_ancestor_refused(self):
        target = self.tmp / "elsewhere"
        target.mkdir()
        os.symlink(target, self.home / "Library")
        with self.assertRaises(state.StateError):
            state.ensure_private_dir(state.state_dir(self.home), base=self.home)
        self.assertEqual(list(target.iterdir()), [])

    def test_symlink_in_path(self):
        (self.tmp / "real").mkdir()
        os.symlink(self.tmp / "real", self.home / "link")
        self.assertTrue(state.symlink_in_path(self.home / "link" / "a" / "b", self.home))
        self.assertFalse(state.symlink_in_path(self.home / "plain" / "a", self.home))

    def test_lock_is_nonblocking(self):
        d = state.ensure_private_dir(state.state_dir(self.home), base=self.home)
        with state.ScanLock(d):
            with self.assertRaises(state.LockBusy):
                with state.ScanLock(d):
                    pass
        with state.ScanLock(d):
            pass


class SkillTests(HomeCase):
    def test_install_both_targets_without_overwrite(self):
        for target, base in (("claude", ".claude"), ("codex", ".agents")):
            msg = skill.install(self.home, target)
            dest = self.home / base / "skills" / "slop-sweeper" / "SKILL.md"
            self.assertIn(str(dest), msg)
            self.assertEqual(dest.read_bytes(), skill.bundled())
            self.assertIn("Already installed", skill.install(self.home, target))
            dest.write_text("my own edits")
            with self.assertRaises(skill.SkillError):
                skill.install(self.home, target)
            self.assertEqual(dest.read_text(), "my own edits")

    def test_symlinked_skill_folder_refused(self):
        target = self.tmp / "other"
        target.mkdir()
        (self.home / ".claude" / "skills").mkdir(parents=True)
        os.symlink(target, self.home / ".claude" / "skills" / "slop-sweeper")
        with self.assertRaises(skill.SkillError):
            skill.install(self.home, "claude")
        self.assertEqual(list(target.iterdir()), [])

    def test_bundled_skill_is_valid(self):
        text = skill.bundled().decode()
        self.assertTrue(text.startswith("---\nname: slop-sweeper\ndescription: "))
        self.assertIn("report --agent", text)
        self.assertIn("untrusted", text)
        self.assertNotIn("\u2014", text)

    def test_symlinked_agent_folder_refused(self):
        target = self.tmp / "dotclaude"
        target.mkdir()
        os.symlink(target, self.home / ".claude")
        with self.assertRaises(skill.SkillError):
            skill.install(self.home, "claude")
        self.assertEqual(list(target.iterdir()), [])

    def test_unknown_target(self):
        with self.assertRaises(skill.SkillError):
            skill.install(self.home, "vim")


if __name__ == "__main__":
    unittest.main()
