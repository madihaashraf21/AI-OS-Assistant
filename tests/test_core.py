import streamlit as st
from dashboard.app import normalize, compute_alerts, health_score

def test_normalize_and_health():
    st.session_state.clear()
    snap = {
        "timestamp_ms": 1700000000000, "uptime_seconds": 3600,
        "cpu": {"usage_percent": 96.0, "context_switches_per_sec": 4200},
        "memory": {"total_mb": 8192, "available_mb": 4096, "used_mb": 4096, "ram_percent": 50.0, "swap_percent": 0.0},
        "process_summary": {"total": 2, "zombie": 0},
        "all_processes": [{"pid": 1234, "ppid": 1, "name": "stress", "state": "R", "cpu_percent": 94.0, "rss_kb": 102400, "threads": 1, "nice": 0}],
    }
    n = normalize(snap)
    assert n["cpu"] == 96.0
    assert compute_alerts(n) == []
    assert compute_alerts(n) == []
    alerts = compute_alerts(n)
    assert len(alerts) == 1 and alerts[0]["sev"] == "Critical"
    score, status = health_score(n, alerts)
    assert status == "Critical"
