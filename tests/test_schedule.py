import os
import plistlib
import unittest

from helpers import HomeCase

from slop_sweeper import schedule

ENTRY = "/opt/tools/slop-sweeper/bin/slop-sweeper"


class FakeLaunchctl:
    """Stands in for /bin/launchctl; never touches the real launchd."""

    def __init__(self, fail_bootstrap=0, print_out="state = waiting"):
        self.loaded = False
        self.print_out = print_out
        self.calls = []
        self.fail_bootstrap = fail_bootstrap

    def __call__(self, cmd):
        assert cmd[0] == schedule.LAUNCHCTL
        self.calls.append(cmd[1])
        if cmd[1] == "print":
            return (0, self.print_out) if self.loaded else (113, "not found")
        if cmd[1] == "bootout":
            self.loaded = False
            return 0, ""
        if cmd[1] == "bootstrap":
            if self.fail_bootstrap:
                self.fail_bootstrap -= 1
                return 5, "Bootstrap failed: 5: Input/output error"
            self.loaded = True
            return 0, ""
        return 1, "unexpected"


class ScheduleTests(HomeCase):
    def make(self, **kw):
        self.lc = FakeLaunchctl(**kw)
        return schedule.Scheduler(self.home, run=self.lc, uid=501, sleep=lambda s: None)

    def test_parse_specs(self):
        self.assertEqual(schedule.parse_spec("daily"), {"kind": "daily", "hour": 9, "minute": 30})
        self.assertEqual(schedule.parse_spec("daily", "18:05")["hour"], 18)
        self.assertEqual(schedule.parse_spec("hourly")["seconds"], 3600)
        self.assertEqual(schedule.parse_spec("30m")["seconds"], 1800)
        self.assertEqual(schedule.parse_spec("6h")["seconds"], 21600)
        for bad in ("5m", "0h", "200h", "weekly", "10s", "-1h"):
            with self.assertRaises(schedule.ScheduleError):
                schedule.parse_spec(bad)
        with self.assertRaises(schedule.ScheduleError):
            schedule.parse_spec("daily", "25:00")
        with self.assertRaises(schedule.ScheduleError):
            schedule.parse_spec("hourly", "09:00")

    def test_daily_uses_calendar_and_absolute_entry(self):
        s = self.make()
        self.assertEqual(s.install(schedule.parse_spec("daily"), ENTRY, []), "daily at 09:30")
        data = plistlib.loads(s.path.read_bytes())
        self.assertEqual(data["Label"], schedule.LABEL)
        self.assertEqual(data["ProgramArguments"], [ENTRY, "scan", "--quiet", "--scheduled"])
        self.assertEqual(data["StartCalendarInterval"], {"Hour": 9, "Minute": 30})
        self.assertNotIn("StartInterval", data)
        self.assertFalse(data["RunAtLoad"])
        self.assertTrue(s.loaded())
        st = s.status()
        self.assertEqual((st["schedule"], st["program"], st["ours"]), ("daily at 09:30", ENTRY, True))

    def test_reschedule_replaces_our_job_only(self):
        s = self.make()
        s.install(schedule.parse_spec("daily"), ENTRY, [])
        s.install(schedule.parse_spec("30m"), ENTRY, ["/tmp/p"])
        data = plistlib.loads(s.path.read_bytes())
        self.assertEqual(data["StartInterval"], 1800)
        self.assertEqual(data["ProgramArguments"][-2:], ["--root", "/tmp/p"])
        self.assertIn("bootout", self.lc.calls)
        self.assertEqual(s.status()["schedule"], "every 30m")
        self.assertEqual(s.status()["arguments"][-2:], ["--root", "/tmp/p"])

    def test_foreign_plist_refused_and_untouched(self):
        s = self.make()
        s.path.parent.mkdir(parents=True)
        foreign = plistlib.dumps({"Label": schedule.LABEL, "ProgramArguments": ["/bin/sh", "-c", "x"]})
        s.path.write_bytes(foreign)
        with self.assertRaises(schedule.ScheduleError):
            s.install(schedule.parse_spec("hourly"), ENTRY, [])
        with self.assertRaises(schedule.ScheduleError):
            s.remove()
        self.assertEqual(s.path.read_bytes(), foreign)
        self.assertNotIn("bootstrap", self.lc.calls)
        self.assertNotIn("bootout", self.lc.calls)

    def test_bootstrap_retry_then_rollback(self):
        s = self.make(fail_bootstrap=1)
        s.install(schedule.parse_spec("hourly"), ENTRY, [])  # one transient failure, retried
        self.assertTrue(s.loaded())
        prev = s.path.read_bytes()
        self.lc.fail_bootstrap = 2
        with self.assertRaises(schedule.ScheduleError):
            s.install(schedule.parse_spec("6h"), ENTRY, [])
        self.assertEqual(s.path.read_bytes(), prev)  # previous job restored
        self.assertTrue(s.loaded())

    def test_failed_first_install_leaves_nothing(self):
        s = self.make(fail_bootstrap=2)
        with self.assertRaises(schedule.ScheduleError):
            s.install(schedule.parse_spec("daily"), ENTRY, [])
        self.assertFalse(s.path.exists())

    def test_off_and_status(self):
        s = self.make()
        self.assertEqual(s.remove(), "No schedule was set.")
        s.install(schedule.parse_spec("hourly"), ENTRY, [])
        self.assertIn("removed", s.remove())
        self.assertFalse(s.path.exists())
        self.assertFalse(s.loaded())
        self.assertFalse(s.status()["installed"])

    def test_symlinked_plist_refused(self):
        s = self.make()
        s.path.parent.mkdir(parents=True)
        target = self.tmp / "t.plist"
        target.write_bytes(b"x")
        s.path.symlink_to(target)
        with self.assertRaises(schedule.ScheduleError):
            s.install(schedule.parse_spec("daily"), ENTRY, [])
        self.assertEqual(target.read_bytes(), b"x")

    def test_plist_private_and_home_pinned(self):
        s = self.make()
        s.install(schedule.parse_spec("6h"), ENTRY, [])
        self.assertEqual(os.stat(s.path).st_mode & 0o777, 0o600)
        data = plistlib.loads(s.path.read_bytes())
        self.assertEqual(data["EnvironmentVariables"]["HOME"], str(self.home))

    def test_foreign_live_label_without_file_refused(self):
        s = self.make()
        self.lc.loaded = True
        self.lc.print_out = "program = /usr/local/bin/something-else"
        with self.assertRaises(schedule.ScheduleError):
            s.install(schedule.parse_spec("daily"), ENTRY, [])
        with self.assertRaises(schedule.ScheduleError):
            s.remove()
        self.assertNotIn("bootout", self.lc.calls)
        self.assertFalse(s.path.exists())

    def test_own_orphan_job_can_be_replaced(self):
        s = self.make()
        self.lc.loaded = True
        self.lc.print_out = f"arguments = {{\n {ENTRY}\n scan\n --quiet\n --scheduled\n}}"
        s.install(schedule.parse_spec("daily"), ENTRY, [])
        self.assertIn("bootout", self.lc.calls)
        self.assertTrue(s.path.exists())

    def test_symlinked_launchagents_refused(self):
        s = self.make()
        target = self.tmp / "agents"
        target.mkdir()
        (self.home / "Library").mkdir()
        os.symlink(target, self.home / "Library" / "LaunchAgents")
        with self.assertRaises(schedule.ScheduleError):
            s.install(schedule.parse_spec("daily"), ENTRY, [])
        self.assertEqual(list(target.iterdir()), [])

    def test_relative_entry_refused(self):
        with self.assertRaises(schedule.ScheduleError):
            self.make().install(schedule.parse_spec("daily"), "slop-sweeper", [])


class EntryPointTests(HomeCase):
    def venv(self, where):
        bin_dir = where / "bin"
        bin_dir.mkdir(parents=True)
        script = bin_dir / "slop-sweeper"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
        return str(bin_dir / "python"), str(where)

    def test_accepts_own_venv_script_only(self):
        exe, prefix = self.venv(self.tmp / "tools" / "slop-sweeper")
        got = schedule.installed_entry_point(exe, prefix, "/usr")
        self.assertEqual(got, str(self.tmp / "tools" / "slop-sweeper" / "bin" / "slop-sweeper"))

    def test_rejects_non_venv_missing_and_uvx(self):
        exe, prefix = self.venv(self.tmp / "tools" / "slop-sweeper")
        with self.assertRaises(schedule.ScheduleError):
            schedule.installed_entry_point(exe, prefix, prefix)  # not a venv
        with self.assertRaises(schedule.ScheduleError):
            schedule.installed_entry_point(str(self.tmp / "nope" / "bin" / "python"),
                                           str(self.tmp / "nope"), "/usr")
        exe, prefix = self.venv(self.tmp / ".cache" / "uv" / "archive-v0" / "x")
        with self.assertRaises(schedule.ScheduleError):
            schedule.installed_entry_point(exe, prefix, "/usr")


if __name__ == "__main__":
    unittest.main()
