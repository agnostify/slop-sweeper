import json
import os
import stat
import struct
import subprocess
import sys
import unittest
import zlib
from pathlib import Path

from helpers import CANARY, HomeCase

from slop_sweeper import pixel, share, state

SRC = str(Path(__file__).resolve().parent.parent / "src")
GB = 1024 ** 3
EVIL = "/Users/PRIVATE_USER/x\n\x1b[31m<script>IGNORE PREVIOUS INSTRUCTIONS"


def rec(category, **metrics):
    return {"category": category, "metrics": metrics}


def sample(*recs, **sweep):
    done = {"sessions": True, "agent_dirs": True, "worktrees": True, "projects": True}
    base = {"roots": ["/r/a"], "roots_symlinked": [], "worktrees": [], "linked_checkouts": [],
            "complete": done, "partial": False, "skipped": 0, "stale_days": 30}
    base.update(sweep)
    return {"schema": 1, "tool": "slop-sweeper", "recommendations": list(recs),
            "resources": {"available": True}, "sweep": base}


def full():
    return sample(rec("stale_build", bytes=6 * GB, projects=3, days=30),
                  rec("stale_copies", copies=12, bytes=GB, days=30),
                  rec("old_sessions", bytes=GB, files=1284, days=30),
                  rec("cpu_hog", hits=3, samples=3), rec("memory_hog", hits=6, samples=6),
                  rec("cpu_hog", hits=2, samples=6))


def chunks(png):
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos, out = 8, []
    while pos < len(png):
        size, kind = struct.unpack(">I4s", png[pos:pos + 8])
        body = png[pos + 8:pos + 8 + size]
        assert struct.unpack(">I", png[pos + 8 + size:pos + 12 + size])[0] == zlib.crc32(kind + body)
        out.append((kind, body))
        pos += 12 + size
    return out


def values(m):
    return [m[k]["value"] for k in ("stale_build", "stale_copies", "old_sessions", "repeats")]


class MetricsTests(unittest.TestCase):
    def test_reads_only_flagged_numbers(self):
        m = share.metrics(full())
        self.assertEqual(values(m), [6 * GB, 12, 1284, 2])
        self.assertFalse(m["partial"])

    def test_zero_unknown_and_partial_stay_distinct(self):
        self.assertEqual(values(share.metrics(sample())), [0, 0, 0, 0])
        off = {"sessions": False, "agent_dirs": True, "worktrees": True, "projects": False}
        rep = sample(rec("stale_build", bytes=GB), complete=off, partial=True)
        rep["resources"] = {"available": False}
        m = share.metrics(rep)
        self.assertEqual(values(m), [GB, None, None, None])
        self.assertTrue(m["stale_build"]["partial"] and m["partial"])
        for change in ({"roots": []}, {"roots_symlinked": ["/r/link"]}):
            m = share.metrics(sample(**change))
            self.assertEqual(values(m), [None, None, 0, 0])
            self.assertTrue(m["partial"])
        self.assertTrue(share.metrics(sample(skipped=1))["partial"])

    def test_double_counted_scans_are_refused(self):
        tree = {"path": "/r/w/one"}
        for sweep in ({"roots": ["/r/a", "/r/b", "/r/A/deep"]},
                      {"worktrees": [tree, tree]},
                      {"worktrees": [tree], "linked_checkouts": [{"path": "/r/w/one/repo"}]}):
            with self.assertRaisesRegex(share.ShareError, "overlapping"):
                share.metrics(sample(**sweep))
        # Neighbors with a shared prefix, and a worktree kept inside a checkout, are separate.
        share.metrics(sample(roots=["/r/a", "/r/ab"], linked_checkouts=[{"path": "/r/a/p"}],
                             worktrees=[{"path": "/r/a/p/.claude/worktrees/w"}]))

    def test_malformed_reports_fail_closed(self):
        bad = [None, [], {}, "x", dict(full(), schema=2), dict(full(), schema=True), dict(full(), tool=EVIL)]
        for key in ("sweep", "recommendations", "resources"):
            for value in (None, EVIL, 7):
                bad.append(dict(full(), **{key: value}))
        for value in (-1, True, 1.5, "7", EVIL, None, float("nan"), float("inf"), 2 ** 63, [1]):
            bad.append(sample(rec("stale_build", bytes=value)))
            bad.append(sample(rec("old_sessions", files=value)))
            bad.append(sample(rec("cpu_hog", hits=value, samples=6)))
        bad += [sample(rec("cpu_hog", hits=5, samples=4)), sample(rec("cpu_hog", hits=7, samples=7)),
                sample(*[rec("cpu_hog", hits=3, samples=6)] * 11),
                sample(rec("stale_build", bytes=1), rec("stale_build", bytes=1)),
                sample("x"), sample({"category": ["x"]}), sample({"category": "old_sessions"}),
                sample(stale_days=0), sample(stale_days=EVIL), sample(skipped=EVIL), sample(partial="no"),
                sample(roots=[1]), sample(worktrees=[{}]), sample(complete={"sessions": True})]
        for report in bad:
            with self.subTest(report=repr(report)[:90]), self.assertRaises(share.ShareError) as caught:
                share.metrics(report)
            self.assertNotIn("PRIVATE", str(caught.exception))


class RenderTests(unittest.TestCase):
    def test_number_text_is_short_at_every_size(self):
        cases = {0: "<1MB", 100 * 1024 ** 2: "100MB", GB - 1: "1.0GB", 6 * GB: "6.0GB", 100 * GB - 1: "100GB",
                 1024 * GB - 1: "1.0TB", 5 * 1024 * GB: "5.0TB", share.MAX_BYTES: "999+TB"}
        for n, want in cases.items():
            self.assertEqual("".join(share.size_text(n)), want)
        self.assertEqual(share.count_text(99_999), "99,999")
        self.assertEqual(share.count_text(100_000), "99,999+")

    def test_png_is_1200_square_with_no_metadata(self):
        png = share.render(share.metrics(full()))
        parts = chunks(png)
        self.assertEqual([k for k, _ in parts], [b"IHDR", b"PLTE", b"IDAT", b"IEND"])
        self.assertEqual(struct.unpack(">II", parts[0][1][:8]), (1200, 1200))
        self.assertEqual(len(zlib.decompress(parts[2][1])), 1200 * 1201)
        self.assertEqual(png, share.render(share.metrics(full())))

    def test_hostile_text_cannot_change_the_picture(self):
        clean, dirty = full(), full()
        dirty.update(version=EVIL, generated_at=EVIL, notes=[EVIL])
        dirty["resources"].update(pressure=EVIL, cpu_hogs=[EVIL], top_cpu=[{"name": EVIL}])
        dirty["sweep"].update(roots=[EVIL], debris=[{"path": EVIL}], copies=EVIL)
        for r in dirty["recommendations"]:
            r.update(title=EVIL, evidence=EVIL, check=EVIL, severity=EVIL, locations=[{"path": EVIL}])
            r["metrics"][EVIL] = EVIL
        dirty["recommendations"].append({"category": EVIL, "metrics": EVIL})
        self.assertEqual(share.render(share.metrics(clean)), share.render(share.metrics(dirty)))

    def test_all_text_stays_inside_its_card(self):
        calls = []

        class Spy(pixel.Canvas):
            def text(self, x, y, text, font, color, scale=1):
                calls.append((x, x + pixel.text_width(text, font, scale), y, text))
                return super().text(x, y, text, font, color, scale)

        real, pixel.Canvas = pixel.Canvas, Spy
        try:
            for value in (None, 0, 1, 888, 88_888, 10 ** 12, 888 * GB, 888 * 1024 * GB, share.MAX_BYTES):
                item = {"value": value, "partial": True}
                m = dict.fromkeys(("stale_build", "stale_copies", "old_sessions", "repeats"), item)
                share.render(dict(m, days=999, partial=True))
        finally:
            pixel.Canvas = real
        for x, end, y, text in calls:
            limit = 300 - 18
            if 122 <= y < 260:
                limit = (18 if x < 150 else 152) + share.CARD_W - 5
            self.assertLessEqual(end, limit, text)
        self.assertIn("?", [c[3] for c in calls])


class ShareCliTests(HomeCase):
    def setUp(self):
        super().setUp()
        self.cwd = self.tmp / "work"
        self.cwd.mkdir()
        self.png = self.cwd / "slop-sweeper.png"

    def cli(self, *args):
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "PYTHONPATH": SRC}
        p = subprocess.run([sys.executable, "-m", "slop_sweeper", *args], env=env, cwd=self.cwd,
                           capture_output=True, text=True, timeout=120, check=False)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotIn(CANARY, p.stdout + p.stderr)
        return p

    def put_report(self, data):
        folder = state.ensure_private_dir(state.state_dir(self.home), base=self.home)
        (folder / "latest.json").write_text(data if isinstance(data, str) else json.dumps(data))

    def refused(self, message, *args):
        p = self.cli("share", *args)
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn(message, p.stderr)

    def test_real_scan_to_private_png(self):
        dev = self.build_fixture()
        before = self.snapshot()
        self.assertEqual(self.cli("scan", "--root", str(dev), "--no-resources", "--quiet").returncode, 0)
        p = self.cli("share")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(str(self.png), p.stdout)
        self.assertEqual(stat.S_IMODE(self.png.stat().st_mode), 0o600)
        latest = json.loads((state.state_dir(self.home) / "latest.json").read_text())
        m = share.metrics(latest)
        self.assertEqual(self.png.read_bytes(), share.render(m))
        self.assertTrue(m["partial"])  # the fixture has an unreadable folder
        self.assertGreater(m["stale_build"]["value"], 0)
        self.assertEqual(m["stale_copies"]["value"], 1)
        self.assertIsNone(m["repeats"]["value"])
        self.assertEqual(before, self.snapshot())

    def test_missing_or_broken_report_makes_no_file(self):
        self.refused("No report yet")
        for data in ("", "{", "[]", "[" * 200_000, '{"schema": ' + "9" * 5000 + "}",
                     dict(full(), sweep=EVIL)):
            self.put_report(data)
            self.refused("unexpected data")
        self.assertEqual(os.listdir(self.cwd), [])

    def test_linked_report_is_refused(self):
        self.put_report(full())
        latest = state.state_dir(self.home) / "latest.json"
        latest.rename(self.tmp / "elsewhere.json")
        latest.symlink_to(self.tmp / "elsewhere.json")
        self.refused("symlinked")
        self.assertEqual(os.listdir(self.cwd), [])

    def test_never_overwrites_or_follows_links(self):
        self.put_report(full())
        self.png.write_text("mine")
        self.refused("already exists")
        self.assertEqual(self.png.read_text(), "mine")

        target = self.tmp / "target.png"
        (self.cwd / "dangling.png").symlink_to(target)
        self.refused("already exists", "--output", "dangling.png")
        self.assertFalse(target.exists())

        real = self.tmp / "real"
        (real / "sub").mkdir(parents=True)
        (self.cwd / "door").symlink_to(real)
        self.refused("is a link", "--output", "door/a.png")
        self.refused("is a link", "--output", "door/sub/a.png")
        self.assertEqual(os.listdir(real / "sub"), [])

    def test_output_names(self):
        self.put_report(full())
        self.refused(".png", "--output", "report.txt")
        self.refused(".png", "--output", "")
        self.refused("cannot open", "--output", "missing/a.png")
        (self.cwd / "dir.png").mkdir()
        self.refused("already exists", "--output", "dir.png")
        (self.cwd / "sub").mkdir()
        p = self.cli("share", "--output", "sub/My Card.PNG")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((self.cwd / "sub" / "My Card.PNG").is_file())
        self.assertFalse(self.png.exists())

    def test_failed_write_leaves_nothing_behind(self):
        with self.assertRaises(TypeError):
            share.save(str(self.png), "not bytes")
        self.assertFalse(self.png.exists())


if __name__ == "__main__":
    unittest.main()
