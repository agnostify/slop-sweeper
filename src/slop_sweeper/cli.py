"""Command line: scan (default), report, share graphic, skill install, schedule."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import time
from pathlib import Path

from . import __version__, resources, scan, schedule, share, skill
from . import report as rpt
from .state import (
    LockBusy,
    ScanLock,
    StateError,
    ensure_private_dir,
    read_json,
    state_dir,
    symlink_in_path,
    write_json,
)

EXIT_OK, EXIT_ERR, EXIT_USAGE, EXIT_BUSY = 0, 1, 2, 3


def _home() -> Path:
    return Path.home()


def _roots(home: Path, given: list[str] | None) -> list[Path]:
    if given:
        return [Path(r).expanduser().absolute() for r in given]
    return [home / r for r in scan.DEFAULT_PROJECT_ROOTS]


def cmd_scan(a) -> int:
    home = _home()
    sd = ensure_private_dir(state_dir(home))
    try:
        with ScanLock(sd):
            cfg = scan.Config(home=home, roots=_roots(home, a.root), stale_days=a.stale_days,
                              max_seconds=a.max_seconds, exclude=[sd])
            now = time.time()
            facts = scan.run_sweep(cfg, now=now)
            res = {"available": False} if a.no_resources else resources.sample()
            history = rpt.trim_history(read_json(sd / "history.json", []) or [], now)
            report = rpt.build(facts, res, history, now=now)
            latest = sd / "latest.json"
            write_json(latest, report)
            history.append(rpt.summarize(facts, res, now))
            write_json(sd / "history.json", history)
    except LockBusy:
        print("Another slop-sweeper scan is already running; skipped this one.", file=sys.stderr)
        return EXIT_OK if a.scheduled else EXIT_BUSY
    if a.json:
        print(json.dumps(report, indent=1, sort_keys=True))
    elif not a.quiet:
        sys.stdout.write(rpt.render_text(report, str(latest)))
    return EXIT_OK


def cmd_report(a) -> int:
    sd = state_dir(_home())
    latest = sd / "latest.json"
    report = read_json(latest) if not symlink_in_path(sd, _home()) and sd.is_dir() else None
    if not isinstance(report, dict) or report.get("tool") != "slop-sweeper":
        print("No report yet. Run: slop-sweeper scan", file=sys.stderr)
        return EXIT_ERR
    if a.agent:
        sys.stdout.write(rpt.render_agent(report))
    elif a.json:
        print(json.dumps(report, indent=1, sort_keys=True))
    else:
        sys.stdout.write(rpt.render_text(report, str(latest)))
    return EXIT_OK


def cmd_share(a) -> int:
    sd = state_dir(_home())
    latest = sd / "latest.json"
    if symlink_in_path(sd, _home()) or not os.path.lexists(latest):
        print("No report yet. Run: slop-sweeper scan", file=sys.stderr)
        return EXIT_ERR
    try:
        report = read_json(latest)
    except RecursionError:
        report = None
    path = share.save(a.output, share.render(share.metrics(report)))
    print(f"Saved {path}\nFixed labels and totals only. Nothing was uploaded. Check it before you share it.")
    return EXIT_OK


def cmd_skill(a) -> int:
    if a.action == "show":
        sys.stdout.write(skill.bundled().decode())
        return EXIT_OK
    if not a.target:
        print("Say which agent: slop-sweeper skill install claude (or codex)", file=sys.stderr)
        return EXIT_USAGE
    print(skill.install(_home(), a.target))
    return EXIT_OK


def cmd_schedule(a) -> int:
    if sys.platform != "darwin":
        print("Scheduling uses launchd and only works on macOS.", file=sys.stderr)
        return EXIT_ERR
    s = schedule.Scheduler(_home())
    spec = a.spec.lower()
    if spec == "status":
        st = s.status()
        if not st["installed"] and not st["loaded"]:
            print("No schedule set. Scans run only when you start them.")
        elif not st["installed"]:
            print("A job with this name is loaded without a schedule file. Check launchd before changing it.")
        elif not st["ours"]:
            print(f"A file not made by slop-sweeper is at {st['plist']}; leaving it alone.")
        else:
            print(f"Schedule: {st['schedule'] or 'unknown'}; launchd job {'loaded' if st['loaded'] else 'NOT loaded'}")
            print("Runs:", shlex.join(st["arguments"]))
            print(f"Job file: {st['plist']}")
        sd = state_dir(_home())
        latest = read_json(sd / "latest.json") if not symlink_in_path(sd, _home()) and sd.is_dir() else None
        if isinstance(latest, dict) and latest.get("generated_at"):
            print(f"Last sweep: {latest['generated_at']}")
        return EXIT_OK
    if spec == "off":
        print(s.remove())
        return EXIT_OK
    parsed = schedule.parse_spec(spec, a.at)
    roots = [str(p) for p in _roots(_home(), a.root)] if a.root else []
    when = s.install(parsed, schedule.installed_entry_point(), roots)
    print(f"Scheduled: {when}. Same read-only sweep; results via 'slop-sweeper report'. "
          "Turn off with: slop-sweeper schedule off")
    return EXIT_OK


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="slop-sweeper",
        description="Read-only sweep for AI agent clutter, old build output and repeat resource hogs. "
                    "It leaves scanned files and running apps alone.")
    p.add_argument("--version", action="version", version=f"slop-sweeper {__version__}")
    sub = p.add_subparsers(dest="command")

    sc = sub.add_parser("scan", help="sweep now and show ranked recommendations (default)")
    sc.add_argument("--root", action="append", metavar="PATH",
                    help="project folder to sweep instead of ~/Developer and ~/Projects (repeatable)")
    sc.add_argument("--json", action="store_true", help="print the full report as JSON")
    sc.add_argument("--quiet", action="store_true", help="print nothing; just save the report")
    sc.add_argument("--stale-days", type=int, default=30, metavar="N",
                    help="days without changes before something counts as old (default 30)")
    sc.add_argument("--max-seconds", type=float, default=120.0, metavar="S", help=argparse.SUPPRESS)
    sc.add_argument("--no-resources", action="store_true", help="skip the CPU and memory sample")
    sc.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)
    sc.set_defaults(func=cmd_scan)

    rp = sub.add_parser("report", help="show the last saved report")
    g = rp.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true", help="full report as JSON")
    g.add_argument("--agent", action="store_true", help="path-free summary safe to give an AI agent")
    rp.set_defaults(func=cmd_report)

    im = sub.add_parser("share", help="save the last report's totals as a PNG on this Mac (no paths or names)")
    im.add_argument("--output", metavar="PATH",
                    help=f"new .png file to create (default {share.DEFAULT_NAME} in this folder; never overwrites)")
    im.set_defaults(func=cmd_share)

    sk = sub.add_parser("skill", help="install the bundled agent skill (never overwrites)")
    sk.add_argument("action", choices=["install", "show"])
    sk.add_argument("target", nargs="?", choices=sorted(skill.TARGETS))
    sk.set_defaults(func=cmd_skill)

    sh = sub.add_parser("schedule", help="run the sweep on a schedule with launchd: "
                                         "daily, hourly, 30m, 6h, status, off")
    sh.add_argument("spec", metavar="daily|hourly|30m|6h|status|off")
    sh.add_argument("--at", metavar="HH:MM", help="time of day for daily (default 09:30)")
    sh.add_argument("--root", action="append", metavar="PATH", help="project folder for scheduled sweeps")
    sh.set_defaults(func=cmd_schedule)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version")):
        argv.insert(0, "scan")
    a = parser().parse_args(argv)
    if getattr(a, "stale_days", 30) < 1:
        print("--stale-days must be at least 1", file=sys.stderr)
        return EXIT_USAGE
    try:
        return a.func(a)
    except (schedule.ScheduleError, share.ShareError, skill.SkillError, StateError, OSError) as e:
        print(f"slop-sweeper: {e}", file=sys.stderr)
        return EXIT_ERR
    except KeyboardInterrupt:
        return 130
