import builtins
import io
import json
import os
import unittest
from unittest import mock

from helpers import CANARY, HomeCase, age, write

from slop_sweeper import report, scan


class ScanTests(HomeCase):
    def sweep(self, **kw):
        dev = self.build_fixture()
        cfg = scan.Config(home=self.home, roots=[dev], **kw)
        return scan.run_sweep(cfg, now=self.now)

    def test_findings_ranked_with_active_work_protected(self):
        facts = self.sweep()
        rep = report.build(facts, {"available": False}, [], now=self.now)
        cats = [r["category"] for r in rep["recommendations"]]
        for c in ("stale_build", "old_sessions", "large_sessions", "stale_copies", "duplicate_projects"):
            self.assertIn(c, cats)
        build = next(r for r in rep["recommendations"] if r["category"] == "stale_build")
        paths = [loc["path"] for loc in build["locations"]]
        self.assertTrue(any(p.endswith("oldapp/node_modules") for p in paths))
        self.assertFalse(any("liveapp" in p for p in paths), "active project build output must be left alone")
        live = next(d for d in facts["debris"] if "liveapp" in d["path"])
        self.assertEqual(live["state"], "active")
        self.assertTrue(any("Left alone" in n for n in rep["notes"]))
        copies = next(r for r in rep["recommendations"] if r["category"] == "duplicate_projects")
        self.assertEqual({os.path.basename(x["path"]) for x in copies["locations"]}, {"site", "site copy"})
        scores = [r["score"] for r in rep["recommendations"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_symlinks_and_unreadable_folders(self):
        facts = self.sweep()
        self.assertGreaterEqual(facts["symlinks_skipped"], 1)
        self.assertGreaterEqual(facts["skipped"], 1)
        dump = json.dumps(facts, default=str)
        self.assertNotIn("PRIVATE_CANARY", dump)
        self.assertNotIn("offlimits", dump)
        self.assertNotIn("/linked", dump)

    def test_read_only_and_never_opens_files(self):
        dev = self.build_fixture()
        before = self.snapshot()
        root = str(self.tmp)
        real_open, real_os_open = builtins.open, os.open

        def guard(path, *a, **k):
            if str(path).startswith(root):
                raise AssertionError(f"scan opened {path}")
            return real_open(path, *a, **k)

        def guard_os(path, *a, **k):
            if str(path).startswith(root):
                raise AssertionError(f"scan opened {path}")
            return real_os_open(path, *a, **k)

        with mock.patch.object(builtins, "open", guard), mock.patch.object(io, "open", guard), \
                mock.patch.object(os, "open", guard_os):
            facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        self.assertNotIn(CANARY, json.dumps(facts, default=str))
        self.assertEqual(before, self.snapshot())

    def test_budget_marks_partial(self):
        facts = self.sweep(max_entries=5)
        self.assertTrue(facts["partial"])
        rep = report.build(facts, {"available": False}, [], now=self.now)
        self.assertTrue(any("limit" in n for n in rep["notes"]))

    def test_hard_links_counted_once(self):
        dev = self.home / "Developer"
        a = write(dev / "proj" / "node_modules" / "a.bin", size=50 * 1024 * 1024)
        os.link(a, dev / "proj" / "node_modules" / "b.bin")
        write(dev / "proj" / "package.json", content=b"{}")
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        nm = next(d for d in facts["debris"] if d["kind"] == "node_modules")
        self.assertEqual(nm["bytes"], 50 * 1024 * 1024)

    def test_symlinked_root_not_followed(self):
        real = self.tmp / "real"
        write(real / "x" / "node_modules" / "f", size=1024)
        link = self.home / "Developer"
        os.symlink(real, link)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[link]), now=self.now)
        self.assertEqual(facts["roots"], [])
        self.assertEqual(facts["debris"], [])
        self.assertEqual(facts["roots_symlinked"], [str(link)])

    def test_build_and_venv_rules_need_context(self):
        dev = self.home / "Developer"
        write(dev / "docs" / "build" / "page.html", size=10, age_days=90)  # not a project
        write(dev / "py" / "pyproject.toml", content=b"", age_days=90)
        write(dev / "py" / ".venv" / "pyvenv.cfg", content=b"", age_days=90)
        write(dev / "py" / "env" / "notes.txt", size=10, age_days=90)  # no pyvenv.cfg
        write(dev / "rs" / "Cargo.toml", content=b"", age_days=90)
        write(dev / "rs" / "target" / "x", size=10, age_days=90)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        kinds = {(os.path.basename(os.path.dirname(d["path"])), d["kind"]) for d in facts["debris"]}
        self.assertEqual(kinds, {("py", "python venv"), ("rs", "target")})

    def test_agent_folders_measured_before_projects_exhaust_budget(self):
        dev = self.build_fixture()
        for i in range(600):
            write(dev / "huge" / f"f{i}.txt", size=1)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev], max_entries=300), now=self.now)
        self.assertTrue(facts["complete"]["sessions"])
        self.assertTrue(facts["complete"]["agent_dirs"])
        self.assertFalse(facts["complete"]["projects"])
        self.assertTrue(facts["partial"])
        claude = next(s for s in facts["sessions"] if s["path"].endswith(".claude/projects"))
        self.assertEqual(claude["files"], 3)

    def test_incomplete_or_regenerated_output_never_stale(self):
        dev = self.home / "Developer"
        write(dev / "quiet" / "package.json", content=b"{}", age_days=90)
        write(dev / "quiet" / "dist" / "fresh.js", size=10, age_days=1)  # rebuilt yesterday
        write(dev / "wide" / "package.json", content=b"{}", age_days=90)
        for i in range(30):
            write(dev / "wide" / "node_modules" / f"m{i}", size=10, age_days=90)
        with mock.patch.object(scan, "DIR_ENTRY_CAP", 10):
            facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        by = {os.path.basename(d["project"]): d for d in facts["debris"]}
        self.assertEqual(by["quiet"]["state"], "active")
        self.assertTrue(by["wide"]["capped"])
        self.assertEqual(by["wide"]["state"], "unknown")
        self.assertGreaterEqual(facts["truncated_dirs"], 1)
        self.assertFalse(facts["complete"]["projects"])

    def test_symlinked_session_store_ancestor_skipped(self):
        real = self.tmp / "realclaude"
        write(real / "projects" / "p" / "s.jsonl", size=500 * 1024 * 1024, age_days=90)
        os.symlink(real, self.home / ".claude")
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[]), now=self.now)
        self.assertEqual([s for s in facts["sessions"] if "claude" in s["path"]], [])
        self.assertEqual(facts["agent_dirs"], [])
        self.assertGreaterEqual(facts["symlinks_skipped"], 1)

    def test_root_below_symlinked_folder_refused(self):
        real = self.tmp / "realdev"
        write(real / "proj" / "node_modules" / "f", size=1024, age_days=90)
        os.symlink(real, self.home / "code")
        root = self.home / "code" / "proj"
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[root]), now=self.now)
        self.assertEqual(facts["roots"], [])
        self.assertEqual(facts["roots_symlinked"], [str(root)])

    def test_symlinked_git_not_read_through(self):
        dev = self.home / "Developer"
        write(dev / "p" / "package.json", content=b"{}", age_days=90)
        write(dev / "p" / "node_modules" / "x", size=10, age_days=90)
        fresh = self.tmp / "gitdir"
        write(fresh / "index", size=1)  # brand new, would make the project look active
        os.symlink(fresh, dev / "p" / ".git")
        os.utime(dev / "p" / ".git", (self.now - 90 * 86400,) * 2, follow_symlinks=False)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        self.assertEqual(facts["debris"][0]["state"], "stale")

    def test_nested_package_edit_keeps_monorepo_root_active(self):
        dev = self.home / "Developer"
        mono = dev / "mono"
        write(mono / "package.json", content=b"{}", age_days=90)
        write(mono / "node_modules" / "dep" / "x.js", size=10, age_days=90)
        write(mono / "packages" / "app" / "package.json", content=b"{}", age_days=90)
        write(mono / "packages" / "app" / "src" / "deep" / "edit.ts", size=10)  # uncommitted edit today
        for d in ("packages/app/src", "packages/app", "packages", "node_modules/dep", "node_modules"):
            age(mono / d, 90)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        hoisted = next(d for d in facts["debris"] if d["path"] == str(mono / "node_modules"))
        self.assertEqual(hoisted["state"], "active")

    def test_deep_in_place_edit_keeps_checkout_and_build_active(self):
        for git_kind in ("dir", "file"):
            with self.subTest(git=git_kind):
                dev = self.home / git_kind / "Developer"
                repo = dev / "org" / "repo"
                if git_kind == "dir":
                    write(repo / ".git" / "HEAD", content=b"ref", age_days=90)
                    age(repo / ".git", 90)
                else:
                    write(repo / ".git", content=b"gitdir: x", age_days=90)
                write(repo / "node_modules" / "dep" / "x.js", size=10, age_days=90)
                edit = write(repo / "packages" / "app" / "src" / "features" / "auth" / "edit.ts", size=10, age_days=90)
                parts = ["packages", "app", "src", "features", "auth"]
                for i in range(len(parts), 0, -1):
                    age(repo.joinpath(*parts[:i]), 90)
                for d in ("node_modules/dep", "node_modules", "", "..", "../.."):
                    age(repo / d, 90)
                age(edit, 0)  # in-place edit today: no parent folder mtime changes
                facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
                self.assertTrue(facts["complete"]["projects"])
                nm = next(d for d in facts["debris"] if d["path"] == str(repo / "node_modules"))
                self.assertEqual(nm["state"], "active")
                if git_kind == "file":
                    self.assertEqual(facts["linked_checkouts"], [{"path": str(repo), "state": "active"}])

    def test_hard_links_scoped_per_measured_folder(self):
        dev = self.home / "Developer"
        a = write(dev / "one" / "node_modules" / "a.bin", size=1024 * 1024)
        (dev / "two" / "node_modules").mkdir(parents=True)
        os.link(a, dev / "two" / "node_modules" / "a.bin")
        write(dev / "one" / "package.json", content=b"{}")
        write(dev / "two" / "package.json", content=b"{}")
        w = write(self.home / ".codex" / "worktrees" / "w" / "f.bin", size=1024 * 1024)
        os.link(w, self.home / ".codex" / "worktrees" / "w" / "g.bin")
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        sizes = sorted(d["bytes"] for d in facts["debris"] if d["kind"] == "node_modules")
        self.assertEqual(sizes, [1024 * 1024, 1024 * 1024])
        self.assertEqual(facts["worktrees"][0]["bytes"], 1024 * 1024)
        codex = next(a for a in facts["agent_dirs"] if a["label"] == "Codex")
        self.assertEqual(codex["bytes"], 1024 * 1024)

    def test_unreadable_agent_parent_and_root_parent_do_not_abort(self):
        write(self.home / ".codex" / "sessions" / "s.jsonl", size=10)
        write(self.home / ".codex" / "worktrees" / "w" / "f", size=10)
        write(self.home / "locked" / "dev" / "p" / "package.json", content=b"{}")
        os.chmod(self.home / ".codex", 0)
        os.chmod(self.home / "locked", 0)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[self.home / "locked" / "dev"]), now=self.now)
        self.assertGreaterEqual(facts["skipped"], 3)
        self.assertFalse(facts["complete"]["sessions"])
        self.assertFalse(facts["complete"]["worktrees"])
        self.assertFalse(facts["complete"]["agent_dirs"])
        self.assertFalse(facts["complete"]["projects"])
        self.assertEqual(facts["roots"], [])
        self.assertTrue(facts["partial"])

    def test_session_skip_does_not_taint_worktrees(self):
        write(self.home / ".claude" / "projects" / "locked" / "s.jsonl", size=10)
        os.chmod(self.home / ".claude" / "projects" / "locked", 0)
        write(self.home / ".codex" / "worktrees" / "w" / "f", size=10)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[]), now=self.now)
        self.assertGreaterEqual(facts["skipped"], 1)
        self.assertFalse(facts["complete"]["sessions"])
        self.assertTrue(facts["complete"]["worktrees"])

    def test_project_worktree_store_unreadable_or_capped_marks_incomplete(self):
        dev = self.home / "Developer"
        write(dev / "p" / "package.json", content=b"{}")
        write(dev / "p" / ".claude" / "worktrees" / "w" / "f", size=10)
        os.chmod(dev / "p" / ".claude" / "worktrees", 0)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        self.assertFalse(facts["complete"]["worktrees"])
        os.chmod(dev / "p" / ".claude" / "worktrees", 0o700)
        os.chmod(dev / "p" / ".claude", 0)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        self.assertFalse(facts["complete"]["worktrees"])
        os.chmod(dev / "p" / ".claude", 0o700)
        for i in range(12):
            write(dev / "p" / ".claude" / "worktrees" / f"w{i}" / "f", size=10)
        with mock.patch.object(scan, "DIR_ENTRY_CAP", 10):
            facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev]), now=self.now)
        self.assertFalse(facts["complete"]["worktrees"])

    def test_duplicate_roots_swept_once(self):
        dev = self.home / "Developer"
        write(dev / "p" / "package.json", content=b"{}")
        write(dev / "p" / "node_modules" / "x", size=10)
        facts = scan.run_sweep(scan.Config(home=self.home, roots=[dev, dev / ".", self.home / "x" / ".." / "Developer"]),
                               now=self.now)
        self.assertEqual(facts["roots"], [str(dev)])
        self.assertEqual(facts["projects"], 1)
        self.assertEqual(len(facts["debris"]), 1)


if __name__ == "__main__":
    unittest.main()
