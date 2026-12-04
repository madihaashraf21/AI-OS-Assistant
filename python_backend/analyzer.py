import math
import time
from collections import deque
from typing import Dict, List, Any, Optional


class AlertStateTracker:
    """Tracks EWMA baseline (frozen during active alerts), std-floored Z-score, and hysteresis."""

    def __init__(self, alpha: float = 0.30):
        self.alpha = alpha
        self.cpu_ewma: Optional[float] = None
        self.ram_ewma: Optional[float] = None
        self.cpu_window: deque = deque(maxlen=30)
        self.cpu_high_since: Optional[float] = None
        self.cpu_recover_since: Optional[float] = None
        self.cpu_alert_level: Optional[str] = None

        self.ram_high_since: Optional[float] = None
        self.ram_recover_since: Optional[float] = None
        self.ram_alert_level: Optional[str] = None

    def _compute_zscore(self, value: float, window: deque, floor: float = 3.0) -> float:
        if len(window) < 5:
            return 0.0
        mean = sum(window) / len(window)
        var = sum((x - mean) ** 2 for x in window) / len(window)
        std = max(math.sqrt(var), floor)
        return round((value - mean) / std, 2)

    def update(self, cpu_pct: float, ram_pct: float, now: float) -> Dict[str, Any]:
        # Freeze baseline EWMA & window while a CPU alert is active so incidents don't pollute "normal"
        if self.cpu_alert_level is None:
            self.cpu_ewma = cpu_pct if self.cpu_ewma is None else (self.alpha * cpu_pct + (1 - self.alpha) * self.cpu_ewma)
            self.cpu_window.append(cpu_pct)
        elif self.cpu_ewma is None:
            self.cpu_ewma = cpu_pct

        if self.ram_alert_level is None:
            self.ram_ewma = ram_pct if self.ram_ewma is None else (self.alpha * ram_pct + (1 - self.alpha) * self.ram_ewma)
        elif self.ram_ewma is None:
            self.ram_ewma = ram_pct

        cpu_z = self._compute_zscore(cpu_pct, self.cpu_window, floor=3.0)

        # CPU sustained threshold + 4s hysteresis before clearing
        if cpu_pct >= 75.0:
            self.cpu_recover_since = None
            if self.cpu_high_since is None:
                self.cpu_high_since = now
            dur = now - self.cpu_high_since
            if dur >= 10.0:
                self.cpu_alert_level = "critical"
            elif dur >= 5.0:
                self.cpu_alert_level = "warning"
        else:
            if self.cpu_alert_level is not None and cpu_pct < 65.0:
                if self.cpu_recover_since is None:
                    self.cpu_recover_since = now
                elif (now - self.cpu_recover_since) >= 4.0:
                    self.cpu_alert_level = None
                    self.cpu_high_since = None
                    self.cpu_recover_since = None
            elif self.cpu_alert_level is None:
                self.cpu_high_since = None

        # RAM sustained threshold + 4s hysteresis
        if ram_pct >= 80.0:
            self.ram_recover_since = None
            if self.ram_high_since is None:
                self.ram_high_since = now
            dur = now - self.ram_high_since
            if dur >= 10.0:
                self.ram_alert_level = "critical"
            elif dur >= 5.0:
                self.ram_alert_level = "warning"
        else:
            if self.ram_alert_level is not None and ram_pct < 72.0:
                if self.ram_recover_since is None:
                    self.ram_recover_since = now
                elif (now - self.ram_recover_since) >= 4.0:
                    self.ram_alert_level = None
                    self.ram_high_since = None
                    self.ram_recover_since = None
            elif self.ram_alert_level is None:
                self.ram_high_since = None

        return {
            "cpu_ewma": round(self.cpu_ewma, 2),
            "ram_ewma": round(self.ram_ewma, 2),
            "cpu_zscore": cpu_z,
            "cpu_alert_level": self.cpu_alert_level,
            "ram_alert_level": self.ram_alert_level,
            "cpu_sustained_sec": round(now - self.cpu_high_since, 1) if self.cpu_high_since else 0.0,
            "ram_sustained_sec": round(now - self.ram_high_since, 1) if self.ram_high_since else 0.0,
        }


_tracker = AlertStateTracker()


def analyze_metrics(raw: Dict[str, Any]) -> Dict[str, Any]:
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
    for p in processes[:15]:
        rss_mb = round(p["rss_kb"] / 1024, 2)
        proc_ram_pct = round((p["rss_kb"] / mem_total) * 100, 2) if mem_total > 0 else 0.0
        top_memory_procs.append({
            **p,
            "rss_mb": rss_mb,
            "ram_percent": proc_ram_pct,
        })

    top_cpu_procs = sorted(processes, key=lambda x: x.get("cpu_percent", 0.0), reverse=True)[:5]

    alerts: List[Dict[str, Any]] = []
    if trend["cpu_alert_level"]:
        top_cpu = top_cpu_procs[0] if top_cpu_procs else {"name": "unknown", "pid": 0, "cpu_percent": 0}
        alerts.append({
            "level": trend["cpu_alert_level"],
            "title": f"Sustained CPU Load ({cpu_percent}% for {trend['cpu_sustained_sec']}s)",
            "detail": f"Baseline EWMA: {trend['cpu_ewma']}% (Z={trend['cpu_zscore']}). Top cause: {top_cpu['name']} (PID {top_cpu['pid']}, {top_cpu.get('cpu_percent', 0)}%).",
            "cause_pid": top_cpu["pid"],
            "cause_name": top_cpu["name"],
        })

    if trend["ram_alert_level"]:
        top_mem = top_memory_procs[0] if top_memory_procs else {"name": "unknown", "pid": 0}
        alerts.append({
            "level": trend["ram_alert_level"],
            "title": f"Sustained Memory Pressure ({ram_percent}% for {trend['ram_sustained_sec']}s)",
            "detail": f"RAM {round(mem_used/1024)} / {round(mem_total/1024)} MB. Top consumer: {top_mem['name']} (PID {top_mem['pid']}).",
            "cause_pid": top_mem["pid"],
            "cause_name": top_mem["name"],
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
            "detail": "Zombies already exited; signal or inspect their parent process (PPID).",
        })

    if raw.get("is_stale"):
        alerts.append({
            "level": "warning",
            "title": "Collector Stale",
            "detail": "Telemetry sample is older than 3x collection interval.",
        })

    status = "Healthy"
    if any(a["level"] == "critical" for a in alerts):
        status = "Critical"
    elif any(a["level"] == "warning" for a in alerts):
        status = "Warning"

    return {
        "schema_version": raw.get("schema_version", 2),
        "timestamp_ms": raw.get("timestamp_ms", int(now * 1000)),
        "is_stale": raw.get("is_stale", False),
        "collector_pid": raw.get("collector_pid"),
        "health_status": status,
        "uptime_seconds": raw.get("uptime_seconds", 0),
        "cpu": {
            "usage_percent": cpu_percent,
            "ewma_percent": trend["cpu_ewma"],
            "zscore": trend["cpu_zscore"],
            "sustained_high_sec": trend["cpu_sustained_sec"],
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
        "top_cpu_processes": top_cpu_procs,
        "all_processes": processes,
        "alerts": alerts,
    }
