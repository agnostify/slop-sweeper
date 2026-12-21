"""One-shot resource sample: memory pressure, swap, load and top processes by name.

Only process names are collected (ps "comm", reduced to the basename). Never
arguments, environments or open files.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Callable, Dict, List, Optional

PS = "/bin/ps"
SYSCTL = "/usr/sbin/sysctl"

Runner = Callable[[List[str]], Optional[str]]

PRESSURE_LEVELS = {1: "normal", 2: "warn", 4: "critical"}
CPU_HOG_PCT = 50.0
MEM_HOG_FRACTION = 0.10
MEM_HOG_MIN_BYTES = 1536 * 1024 * 1024
_NAME_OK = re.compile(r"[^A-Za-z0-9._+\- ]")


def default_runner(cmd: List[str]) -> Optional[str]:
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=15, check=False,
            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def clean_name(raw: str) -> str:
    name = os.path.basename(raw.strip()) or "unknown"
    name = _NAME_OK.sub("", name).strip()[:32]
    return name or "unknown"


def _sysctl(run: Runner, key: str) -> Optional[str]:
    out = run([SYSCTL, "-n", key])
    return out.strip() if out else None


def _parse_swap_used(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    m = re.search(r"used\s*=\s*([\d.]+)([KMG])", text)
    if not m:
        return None
    mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2)]
    return int(float(m.group(1)) * mult)


def _parse_load(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    m = re.search(r"[\d.]+", text)
    return float(m.group(0)) if m else None


def _int(text: Optional[str]) -> Optional[int]:
    try:
        return int(text) if text else None
    except ValueError:
        return None


def sample(run: Runner = default_runner) -> Dict:
    mem_total = _int(_sysctl(run, "hw.memsize"))
    level = _int(_sysctl(run, "kern.memorystatus_vm_pressure_level"))
    result: Dict = {
        "available": False,
        "memory_total": mem_total,
        "pressure": PRESSURE_LEVELS.get(level or 0),
        "swap_used": _parse_swap_used(_sysctl(run, "vm.swapusage")),
        "load_1m": _parse_load(_sysctl(run, "vm.loadavg")),
        "cpu_count": _int(_sysctl(run, "hw.ncpu")),
        "top_cpu": [],
        "top_mem": [],
        "cpu_hogs": [],
        "mem_hogs": [],
    }
    out = run([PS, "-axo", "pid=,pcpu=,rss=,comm="])
    if not out:
        return result
    agg: Dict[str, Dict] = {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or parts[0] == str(os.getpid()):
            continue
        try:
            cpu, rss_kb = float(parts[1]), int(parts[2])
        except ValueError:
            continue
        name = clean_name(parts[3])
        slot = agg.setdefault(name, {"name": name, "cpu": 0.0, "mem": 0, "count": 0})
        slot["cpu"] += cpu
        slot["mem"] += rss_kb * 1024
        slot["count"] += 1
    rows = list(agg.values())
    for r in rows:
        r["cpu"] = round(r["cpu"], 1)
    result["available"] = True
    result["top_cpu"] = sorted(rows, key=lambda r: -r["cpu"])[:5]
    result["top_mem"] = sorted(rows, key=lambda r: -r["mem"])[:5]
    mem_limit = MEM_HOG_MIN_BYTES
    if mem_total:
        mem_limit = max(mem_limit, int(mem_total * MEM_HOG_FRACTION))
    result["cpu_hogs"] = [r["name"] for r in result["top_cpu"] if r["cpu"] >= CPU_HOG_PCT]
    result["mem_hogs"] = [r["name"] for r in result["top_mem"] if r["mem"] >= mem_limit]
    return result
