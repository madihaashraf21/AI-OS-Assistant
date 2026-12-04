from typing import Dict, List, Any


def analyze_metrics(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Analyze raw C collector telemetry and diagnose system bottlenecks."""
    cpu = raw.get("cpu", {})
    mem = raw.get("memory", {})
    summary = raw.get("process_summary", {})
    processes = raw.get("processes", [])

    # 1. Memory & Swap percentages
    mem_total = mem.get("total_kb", 0)
    mem_used = mem.get("used_kb", 0)
    ram_percent = round((mem_used / mem_total) * 100, 2) if mem_total > 0 else 0.0

    swap_total = mem.get("swap_total_kb", 0)
    swap_used = mem.get("swap_used_kb", 0)
    swap_percent = round((swap_used / swap_total) * 100, 2) if swap_total > 0 else 0.0

    cpu_percent = cpu.get("usage_percent", 0.0)
    ctxt_rate = cpu.get("context_switches_per_sec", 0)

    # 2. Map PIDs for parent lookup (useful for zombie processes)
    pid_map = {p["pid"]: p for p in processes}

    # 3. Detect Zombie processes and identify their parents
    zombies: List[Dict[str, Any]] = []
    for p in processes:
        if p.get("state") == "Z":
            parent = pid_map.get(p.get("ppid"), {})
            zombies.append({
                "pid": p["pid"],
                "name": p["name"],
                "ppid": p.get("ppid"),
                "parent_name": parent.get("name", "unknown"),
            })

    # 4. Top memory-consuming processes (already sorted by rss_kb in C, enrich with MB & RAM %)
    top_memory_procs = []
    for p in processes[:10]:
        rss_mb = round(p["rss_kb"] / 1024, 2)
        proc_ram_pct = round((p["rss_kb"] / mem_total) * 100, 2) if mem_total > 0 else 0.0
        top_memory_procs.append({
            **p,
            "rss_mb": rss_mb,
            "ram_percent": proc_ram_pct,
        })

    # 5. Top thread-heavy processes
    top_thread_procs = sorted(processes, key=lambda x: x.get("threads", 1), reverse=True)[:5]

    # 6. Rule-based bottleneck detection & health alerts
    alerts: List[Dict[str, str]] = []
    if cpu_percent >= 80.0:
        alerts.append({
            "level": "critical",
            "title": "High CPU Usage",
            "detail": f"CPU load is at {cpu_percent}%, which can cause system lag.",
        })
    elif cpu_percent >= 60.0:
        alerts.append({
            "level": "warning",
            "title": "Moderate CPU Load",
            "detail": f"CPU usage is elevated at {cpu_percent}%.",
        })

    if ram_percent >= 85.0:
        alerts.append({
            "level": "critical",
            "title": "High RAM Consumption",
            "detail": f"RAM is {ram_percent}% full ({round(mem_used/1024)} MB / {round(mem_total/1024)} MB).",
        })
    elif ram_percent >= 70.0:
        alerts.append({
            "level": "warning",
            "title": "Elevated Memory Usage",
            "detail": f"RAM usage is at {ram_percent}%.",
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
            "detail": "Zombie processes cannot be killed directly; inspect or restart their parent process.",
        })

    if summary.get("total", 0) > 350:
        alerts.append({
            "level": "info",
            "title": "High Process Count",
            "detail": f"{summary['total']} active processes detected.",
        })

    status = "Healthy"
    if any(a["level"] == "critical" for a in alerts):
        status = "Critical"
    elif any(a["level"] == "warning" for a in alerts):
        status = "Warning"

    return {
        "health_status": status,
        "uptime_seconds": raw.get("uptime_seconds", 0),
        "cpu": {
            "usage_percent": cpu_percent,
            "context_switches_total": cpu.get("context_switches_total", 0),
            "context_switches_per_sec": ctxt_rate,
        },
        "memory": {
            "total_mb": round(mem_total / 1024, 2),
            "used_mb": round(mem_used / 1024, 2),
            "available_mb": round(mem.get("available_kb", 0) / 1024, 2),
            "ram_percent": ram_percent,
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
