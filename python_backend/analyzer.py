import time
from typing import Dict, List, Any, Optional


class AlertStateTracker:
    """Tracks EWMA baseline and sustained threshold durations to eliminate single-sample false alarms."""

    def __init__(self, alpha: float = 0.35):
        self.alpha = alpha
        self.cpu_ewma: Optional[float] = None
        self.ram_ewma: Optional[float] = None
        self.cpu_high_since: Optional[float] = None
        self.ram_high_since: Optional[float] = None

    def update(self, cpu_pct: float, ram_pct: float, now: float) -> Dict[str, Any]:
        self.cpu_ewma = cpu_pct if self.cpu_ewma is None else (self.alpha * cpu_pct + (1 - self.alpha) * self.cpu_ewma)
        self.ram_ewma = ram_pct if self.ram_ewma is None else (self.alpha * ram_pct + (1 - self.alpha) * self.ram_ewma)

        if self.cpu_ewma >= 75.0:
            if self.cpu_high_since is None:
                self.cpu_high_since = now
        else:
            self.cpu_high_since = None

        if self.ram_ewma >= 80.0:
            if self.ram_high_since is None:
                self.ram_high_since = now
        else:
            self.ram_high_since = None

        return {
            "cpu_ewma": round(self.cpu_ewma, 2),
            "ram_ewma": round(self.ram_ewma, 2),
            "cpu_sustained_sec": round(now - self.cpu_high_since, 1) if self.cpu_high_since else 0.0,
            "ram_sustained_sec": round(now - self.ram_high_since, 1) if self.ram_high_since else 0.0,
        }


_tracker = AlertStateTracker()


def analyze_metrics(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Analyze raw C collector telemetry using EWMA + sustained-duration rules."""
    now = time.time()
    cpu = raw.get("cpu", {})
    mem = raw.get("memory", {})
    summary = raw.get("process_summary", {})
    processes = raw.get("processes", [])

    mem_total = mem.get("total_kb", 0)
    mem_used = mem.get("used_kb", 0)
    ram_percent = round((mem_used / mem_total) * 100, 2) if mem_total > 0 else 0.0

    swap_total = mem.get("swap_total_kb", 0)
    swap_used = mem.get("swap_used_kb", 0)
    swap_percent = round((swap_used / swap_total) * 100, 2) if swap_total > 0 else 0.0

    cpu_percent = cpu.get("usage_percent", 0.0)
    ctxt_rate = cpu.get("context_switches_per_sec", 0)

    trend = _tracker.update(cpu_percent, ram_percent, now)

    pid_map = {p["pid"]: p for p in processes}

    zombies: List[Dict[str, Any]] = []
    for p in processes:
        if p.get("state") == "Z":
            parent = pid_map.get(p.get("ppid"), {})
            zombies.append({
                "pid": p["pid"],
                "name": p["name"],
                "ppid": p.get("ppid"),
                "parent_name": parent.get("name", "unknown"),
                "parent_start_time": parent.get("start_time", 0),
            })

    top_memory_procs = []
    for p in processes[:10]:
        rss_mb = round(p["rss_kb"] / 1024, 2)
        proc_ram_pct = round((p["rss_kb"] / mem_total) * 100, 2) if mem_total > 0 else 0.0
        top_memory_procs.append({
            **p,
            "rss_mb": rss_mb,
            "ram_percent": proc_ram_pct,
        })

    top_thread_procs = sorted(processes, key=lambda x: x.get("threads", 1), reverse=True)[:5]

    alerts: List[Dict[str, str]] = []
    cpu_dur = trend["cpu_sustained_sec"]
    if cpu_dur >= 10.0:
        alerts.append({
            "level": "critical",
            "title": f"Sustained High CPU ({trend['cpu_ewma']}% for {cpu_dur}s)",
            "detail": f"CPU EWMA baseline has remained above 75% for {cpu_dur}s.",
        })
    elif cpu_dur >= 5.0:
        alerts.append({
            "level": "warning",
            "title": f"Elevated CPU Load ({trend['cpu_ewma']}% for {cpu_dur}s)",
            "detail": f"CPU EWMA baseline has been elevated for {cpu_dur}s.",
        })

    ram_dur = trend["ram_sustained_sec"]
    if ram_dur >= 10.0:
        alerts.append({
            "level": "critical",
            "title": f"Sustained High RAM ({trend['ram_ewma']}% for {ram_dur}s)",
            "detail": f"RAM EWMA is {trend['ram_ewma']}% ({round(mem_used/1024)} MB / {round(mem_total/1024)} MB).",
        })
    elif ram_dur >= 5.0:
        alerts.append({
            "level": "warning",
            "title": f"Elevated Memory Usage ({trend['ram_ewma']}% for {ram_dur}s)",
            "detail": f"RAM usage has stayed above 80% for {ram_dur}s.",
        })

    if swap_percent >= 50.0:
        alerts.append({
            "level": "warning",
            "title": "Heavy Swap Usage",
            "detail": f"Swap space is {swap_percent}% used, indicating physical RAM pressure.",
        })

    if zombies:
        alerts.append({
            "level": "warning",
            "title": f"{len(zombies)} Zombie Process(es) Detected",
            "detail": "Zombies already exited; send SIGCHLD to or terminate their parent process (PPID).",
        })

    status = "Healthy"
    if any(a["level"] == "critical" for a in alerts):
        status = "Critical"
    elif any(a["level"] == "warning" for a in alerts):
        status = "Warning"

    return {
        "schema_version": raw.get("schema_version", 2),
        "health_status": status,
        "uptime_seconds": raw.get("uptime_seconds", 0),
        "cpu": {
            "usage_percent": cpu_percent,
            "ewma_percent": trend["cpu_ewma"],
            "sustained_high_sec": cpu_dur,
            "context_switches_total": cpu.get("context_switches_total", 0),
            "context_switches_per_sec": ctxt_rate,
        },
        "memory": {
            "total_mb": round(mem_total / 1024, 2),
            "used_mb": round(mem_used / 1024, 2),
            "available_mb": round(mem.get("available_kb", 0) / 1024, 2),
            "ram_percent": ram_percent,
            "ewma_percent": trend["ram_ewma"],
            "swap_total_mb": round(swap_total / 1024, 2),
            "swap_used_mb": round(swap_used / 1024, 2),
            "swap_percent": swap_percent,
        },
        "process_summary": summary,
        "zombies": zombies,
        "top_memory_processes": top_memory_procs,
        "top_thread_processes": top_thread_procs,
        "all_processes": processes,
        "alerts": alerts,
    }
