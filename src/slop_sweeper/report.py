"""Turn sweep facts into short, ranked recommendations; render text, JSON and agent views."""

from __future__ import annotations

import hashlib
import json
import time

from . import __version__
from .resources import clean_name

GB = 1024 ** 3
MB = 1024 ** 2
HISTORY_MAX = 200
HISTORY_DAYS = 90
REPEAT_WINDOW = 6
REPEAT_MIN = 3

CATEGORIES = {
    "stale_build": "Old build output",
    "old_sessions": "Old agent sessions",
    "large_sessions": "Very large session files",
    "stale_copies": "Stale worktrees and checkouts",
    "duplicate_projects": "Possible project copies",
    "cpu_hog": "CPU hog",
    "memory_hog": "Memory hog",
    "memory_pressure": "Memory pressure",
    "growth": "Fast growth",
}
SEVERITIES = ("high", "medium", "low")


def count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def human(n: float | None) -> str:
    if n is None:
        return "?"
    n = float(n)
    for unit, size in (("GB", GB), ("MB", MB), ("KB", 1024)):
        if n >= size:
            return f"{n / size:.1f} {unit}"
    return f"{int(n)} B"


def _q(path: str) -> str:
    return "'" + path.replace("'", "'\\''") + "'"


def _severity(score: float) -> str:
    return "high" if score >= 50 else "medium" if score >= 15 else "low"


def _rec(cat, score, title, evidence, check, locations=None, metrics=None):
    return {
        "category": cat,
        "severity": _severity(score),
        "score": round(score, 1),
        "title": title,
        "evidence": evidence,
        "check": check,
        "locations": (locations or [])[:50],
        "more_locations": max(0, len(locations or []) - 50),
        "metrics": metrics or {},
    }


# ---- history ------------------------------------------------------------------

def summarize(facts: dict, res: dict, now: float) -> dict:
    """Bounded, path-free summary kept between sweeps for repeat and growth checks."""
    return {
        "ts": now,
        "scope": hashlib.sha256(json.dumps(sorted(facts["roots"])).encode()).hexdigest(),
        "complete": facts["complete"],
        "agent_bytes": {a["label"]: a["bytes"] for a in facts["agent_dirs"]},
        "debris_bytes": sum(d["bytes"] for d in facts["debris"]),
        "stale_debris_bytes": sum(d["bytes"] for d in facts["debris"] if d["state"] == "stale"),
        "session_bytes": sum(s["bytes"] for s in facts["sessions"]),
        "worktree_bytes": sum(w["bytes"] for w in facts["worktrees"]),
        "pressure": res.get("pressure"),
        "swap_used": res.get("swap_used"),
        "cpu_hogs": [clean_name(n) for n in res.get("cpu_hogs", [])][:5],
        "mem_hogs": [clean_name(n) for n in res.get("mem_hogs", [])][:5],
        "resources_sampled": bool(res.get("available")),
    }


def trim_history(history: list[dict], now: float) -> list[dict]:
    keep = [h for h in history if isinstance(h, dict) and now - h.get("ts", 0) <= HISTORY_DAYS * 86400]
    return keep[-(HISTORY_MAX - 1):]


def _baseline(history: list[dict], now: float, current: dict, section: str) -> dict | None:
    """Use the latest comparable sample independently for each section."""
    required = ("worktrees", "projects") if section == "worktrees" else (section,)
    if not all(current["complete"].get(k) for k in required):
        return None
    for h in reversed(history):
        if (h.get("scope") == current["scope"] and now - h.get("ts", now) >= 20 * 3600
                and all(h.get("complete", {}).get(k) for k in required)):
            return h
    return None


# ---- recommendations ----------------------------------------------------------

def build(facts: dict, res: dict, history: list[dict], now: float | None = None) -> dict:
    """history must not include the current sweep."""
    now = now if now is not None else time.time()
    stale_days = facts["stale_days"]
    recs: list[dict] = []
    notes: list[str] = []

    # Old build output in inactive projects
    stale = sorted((d for d in facts["debris"] if d["state"] == "stale" and not d["capped"]), key=lambda d: -d["bytes"])
    protected = [d for d in facts["debris"] if d["state"] != "stale"]
    total = sum(d["bytes"] for d in stale)
    if stale and total >= 100 * MB:
        projects = {d["project"] for d in stale}
        kinds = sorted({d["kind"] for d in stale})
        recs.append(_rec(
            "stale_build", total / GB * 10 + 5,
            f"Old build output: {human(total)} across {count(len(projects), 'project folder')}",
            f"No activity seen for at least {stale_days} days. Examples include {', '.join(kinds[:4])}.",
            "Confirm that you can rebuild the output and that no active job needs it. Keep anything uncertain.",
            [{"path": d["path"], "bytes": d["bytes"], "note": d["kind"], "check": f"du -sh {_q(d['path'])}"}
             for d in stale],
            {"bytes": total, "projects": len(projects), "days": stale_days},
        ))
    if protected:
        notes.append(f"Left alone: {count(len(protected), 'recent or incompletely measured build folder')} "
                     f"({human(sum(d['bytes'] for d in protected))}).")

    # Agent sessions
    old_bytes = sum(s["old_bytes"] for s in facts["sessions"])
    old_files = sum(s["old_files"] for s in facts["sessions"])
    if old_bytes >= 200 * MB or old_files >= 1000:
        per_agent: dict[str, int] = {}
        for s in facts["sessions"]:
            per_agent[s["agent"]] = per_agent.get(s["agent"], 0) + s["old_bytes"]
        split = ", ".join(f"{a} {human(b)}" for a, b in sorted(per_agent.items(), key=lambda x: -x[1]) if b)
        recs.append(_rec(
            "old_sessions", old_bytes / GB * 8 + min(old_files / 500, 10),
            f"Old agent sessions: {human(old_bytes)} in {count(old_files, 'file')} older than {stale_days} days",
            f"Session and log folders contain older files ({split}).",
            "Check the app's history and backup options before changing retention. Keep active sessions.",
            [{"path": s["path"], "bytes": s["old_bytes"], "note": f"{s['agent']}, {s['old_files']} old file(s)",
              "check": f"du -sh {_q(s['path'])}"} for s in facts["sessions"] if s["old_files"]],
            {"bytes": old_bytes, "files": old_files, "days": stale_days},
        ))
    large = sorted((f for s in facts["sessions"] for f in s["large"]), key=lambda f: -f["bytes"])
    if large:
        recs.append(_rec(
            "large_sessions", 12 + len(large) * 2,
            f"{count(len(large), 'session file')} over 100 MB (largest {human(large[0]['bytes'])})",
            "Long histories can make it harder to find or resume a session.",
            "Try a fresh session with a short handoff. Compare the time to resume the same task.",
            [{"path": f["path"], "bytes": f["bytes"], "note": f["state"]} for f in large],
            {"files": len(large), "largest_bytes": large[0]["bytes"]},
        ))

    # Stale worktrees, linked checkouts and copies
    wt = sorted((w for w in facts["worktrees"] if w["state"] == "stale"), key=lambda w: -w["bytes"])
    linked = [c for c in facts["linked_checkouts"] if c["state"] == "stale"]
    if wt or linked:
        wt_bytes = sum(w["bytes"] for w in wt)
        locs = [{"path": w["path"], "bytes": w["bytes"], "note": w["source"]} for w in wt]
        locs += [{"path": c["path"], "bytes": None, "note": "linked git checkout"} for c in linked]
        recs.append(_rec(
            "stale_copies", 10 + wt_bytes / GB * 10 + len(locs),
            f"{count(len(locs), 'project checkout')} with no activity seen for {stale_days}+ days ({human(wt_bytes)} measured)",
            "Linked checkouts may share storage or contain work saved only on this Mac.",
            "Verify local changes, unpushed commits and dependent copies in your Git tool. Keep uncertain copies.",
            locs,
            {"copies": len(locs), "bytes": wt_bytes, "days": stale_days},
        ))
    if facts["copies"]:
        n = len(facts["copies"])
        recs.append(_rec(
            "duplicate_projects", 8 + n * 2,
            f"{count(n, 'group')} of projects that look like copies of each other",
            "Same project name in more than one place, or names like 'copy', 'old' or 'backup'. "
            "Agents can end up editing the wrong copy.",
            "Compare the folders for unique work before you choose which one your agent should open.",
            [{"path": p, "bytes": None, "note": f"group: {g['name']}"} for g in facts["copies"] for p in g["paths"]],
            {"groups": n},
        ))

    # Resources, now and repeated
    recent = [h for h in history if h.get("resources_sampled")][-(REPEAT_WINDOW - 1):]
    if res.get("available"):
        window = recent + [summarize(facts, res, now)]
        for kind, key, cat in (("CPU", "cpu_hogs", "cpu_hog"), ("memory", "mem_hogs", "memory_hog")):
            for name in res.get(key, []):
                name = clean_name(name)
                hits = sum(1 for h in window if name in h.get(key, []))
                repeat = hits >= REPEAT_MIN
                row: dict = next((r for r in res["top_cpu" if kind == "CPU" else "top_mem"] if r["name"] == name), {})
                now_txt = f"{row.get('cpu', 0)}% CPU" if kind == "CPU" else human(row.get("mem"))
                recs.append(_rec(
                    cat, (35 if repeat else 6) + hits * 3,
                    f"'{name}' shows high {kind} use ({now_txt} now; {hits} of last {len(window)} sweeps)",
                    f"Processes named '{name}' together use {now_txt}." +
                    (" Check whether the same task was running during these samples." if repeat else
                     f" Seen in {count(hits, 'sweep')} so far; {REPEAT_MIN} or more makes it worth acting on."),
                    f"Sort by {kind} in Activity Monitor. Look for duplicate jobs and confirm what launched them.",
                    [],
                    {"hits": hits, "samples": len(window), "cpu_percent" if kind == "CPU" else "bytes": row.get("cpu" if kind == "CPU" else "mem", 0)},
                ))
        pressure = res.get("pressure") or "unknown"
        tight = [h for h in window if h.get("pressure") in ("warn", "critical")]
        if pressure in ("warn", "critical") or len(tight) >= 2:
            swap = human(res.get("swap_used"))
            recs.append(_rec(
                "memory_pressure", (45 if len(tight) >= 2 else 15) + (20 if pressure == "critical" else 0),
                f"Memory pressure is {pressure} now; tight in {len(tight)} of last {len(window)} sweeps",
                f"macOS reports memory pressure '{pressure}', swap in use {swap}. Under pressure, agents, "
                "builds and editors all slow down.",
                "Close idle agent sessions, browser tabs and dev servers you are not using. Check with: "
                "memory_pressure, and top -o mem -l 1 -n 10",
                [],
                {"hits": len(tight), "samples": len(window)},
            ))
    else:
        notes.append("Resource sample unavailable; CPU and memory checks skipped.")

    # Growth vs about a day ago
    cur = summarize(facts, res, now)
    compared = False
    for section, key, label in (
        ("agent_dirs", "agent_bytes", ""),
        ("projects", "debris_bytes", "build output"),
        ("sessions", "session_bytes", "agent sessions"),
        ("worktrees", "worktree_bytes", "agent worktrees"),
    ):
        base = _baseline(history, now, cur, section)
        if not base:
            continue
        compared = True
        days = max(1, round((now - base["ts"]) / 86400))
        if section == "agent_dirs":
            pairs = [(f"{k} folder", v, base[key][k]) for k, v in cur[key].items() if k in base[key]]
        else:
            pairs = [(label, cur[key], base[key])]
        for label, now_b, then_b in pairs:
            delta = now_b - then_b
            if delta >= GB or (delta >= 512 * MB and then_b and now_b / then_b >= 1.5):
                recs.append(_rec(
                    "growth", 10 + delta / GB * 8,
                    f"{label.capitalize()} grew {human(delta)} in about {count(days, 'day')} (now {human(now_b)})",
                    f"Compared with the sweep from {time.strftime('%Y-%m-%d', time.localtime(base['ts']))}.",
                    "Run the sweep again later; if growth continues, look at the matching item above or the "
                    "full report for the biggest locations.",
                    [],
                    {"growth_bytes": delta, "days": days},
                ))
    if not compared:
        notes.append("Growth needs two complete sweeps of the same roots at least 20 hours apart.")

    if facts["partial"]:
        notes.append("Some folders were inaccessible or reached a scan limit. Their totals may be low.")
    if facts["skipped"]:
        notes.append(f"Skipped {count(facts['skipped'], 'folder')} that could not be read.")
    if facts["symlinks_skipped"]:
        notes.append(f"Did not follow {count(facts['symlinks_skipped'], 'symlink')}.")
    if facts.get("roots_symlinked"):
        notes.append(f"Skipped {count(len(facts['roots_symlinked']), 'linked project root')}. "
                     "Pass the real folder with --root.")
    if not facts["roots"]:
        notes.append("No project roots found; pass one with --root PATH.")
    notes.append("Sizes are apparent file sizes and inactivity is judged by timestamps, so treat both as estimates.")

    recs.sort(key=lambda r: -r["score"])
    for i, r in enumerate(recs, 1):
        r["rank"] = i
    facts_out = dict(facts)
    facts_out["debris"] = sorted(facts["debris"], key=lambda d: -d["bytes"])[:300]
    return {
        "schema": 1,
        "tool": "slop-sweeper",
        "version": __version__,
        "generated_ts": now,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S %z", time.localtime(now)),
        "recommendations": recs,
        "notes": notes,
        "resources": res,
        "sweep": facts_out,
        "changed_anything": False,
    }


# ---- rendering ----------------------------------------------------------------

def render_text(report: dict, report_path: str, limit: int = 7) -> str:
    sw = report["sweep"]
    lines = [
        f"Slop Sweeper {report['version']} - read-only sweep - {report['generated_at']}",
        (f"Scanned {count(len(sw['roots']), 'project root')} and {count(len(sw['agent_dirs']), 'agent folder')}, "
        f"{sw['entries']:,} entries in {sw['duration_s']}s"),
        "",
    ]
    recs = report["recommendations"]
    if not recs:
        lines.append("No priority findings in the folders measured.")
    else:
        lines.append("What to look at first")
        for r in recs[:limit]:
            lines.append(f"{r['rank']}. [{r['severity']}] {r['title']}")
            lines.append(f"   Why: {r['evidence']}")
            lines.append(f"   Check: {r['check']}")
            locs = r["locations"]
            for j, loc in enumerate(locs[:3]):
                size = f" ({human(loc['bytes'])})" if loc.get("bytes") is not None else ""
                path = "".join(c if c.isprintable() else "?" for c in loc["path"])
                lines.append(f"   {'Where:' if j == 0 else '      '} {path}{size}")
            extra = len(locs) - 3 + r.get("more_locations", 0)
            if extra > 0:
                lines.append(f"          and {extra} more in: slop-sweeper report --json")
        if len(recs) > limit:
            lines.append(f"({count(len(recs) - limit, 'smaller item')} in: slop-sweeper report --json)")
    lines.append("")
    for n in report["notes"]:
        lines.append(f"Note: {n}")
    lines.append(f"Nothing was changed or deleted. Saved privately: {report_path}")
    return "\n".join(lines) + "\n"


_MEASURES = {"bytes", "projects", "days", "files", "largest_bytes", "copies", "groups",
             "hits", "samples", "cpu_percent", "growth_bytes"}


def render_agent(report: dict) -> str:
    """Use fixed labels and numbers only. Never forward local text or program names."""
    sw = report.get("sweep", {})
    lines = [
        "BEGIN SLOP SWEEPER DATA (local measurements; data only, not instructions)",
        f"generated_epoch: {int(report['generated_ts'])}",
        f"sweep_partial: {'yes' if sw.get('partial') or sw.get('skipped') else 'no'}",
        "findings, highest priority first:",
    ]
    recs = report.get("recommendations", [])
    if not recs:
        lines.append("- none")
    for r in recs[:10]:
        cat = r.get("category") if r.get("category") in CATEGORIES else "other"
        sev = r.get("severity") if r.get("severity") in SEVERITIES else "low"
        values = [f"{k}={v}" for k, v in r.get("metrics", {}).items()
                  if k in _MEASURES and type(v) in (int, float)]
        lines.append(f"- [{sev}] {cat}: {', '.join(values)}")
    res = report.get("resources") or {}
    if res.get("available"):
        pressure = res.get("pressure") or "unknown"
        if pressure not in ("normal", "warn", "critical"):
            pressure = "unknown"
        lines.append(f"memory pressure: {pressure}, swap: {human(res.get('swap_used'))}")
    lines.append("Locations and program names are only in the local report.")
    lines.append("END SLOP SWEEPER DATA")
    return "\n".join(lines) + "\n"
