"""Smart OS Doctor - Clean Streamlit observability dashboard."""
from __future__ import annotations

import html
import os
import sys
import time
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from python_backend.main import (
    get_system_snapshot,
    request_process_stop,
    request_zombie_parent_action,
)
from ai.assistant import ask_os_assistant

st.set_page_config(
    page_title="Smart OS Doctor",
    page_icon="🩺",
    layout="wide",
    initial_sidebar_state="expanded",
)

THRESH = {
    "cpu": (80, 95),
    "ram": (80, 92),
    "swap": (40, 70),
    "zombies": (3, 10),
}
PROTECTED_PIDS = {0, 1, os.getpid()}
STATE_LABELS = {
    "R": "Running", "S": "Sleeping", "D": "Disk wait",
    "Z": "Zombie", "T": "Stopped", "I": "Idle",
}
QUICK_PROMPTS = [
    ("Why is CPU high?",
     "Why is CPU usage high right now? Name the top processes and what I should do."),
    ("Analyze RAM & Swap",
     "Analyze RAM and swap usage in the current snapshot. Is there memory pressure?"),
    ("Check Zombies",
     "Are there zombie processes? Which parents are responsible and how do I clean them up?"),
    ("Context Switches",
     "Is the context switch rate normal for this snapshot? What could be driving it?"),
]

THEMES = {
    "Dark": dict(
        bg="#141413", surface="#1C1B19", subtle="#242320", border="#32302C",
        text="#ECEBE6", muted="#9C988E", accent="#D97736",
        ok="#4A9E73", warn="#D99B26", crit="#D9534F",
        okbg="rgba(74,158,115,.14)", warnbg="rgba(217,155,38,.14)",
        critbg="rgba(217,83,79,.14)", infobg="rgba(217,119,54,.14)",
        cpu="#4A9E73", ram="#D97736",
    ),
    "Light": dict(
        bg="#F7F6F2", surface="#FFFFFF", subtle="#F0EFEA", border="#DFDCD2",
        text="#1F1E1B", muted="#66635B", accent="#C25E28",
        ok="#2B7A57", warn="#B37417", crit="#C43E3A",
        okbg="rgba(43,122,87,.11)", warnbg="rgba(179,116,23,.11)",
        critbg="rgba(196,62,58,.11)", infobg="rgba(194,94,40,.11)",
        cpu="#2B7A57", ram="#C25E28",
    ),
}

BASE_CSS = """
.stApp{background:var(--bg);color:var(--text);font-variant-numeric:tabular-nums;
 font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif}
.block-container{padding-top:2.2rem;padding-bottom:5rem;max-width:100%;padding-left:2rem;padding-right:2rem}
[data-testid="stHeader"]{background:transparent}
[data-testid="stAppDeployButton"],#MainMenu,footer{display:none!important}
[data-testid="stSidebar"]{background:var(--surface);border-right:1px solid var(--border)}
[data-testid="stSidebarCollapsedControl"],[data-testid="stExpandSidebarButton"],
[data-testid="collapsedControl"]{display:flex!important;visibility:visible!important;opacity:1!important}
[data-testid="stSidebarCollapsedControl"] *,[data-testid="stExpandSidebarButton"] *,
[data-testid="stSidebarCollapseButton"] *{color:var(--muted)!important}
[data-stale="true"]{opacity:1!important}
[data-testid="stElementContainer"]{transition:none!important}

.stApp h1,.stApp h2,.stApp h3,.stApp h4,.stApp p,.stApp label,.stApp li,
[data-testid="stMarkdownContainer"],[data-testid="stWidgetLabel"] p{color:var(--text)}
[data-testid="stCaptionContainer"],[data-testid="stCaptionContainer"] p{color:var(--muted)}
[data-testid="stVerticalBlockBorderWrapper"]{border-color:var(--border)!important;background:var(--surface);border-radius:8px}

[data-baseweb="input"]>div,[data-baseweb="base-input"],[data-baseweb="select"]>div{
 background:var(--surface)!important;border-color:var(--border)!important}
input,textarea{color:var(--text)!important;-webkit-text-fill-color:var(--text)!important}
[data-baseweb="popover"] ul,[data-baseweb="menu"]{background:var(--surface)!important}
[role="option"]{color:var(--text)!important;background:var(--surface)!important}
[role="option"]:hover,[role="option"][aria-selected="true"]{background:var(--subtle)!important}
span[data-baseweb="tag"]{background:var(--subtle)!important;color:var(--text)!important}

[data-testid="stBaseButton-secondary"]{background:var(--surface);color:var(--text);
 border:1px solid var(--border);border-radius:6px;font-weight:500;box-shadow:none;
 transition:background .18s ease,border-color .18s ease,transform .15s ease}
[data-testid="stBaseButton-secondary"]:hover{background:var(--subtle);border-color:var(--muted);color:var(--text);transform:translateY(-1px)}
[data-testid="stBaseButton-primary"]{background:var(--accent);border:1px solid var(--accent);
 color:#fff;border-radius:6px;font-weight:500;transition:opacity .18s ease,transform .15s ease}
[data-testid="stBaseButton-primary"]:hover{opacity:.9;transform:translateY(-1px)}
[data-testid="stBaseButton-secondary"] p,[data-testid="stBaseButton-primary"] p{color:inherit!important}

.stTabs [data-baseweb="tab-list"]{border-bottom:1px solid var(--border)}
.stTabs [data-baseweb="tab"] p{color:var(--muted);transition:color .2s ease}
.stTabs [aria-selected="true"] p{color:var(--text)}
.stTabs [data-baseweb="tab-highlight"]{background:var(--accent)!important;transition:all .25s ease}
[data-testid="stChatMessage"]{background:var(--subtle);border:1px solid var(--border);border-radius:8px;
 animation:msgSlide .25s ease-out}
[data-testid="stBottom"]>div,[data-testid="stBottomBlockContainer"]{background:var(--bg)}
[data-testid="stChatInput"]{background:var(--surface);border:1px solid var(--border)}

@keyframes msgSlide{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:translateY(0)}}
@keyframes livePulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.4;transform:scale(.85)}}

.sod-header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;
 padding-bottom:14px;margin-bottom:16px;border-bottom:1px solid var(--border)}
.sod-title{font-size:22px;font-weight:600;color:var(--text)}
.sod-sub{font-size:13px;color:var(--muted);margin-top:2px}
.sod-meta{display:flex;gap:24px;align-items:center;flex-wrap:wrap}
.sod-meta-item .k{font-size:12px;color:var(--muted)}
.sod-meta-item .v{font-size:14px;font-weight:500;color:var(--text)}
.sod-health{display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:6px;
 border:1px solid;font-weight:600;font-size:14px;transition:all .3s ease}
.sod-health small{font-weight:500;opacity:.8;margin-left:1px}
.sod-dot{width:8px;height:8px;border-radius:50%;background:currentColor;animation:livePulse 2s infinite}
.sod-health.ok{color:var(--ok);background:var(--okbg);border-color:var(--ok)}
.sod-health.warn{color:var(--warn);background:var(--warnbg);border-color:var(--warn)}
.sod-health.crit{color:var(--crit);background:var(--critbg);border-color:var(--crit)}

.sod-grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:12px;margin:4px 0 16px}
@media (max-width:1100px){.sod-grid{grid-template-columns:repeat(3,minmax(0,1fr))!important}}
@media (max-width:640px){.sod-grid{grid-template-columns:repeat(2,minmax(0,1fr))!important}}
.sod-card{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:14px 16px;
 transition:border-color .2s ease,transform .2s ease,box-shadow .2s ease}
.sod-card:hover{border-color:var(--accent);transform:translateY(-2px);box-shadow:0 4px 12px rgba(0,0,0,.08)}
.sod-label{font-size:12px;font-weight:500;color:var(--muted);margin-bottom:6px}
.sod-value{font-size:26px;font-weight:600;line-height:1.15;color:var(--text)}
.sod-value small{font-size:13px;font-weight:500;color:var(--muted);margin-left:3px}
.sod-delta{font-size:12px;margin-top:6px;color:var(--muted)}
.sod-delta.up{color:var(--crit)}
.sod-delta.down{color:var(--ok)}

.sod-alert-title{font-size:15px;font-weight:600;color:var(--text)}
.sod-alert-detail{font-size:13px;color:var(--muted);margin-top:2px}

.sod-pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:500;
 border:1px solid var(--border);background:var(--subtle);color:var(--text)}
.sod-pill.ok{color:var(--ok);background:var(--okbg);border-color:var(--ok)}
.sod-pill.warn{color:var(--warn);background:var(--warnbg);border-color:var(--warn)}
.sod-pill.crit{color:var(--crit);background:var(--critbg);border-color:var(--crit)}
.sod-pill.info{color:var(--accent);background:var(--infobg);border-color:var(--accent)}

.sod-tablewrap{max-height:460px;overflow:auto;border:1px solid var(--border);border-radius:8px;background:var(--surface)}
.sod-table{width:100%;border-collapse:collapse;font-size:13px}
.sod-table th{position:sticky;top:0;background:var(--subtle);color:var(--muted);font-weight:600;
 text-align:left;padding:8px 12px;border-bottom:1px solid var(--border);white-space:nowrap}
.sod-table td{padding:6px 12px;border-bottom:1px solid var(--border);color:var(--text);white-space:nowrap;
 transition:background .15s ease}
.sod-table tr:hover td{background:var(--subtle)}
.sod-table tr:last-child td{border-bottom:0}
.sod-table .num{text-align:right}
.sod-bar{position:relative;min-width:96px;height:20px;border-radius:4px;background:var(--subtle);overflow:hidden}
.sod-bar>i{position:absolute;left:0;top:0;bottom:0;background:var(--cpu);opacity:.35;transition:width .35s ease}
.sod-bar.ram>i{background:var(--ram)}
.sod-bar>span{position:relative;padding:0 6px;line-height:20px;font-size:12px;color:var(--text)}

@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""

def theme_css(t: dict) -> str:
    variables = ";".join(f"--{k}:{v}" for k, v in t.items())
    return f"<style>:root{{{variables}}}{BASE_CSS}</style>"

STATE_MAP = {
    "running": "R", "sleeping": "S", "disk-sleep": "D", "stopped": "T",
    "zombie": "Z", "idle": "I", "tracing-stop": "T", "dead": "X",
}

def pick(d, *names, default=None):
    if isinstance(d, dict):
        for name in names:
            if d.get(name) is not None:
                return d[name]
    return default

def num(v, default=0.0) -> float:
    if isinstance(v, dict):
        v = pick(v, "percent", "value", "usage", "usage_percent")
    try:
        return float(v)
    except (TypeError, ValueError):
        return default

def norm_state(v) -> str:
    v = str(v or "?").strip()
    return STATE_MAP.get(v.lower(), (v[:1] or "?").upper())

def normalize(s: dict) -> dict:
    mem = pick(s, "memory", "mem", default={})
    mem = mem if isinstance(mem, dict) else {}
    swp = pick(s, "swap", default={})
    swp = swp if isinstance(swp, dict) else {}
    cpu_obj = pick(s, "cpu", default={})
    proc_sum = pick(s, "process_summary", default={})

    ram_total_mb = num(pick(mem, "total_mb"))
    ram_avail_mb = num(pick(mem, "available_mb"))
    ram_used_mb = num(pick(mem, "used_mb", default=max(ram_total_mb - ram_avail_mb, 0)))
    swap_total_mb = num(pick(mem, "swap_total_mb", default=pick(swp, "total_mb")))
    swap_used_mb = num(pick(mem, "swap_used_mb", default=pick(swp, "used_mb")))

    ram_pct = num(pick(mem, "ram_percent", "percent", default=pick(s, "ram_percent")),
                  ram_used_mb / ram_total_mb * 100 if ram_total_mb else 0.0)
    swap_pct = num(pick(mem, "swap_percent", "percent", default=pick(s, "swap_percent")),
                   swap_used_mb / swap_total_mb * 100 if swap_total_mb else 0.0)

    plist = []
    for p in pick(s, "all_processes", "processes", default=[]) or []:
        if not isinstance(p, dict):
            continue
        rss = pick(p, "rss_mb")
        rss = num(rss) if rss is not None else num(pick(p, "rss_kb", "rss")) / 1024.0
        ram = pick(p, "ram_percent", "memory_percent")
        ram = num(ram, rss / ram_total_mb * 100 if ram_total_mb else 0.0)
        plist.append(dict(
            pid=int(num(pick(p, "pid"))), ppid=int(num(pick(p, "ppid"))),
            name=str(pick(p, "name", "comm", default="?")),
            state=norm_state(pick(p, "state", "status")),
            cpu=num(pick(p, "cpu_percent", "cpu")), ram=ram, rss=rss,
            threads=int(num(pick(p, "threads", "num_threads"))),
            nice=int(num(pick(p, "nice"))),
        ))

    zombies = pick(proc_sum, "zombie", default=pick(s, "zombie_count"))
    zombies = int(num(zombies)) if zombies is not None else sum(p["state"] == "Z" for p in plist)
    nproc = pick(proc_sum, "total", default=pick(s, "process_count"))
    nproc = int(num(nproc)) if nproc is not None else len(plist)

    return dict(
        ts=int(num(pick(s, "timestamp_ms"), time.time() * 1000)),
        uptime=num(pick(s, "uptime_seconds", "uptime")),
        cpu=num(pick(cpu_obj, "usage_percent", default=pick(s, "cpu_percent", "cpu"))),
        ram=ram_pct, swap=swap_pct,
        ctx=num(pick(cpu_obj, "context_switches_per_sec", default=pick(s, "context_switches_per_sec"))),
        procs=nproc, zombies=zombies,
        health=pick(s, "health_score", "health"),
        ram_total_mb=ram_total_mb, ram_avail_mb=ram_avail_mb, ram_used_mb=ram_used_mb,
        swap_total_mb=swap_total_mb, swap_used_mb=swap_used_mb,
        plist=plist,
    )

def fmt_uptime(sec: float) -> str:
    sec = int(sec)
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h}h {m}m" if d else f"{h}h {m}m"

def fmt_time(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000).strftime("%H:%M:%S")

def fmt_gb(mb: float) -> str:
    return f"{mb / 1024:.2f} GB" if mb else "0.00 GB"

def hex_rgba(h: str, a: float) -> str:
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"

def card(label, value, unit="", sub="", sub_cls="") -> str:
    unit_html = f"<small>{unit}</small>" if unit else ""
    return (
        f'<div class="sod-card"><div class="sod-label">{label}</div>'
        f'<div class="sod-value">{value}{unit_html}</div>'
        f'<div class="sod-delta {sub_cls}">{sub}</div></div>'
    )

def table_html(headers, rows, num_cols=()) -> str:
    th = "".join(f'<th class="{"num" if i in num_cols else ""}">{h}</th>' for i, h in enumerate(headers))
    body = "".join(
        "<tr>" + "".join(f'<td class="{"num" if i in num_cols else ""}">{c}</td>' for i, c in enumerate(r)) + "</tr>"
        for r in rows
    )
    return f'<div class="sod-tablewrap"><table class="sod-table"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'

def bar(v: float, cls: str = "") -> str:
    w = max(0.0, min(100.0, v))
    return f'<div class="sod-bar {cls}"><i style="width:{w:.1f}%"></i><span>{v:.1f}</span></div>'

def state_pill(state: str) -> str:
    cls = {"Z": "crit", "D": "warn", "R": "ok"}.get(state, "")
    label = STATE_LABELS.get(state, state)
    return f'<span class="sod-pill {cls}">{html.escape(state)} {label}</span>'

def init_state():
    ss = st.session_state
    ss.setdefault("history", deque(maxlen=150))
    ss.setdefault("incidents", [])
    ss.setdefault("active_alerts", {})
    ss.setdefault("alert_streaks", {})
    ss.setdefault("chat", [])
    ss.setdefault("pending", None)
    ss.setdefault("snapshot", None)

def sample():
    try:
        iv = float(st.session_state.get("interval", 2))
        raw = get_system_snapshot(interval=iv)
        st.session_state.snapshot = raw
    except Exception as exc:
        raw = st.session_state.snapshot
        st.error(f"Collector error: {exc}")
        if raw is None:
            return None
    n = normalize(raw)
    hist = st.session_state.history
    if not hist or hist[-1]["ts"] != n["ts"]:
        entry = {k: n[k] for k in ("ts", "cpu", "ram", "swap", "ctx", "procs", "zombies")}
        if not hist:
            hist.append({**entry, "ts": n["ts"] - int(st.session_state.get("interval", 2) * 1000)})
        hist.append(entry)
    return n

def delta60(key: str, cur: float, ts: int):
    base = None
    for h in st.session_state.history:
        if h["ts"] <= ts - 60_000:
            base = h
    return None if base is None else cur - base[key]

def level(v, warn, crit):
    return "Critical" if v >= crit else "Warning" if v >= warn else None

def compute_alerts(n: dict) -> list:
    plist = n["plist"]
    by_pid = {p["pid"]: p for p in plist}
    top_cpu = max(plist, key=lambda p: p["cpu"], default=None)
    top_mem = max(plist, key=lambda p: p["rss"], default=None)
    streaks = st.session_state.setdefault("alert_streaks", {})
    active = st.session_state.get("active_alerts", {})
    out = []

    def check(kind, val, warn, crit, hyst, title, detail, proc, min_streak=3):
        sev = level(val, warn, crit)
        if sev:
            streaks[kind] = streaks.get(kind, 0) + 1
        elif kind in active and val >= (warn - hyst):
            sev = active[kind][0]
        else:
            streaks[kind] = 0
            return
        if streaks.get(kind, 0) >= min_streak or kind in active:
            out.append(dict(
                kind=kind, sev=sev, title=title, detail=detail,
                pid=proc["pid"] if proc else None,
                pname=proc["name"] if proc else "-",
            ))

    check("cpu", n["cpu"], *THRESH["cpu"], 5.0,
          f"High CPU usage ({n['cpu']:.0f}%)", "Sustained high CPU across consecutive samples.", top_cpu)
    check("ram", n["ram"], *THRESH["ram"], 3.0,
          f"High memory usage ({n['ram']:.0f}%)", "Sustained high memory usage.", top_mem)
    check("swap", n["swap"], *THRESH["swap"], 5.0,
          f"Swap in use ({n['swap']:.0f}%)", "Sustained swap pressure.", top_mem)
    counts = Counter(p["ppid"] for p in plist if p["state"] == "Z")
    ppid = counts.most_common(1)[0][0] if counts else None
    parent = by_pid.get(ppid) or ({"pid": ppid, "name": "unknown"} if ppid else None)
    check("zombies", n["zombies"], *THRESH["zombies"], 1,
          f"{n['zombies']} zombie processes", "Parent is not reaping its children.", parent, min_streak=2)

    out.sort(key=lambda a: a["sev"] != "Critical")
    return out

def health_score(n: dict, alerts: list):
    if n["health"] is not None:
        score = int(max(0, min(100, num(n["health"]))))
    else:
        penalty = max(0, n["cpu"] - 70) + max(0, n["ram"] - 75) + n["swap"] * 0.3 + min(n["zombies"] * 3, 15)
        score = int(max(0, min(100, round(100 - penalty))))
    if any(a["sev"] == "Critical" for a in alerts) or score < 50:
        status = "Critical"
    elif alerts or score < 80:
        status = "Warning"
    else:
        status = "Healthy"
    return score, status

def log_incidents(alerts: list, ts: int):
    ss = st.session_state
    active = ss.active_alerts
    current = {a["kind"]: a for a in alerts}
    for kind, a in current.items():
        if active.get(kind, (None,))[0] != a["sev"]:
            ss.incidents.insert(0, dict(
                time=fmt_time(ts), sev=a["sev"], title=a["title"],
                cause=f"{a['pname']} (PID {a['pid']})" if a["pid"] else "-", detail=a["detail"],
            ))
    for kind, (_, title) in active.items():
        if kind not in current:
            ss.incidents.insert(0, dict(
                time=fmt_time(ts), sev="Info", title=f"Cleared: {title}", cause="-",
                detail="Metric returned below its threshold.",
            ))
    ss.active_alerts = {k: (a["sev"], a["title"]) for k, a in current.items()}
    del ss.incidents[200:]

def call_backend(kind, pid, action, confirmed, expected_start_time=None, token=None):
    if kind == "stop":
        force = (action == "SIGKILL")
        if not confirmed:
            return request_process_stop(pid, confirmed=False, force=force)
        return request_process_stop(pid, confirmed=True, force=force, expected_start_time=expected_start_time, token=token)
    act = "sigchld" if action == "SIGCHLD" else "terminate"
    if not confirmed:
        return request_zombie_parent_action(pid, action=act, confirmed=False)
    return request_zombie_parent_action(pid, action=act, confirmed=True, expected_start_time=expected_start_time, token=token)

def result_error(res):
    if isinstance(res, dict) and res.get("status") in ("blocked", "error"):
        return str(res.get("message") or "Request was rejected.")
    return None

def flash(level_name: str, msg: str):
    st.session_state.flash = (level_name, msg)

def begin(kind, pid, action, name, origin):
    if pid in PROTECTED_PIDS or pid is None:
        flash("error", f"PID {pid} is protected and cannot be signalled from the dashboard.")
        return
    try:
        res = call_backend(kind, pid, action, False)
    except Exception as exc:
        flash("error", f"Request failed: {exc}")
        return
    err = result_error(res)
    token = res.get("token") if isinstance(res, dict) else None
    if err or not token:
        flash("error", err or "Backend did not return a confirmation token.")
        return
    st.session_state.pending = dict(
        kind=kind, pid=pid, action=action, name=name, origin=origin,
        token=token, expected_start_time=res.get("start_time"),
    )

def confirm_pending():
    p = st.session_state.pending
    st.session_state.pending = None
    if not p:
        return
    try:
        res = call_backend(p["kind"], p["pid"], p["action"], True,
                           expected_start_time=p["expected_start_time"], token=p["token"])
    except Exception as exc:
        flash("error", f"{p['action']} failed: {exc}")
        return
    err = result_error(res)
    if err:
        flash("error", err)
    else:
        msg = res.get("message") if isinstance(res, dict) else None
        flash("success", msg or f"{p['action']} sent to {p['name']} (PID {p['pid']}).")

def cancel_pending():
    st.session_state.pending = None

def render_pending(origin: str):
    p = st.session_state.pending
    if not p or p["origin"] != origin:
        return
    with st.container(border=True):
        extra = " This cannot be caught and unsaved work is lost." if p["action"] == "SIGKILL" else ""
        target = "parent of zombie " if p["kind"] == "zombie" else ""
        st.warning(f"Confirm **{p['action']}** to {target}`{p['name']}` (PID {p['pid']}).{extra}")
        c1, c2 = st.columns(2)
        c1.button("Confirm", key=f"confirm_{origin}", type="primary", on_click=confirm_pending, use_container_width=True)
        c2.button("Cancel", key=f"cancel_{origin}", on_click=cancel_pending, use_container_width=True)

def render_header(n, score, status):
    cls = {"Healthy": "ok", "Warning": "warn", "Critical": "crit"}[status]
    st.markdown(
        '<div class="sod-header"><div><div class="sod-title">Smart OS Doctor</div>'
        '<div class="sod-sub">Live Linux process, memory and scheduler observability</div></div>'
        '<div class="sod-meta">'
        f'<div class="sod-meta-item"><div class="k">System uptime</div><div class="v">{fmt_uptime(n["uptime"])}</div></div>'
        f'<div class="sod-meta-item"><div class="k">Last sample</div><div class="v">{fmt_time(n["ts"])}</div></div>'
        f'<div class="sod-health {cls}"><span class="sod-dot"></span><span>{score}<small>/100</small></span><span>{status}</span></div>'
        "</div></div>",
        unsafe_allow_html=True,
    )

def render_alert(alert, t):
    color = t["crit"] if alert["sev"] == "Critical" else t["warn"]
    pill = "crit" if alert["sev"] == "Critical" else "warn"
    cause = f'{html.escape(alert["pname"])} (PID {alert["pid"]})' if alert["pid"] else "not identified"
    with st.container(border=True, key="alert_card"):
        c1, c2, c3 = st.columns([6, 1.3, 1.6], vertical_alignment="center")
        c1.markdown(
            f"<style>.st-key-alert_card{{border-left:3px solid {color}!important}}</style>"
            f'<div class="sod-alert-title"><span class="sod-pill {pill}">{alert["sev"]}</span> '
            f'{html.escape(alert["title"])}</div>'
            f'<div class="sod-alert-detail">Root cause: {cause}</div>',
            unsafe_allow_html=True,
        )
        if c2.button("Explain", key="alert_explain", use_container_width=True):
            st.session_state.pending_prompt = (
                f"Explain the active alert '{alert['title']}'. Likely root cause: "
                f"{alert['pname']} (PID {alert['pid']}). What is happening and what should I do?"
            )
            st.rerun()
        c3.button(
            "Stop Safely", key="alert_stop", use_container_width=True,
            disabled=alert["pid"] in PROTECTED_PIDS or alert["pid"] is None,
            on_click=begin, args=("stop", alert["pid"], "SIGTERM", alert["pname"], "alert"),
        )
        render_pending("alert")

def render_kpis(n):
    spec = [
        ("CPU usage", "cpu", "%", 1, True),
        ("RAM usage", "ram", "%", 1, True),
        ("Swap usage", "swap", "%", 1, True),
        ("Context switches/s", "ctx", "", 0, True),
        ("Active processes", "procs", "", 0, False),
        ("Zombie processes (Z)", "zombies", "", 0, True),
    ]
    cards = []
    for label, key, unit, dec, colored in spec:
        v = n[key]
        d = delta60(key, v, n["ts"])
        if d is None:
            sub, cls = "Collecting 60 s baseline", ""
        elif abs(d) < 0.5 * 10 ** -dec:
            sub, cls = "No change vs 60 s ago", ""
        else:
            arrow = "▲" if d > 0 else "▼"
            sub = f"{arrow} {abs(d):,.{dec}f} vs 60 s ago"
            cls = ("up" if d > 0 else "down") if colored else ""
        cards.append(card(label, f"{v:,.{dec}f}", unit, sub, cls))
    st.markdown(f'<div class="sod-grid">{"".join(cards)}</div>', unsafe_allow_html=True)

def build_chart(t) -> go.Figure:
    hist = list(st.session_state.history)
    x = [datetime.fromtimestamp(h["ts"] / 1000) for h in hist]
    fig = go.Figure()
    for key, name, color in (("cpu", "CPU %", t["cpu"]), ("ram", "RAM %", t["ram"])):
        fig.add_trace(go.Scatter(
            x=x, y=[h[key] for h in hist], name=name, mode="lines",
            line=dict(color=color, width=2, shape="spline", smoothing=0.5),
            fill="tozeroy", fillcolor=hex_rgba(color, 0.12),
            hovertemplate="%{y:.1f}%",
        ))
    fig.add_hline(y=80, line_dash="dash", line_color=t["warn"], line_width=1,
                  annotation_text="80% threshold", annotation_position="top right",
                  annotation_font_color=t["muted"])
    fig.update_layout(
        height=340, margin=dict(l=48, r=16, t=36, b=36),
        paper_bgcolor=t["surface"], plot_bgcolor=t["surface"],
        font=dict(color=t["text"], size=12), hovermode="x unified",
        legend=dict(orientation="h", y=1.14, x=0), uirevision="live",
        xaxis=dict(showgrid=False, linecolor=t["border"], tickformat="%H:%M:%S"),
        yaxis=dict(range=[0, 100], ticksuffix="%", gridcolor=t["border"], zeroline=False),
    )
    return fig

def zombie_panel(n):
    zs = [p for p in n["plist"] if p["state"] == "Z"]
    if not zs:
        return
    names = {p["pid"]: p["name"] for p in n["plist"]}
    with st.container(border=True):
        st.markdown(f"**Zombie parent remediation**: {len(zs)} zombie(s) detected")
        c1, c2, c3 = st.columns([3, 3, 1.6], vertical_alignment="bottom")
        z_selected = c1.selectbox(
            "Zombie process", zs, key="zp_pid",
            format_func=lambda z: f"Zombie {z['pid']} ({z['name']}) -> Parent {z['ppid']} ({names.get(z['ppid'], 'unknown')})",
        )
        action = c2.radio("Action", ["SIGCHLD", "SIGTERM"], horizontal=True, key="zp_act")
        c3.button("Request action", key="zp_go", use_container_width=True,
                  on_click=begin, args=("zombie", z_selected["pid"], action, names.get(z_selected["ppid"], "unknown"), "zombie"))
        render_pending("zombie")

def tab_overview(n, t):
    with st.container(border=True):
        st.plotly_chart(build_chart(t), key="ts_chart", config={"displayModeBar": False}, use_container_width=True)
    zombie_panel(n)

def tab_processes(n):
    plist = n["plist"]
    c1, c2, c3 = st.columns([3, 3, 1.5])
    q = c1.text_input("Search", placeholder="Search by name or PID", key="proc_q", label_visibility="collapsed").strip().lower()
    states = c2.multiselect("State", list(STATE_LABELS), key="proc_states", placeholder="All states",
                            format_func=lambda s: f"{s} {STATE_LABELS[s]}", label_visibility="collapsed")
    sort = c3.selectbox("Sort", ["CPU %", "RAM %", "RSS MB", "PID"], key="proc_sort", label_visibility="collapsed")

    rows = [p for p in plist if (not q or q in p["name"].lower() or q == str(p["pid"])) and (not states or p["state"] in states)]
    sort_key = {"CPU %": "cpu", "RAM %": "ram", "RSS MB": "rss", "PID": "pid"}[sort]
    rows.sort(key=lambda p: p[sort_key], reverse=sort != "PID")
    shown = rows[:200]

    if not shown:
        st.info("No processes match the current filters.")
    else:
        body = [[p["pid"], p["ppid"], html.escape(p["name"]), state_pill(p["state"]),
                 bar(p["cpu"]), bar(p["ram"], "ram"), f"{p['rss']:,.1f}", p["threads"], p["nice"]] for p in shown]
        st.markdown(
            table_html(["PID", "PPID", "Name", "State", "CPU %", "RAM %", "RSS MB", "Threads", "Nice"],
                       body, num_cols={0, 1, 6, 7, 8}),
            unsafe_allow_html=True,
        )
        st.caption(f"Showing {len(shown)} of {len(rows)} matching processes ({len(plist)} total).")

    with st.container(border=True):
        st.markdown("**Safe process control**")
        names = {p["pid"]: p["name"] for p in plist}
        pids = sorted(pid for pid in names if pid not in PROTECTED_PIDS)
        c1, c2, c3 = st.columns([4, 3, 1.6], vertical_alignment="bottom")
        pid = c1.selectbox("Process", pids, key="ctl_pid", format_func=lambda x: f"{x} - {names.get(x, '?')}")
        sig = c2.radio("Signal", ["SIGTERM", "SIGKILL"], horizontal=True, key="ctl_sig")
        c3.button("Request stop", key="ctl_go", use_container_width=True, disabled=pid is None,
                  on_click=begin, args=("stop", pid, sig, names.get(pid, "?"), "panel"))
        st.caption("Two-step: request a one-time token, then confirm. SIGTERM asks the process to exit; SIGKILL cannot be caught.")
        render_pending("panel")

def tab_memory(n, t):
    cards = [
        card("Physical RAM", fmt_gb(n["ram_total_mb"]), "", f"{fmt_gb(n['ram_used_mb'])} in use ({n['ram']:.1f}% used)"),
        card("Available RAM", fmt_gb(n["ram_avail_mb"]), "", "Reclaimable without swapping"),
        card("Swap", fmt_gb(n["swap_used_mb"]), "", f"of {fmt_gb(n['swap_total_mb'])} ({n['swap']:.1f}% used)"),
    ]
    st.markdown(f'<div class="sod-grid" style="grid-template-columns:repeat(3,minmax(0,1fr))">{"".join(cards)}</div>', unsafe_allow_html=True)

    top = sorted(n["plist"], key=lambda p: p["rss"], reverse=True)[:10][::-1]
    with st.container(border=True):
        st.markdown("**Top 10 processes by resident memory**")
        if not top:
            st.info("No process data in this snapshot.")
            return
        fig = go.Figure(go.Bar(
            x=[p["rss"] for p in top], y=[f"{p['name']} ({p['pid']})" for p in top],
            orientation="h", marker_color=t["ram"],
            text=[f"{p['rss']:,.0f} MB" for p in top], textposition="outside", cliponaxis=False,
            hovertemplate="%{y}: %{x:,.1f} MB<extra></extra>",
        ))
        fig.update_layout(
            height=380, margin=dict(l=8, r=64, t=8, b=32),
            paper_bgcolor=t["surface"], plot_bgcolor=t["surface"], font=dict(color=t["text"], size=12),
            xaxis=dict(title="RSS (MB)", gridcolor=t["border"], zeroline=False),
            yaxis=dict(showgrid=False), uirevision="live",
        )
        st.plotly_chart(fig, key="mem_chart", config={"displayModeBar": False}, use_container_width=True)

def tab_incidents():
    inc = st.session_state.incidents
    if not inc:
        st.info("No incidents in this session. Alerts are logged here when a threshold is crossed.")
        return
    pill = {"Critical": "crit", "Warning": "warn", "Info": "info"}
    rows = [[i["time"], f'<span class="sod-pill {pill[i["sev"]]}">{i["sev"]}</span>',
             html.escape(i["title"]), html.escape(i["cause"]), html.escape(i["detail"])] for i in inc]
    st.markdown(table_html(["Time", "Severity", "Alert", "Root cause", "Detail"], rows), unsafe_allow_html=True)
    st.caption(f"{len(inc)} event(s) this session.")

def live_view(badge_slot):
    n = sample()
    if n is None:
        st.warning("Waiting for the first snapshot from the collector.")
        return
    t = THEMES[st.session_state.theme]
    badge_slot.markdown(f'<div style="text-align:right"><span class="sod-pill info">Snapshot: {fmt_time(n["ts"])}</span></div>', unsafe_allow_html=True)

    alerts = compute_alerts(n)
    log_incidents(alerts, n["ts"])
    score, status = health_score(n, alerts)

    render_header(n, score, status)
    msg = st.session_state.pop("flash", None)
    if msg:
        getattr(st, msg[0])(msg[1])
    if alerts and status != "Healthy":
        render_alert(alerts[0], t)
    render_kpis(n)

    tabs = st.tabs(["Overview", "Processes", "Memory", "Incidents"])
    with tabs[0]:
        tab_overview(n, t)
    with tabs[1]:
        tab_processes(n)
    with tabs[2]:
        tab_memory(n, t)
    with tabs[3]:
        tab_incidents()

init_state()

st.sidebar.subheader("Controls")
st.sidebar.radio("Theme", ["Dark", "Light"], horizontal=True, key="theme")
st.sidebar.divider()
auto = st.sidebar.toggle("Auto-refresh live stream", value=True, key="auto")
st.sidebar.slider("Sampling interval (s)", 1, 10, 2, key="interval", disabled=not auto)
st.sidebar.button("Refresh now", use_container_width=True)

st.markdown(theme_css(THEMES[st.session_state.theme]), unsafe_allow_html=True)

live_area = st.container()
ai_area = st.container()

with ai_area:
    st.markdown("### AI OS Doctor")
    h1, h2 = st.columns([3, 2], vertical_alignment="center")
    h1.caption("Ask about the current system snapshot. Answers are plain text only.")
    badge_slot = h2.empty()
    quick = None
    for col, (label, text) in zip(st.columns(4), QUICK_PROMPTS):
        if col.button(label, key=f"quick_{label}", use_container_width=True):
            quick = text
    history_box = st.container(height=360, border=True)

with live_area:
    run_every = st.session_state.interval if auto else None
    st.fragment(run_every=run_every)(live_view)(badge_slot)

typed = st.chat_input("Ask AI OS Doctor about the live snapshot...")
prompt = typed or quick or st.session_state.pop("pending_prompt", None)

chat = st.session_state.chat
with history_box:
    if not chat and not prompt:
        st.caption("No messages yet. Pick a diagnostic above or type a question below.")
    for m in chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
    if prompt:
        chat.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Analyzing the latest snapshot..."):
                try:
                    res = ask_os_assistant(prompt, st.session_state.snapshot or get_system_snapshot())
                    answer = f"{res['reply']}\n\n*— {res['source']}*" if isinstance(res, dict) else str(res)
                except Exception as exc:
                    answer = f"The assistant could not answer: {exc}"
            st.markdown(answer)
        chat.append({"role": "assistant", "content": answer})
        del chat[:-60]
