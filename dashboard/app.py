import base64
import random
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import pandas as pd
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
    page_title="Smart OS Doctor — Kernel Observability",
    page_icon=":material/monitor_heart:",
    layout="wide",
    initial_sidebar_state="collapsed",
)


@st.cache_data
def build_3d_os_backdrop_b64() -> str:
    """Generate a clean, deep 3D-perspective kernel telemetry SVG backdrop (zero text overlap)."""
    random.seed(42)
    r = random.random
    svg_css = """
    .grid-line { stroke: rgba(34, 211, 238, 0.11); stroke-width: 1; }
    .horizon-glow { fill: url(#horizonGrad); }
    .ecg-track { fill: none; stroke: rgba(34, 211, 238, 0.10); stroke-width: 2; }
    .ecg-pulse {
        fill: none; stroke: #22D3EE; stroke-width: 2.6; stroke-linecap: round;
        stroke-dasharray: 240 1760; animation: ecgSweep 5.5s linear infinite;
    }
    @keyframes ecgSweep { from { stroke-dashoffset: 240; } to { stroke-dashoffset: -1760; } }
    .node-orb { fill: url(#orbGrad); stroke: rgba(34, 211, 238, 0.55); stroke-width: 1.5; animation: floatOrb 7s ease-in-out infinite; }
    @keyframes floatOrb { 0%, 100% { transform: translateY(0px); } 50% { transform: translateY(-8px); } }
    .edge-line { stroke: rgba(148, 163, 184, 0.22); stroke-width: 1.2; stroke-dasharray: 4 4; }
    .core-tile { fill: rgba(34, 211, 238, 0.14); stroke: rgba(34, 211, 238, 0.35); stroke-width: 1; animation: corePulse ease-in-out infinite; }
    @keyframes corePulse { 0%, 100% { opacity: 0.25; } 50% { opacity: 0.85; } }
    .bus-pkt { animation: busFlow 5s linear infinite; }
    @keyframes busFlow { 0% { transform: translateX(0); opacity: 0; } 15% { opacity: 0.85; } 85% { opacity: 0.85; } 100% { transform: translateX(460px); opacity: 0; } }
    @media (prefers-reduced-motion: reduce) { * { animation: none !important; } }
    """
    s = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice">'
        "<defs>"
        '<radialGradient id="horizonGrad" cx="50%" cy="22%" r="60%">'
        '<stop offset="0%" stop-color="#22D3EE" stop-opacity="0.14"/>'
        '<stop offset="55%" stop-color="#6366F1" stop-opacity="0.05"/>'
        '<stop offset="100%" stop-color="#0B0F17" stop-opacity="0"/>'
        "</radialGradient>"
        '<radialGradient id="orbGrad" cx="35%" cy="30%" r="70%">'
        '<stop offset="0%" stop-color="#22D3EE" stop-opacity="0.45"/>'
        '<stop offset="100%" stop-color="#121826" stop-opacity="0.9"/>'
        "</radialGradient>"
        '<filter id="softGlow"><feGaussianBlur stdDeviation="4"/></filter>'
        "</defs>"
        f"<style>{svg_css}</style>"
        '<rect width="1600" height="900" class="horizon-glow"/>'
    )

    # 3D Perspective Floor Grid (bottom third)
    vanish_x, vanish_y = 800, 460
    for i in range(-10, 11):
        bottom_x = 800 + i * 145
        s += f'<line class="grid-line" x1="{vanish_x}" y1="{vanish_y}" x2="{bottom_x}" y2="900"/>'
    for row in [530, 585, 650, 725, 810, 895]:
        s += f'<line class="grid-line" x1="0" y1="{row}" x2="1600" y2="{row}"/>'

    # Subtle Kernel Heartbeat (ECG) across mid-background
    ecg = (
        "M0 460 H340 l14 -28 l14 28 H430 l12 22 l18 -130 l18 165 l12 -57 "
        "H580 q26 -40 52 0 H980 l14 -28 l14 28 H1070 l12 22 l18 -130 l18 165 l12 -57 H1600"
    )
    s += (
        f'<path class="ecg-track" d="{ecg}"/>'
        f'<path class="ecg-pulse" pathLength="2000" d="{ecg}" filter="url(#softGlow)"/>'
        f'<path class="ecg-pulse" pathLength="2000" d="{ecg}"/>'
    )

    # 3D-shaded Process Tree Orbs (top-right ambient zone)
    edges = [(1390, 95, 1310, 165), (1390, 95, 1470, 165), (1310, 165, 1265, 235), (1310, 165, 1355, 235)]
    for x1, y1, x2, y2 in edges:
        s += f'<line class="edge-line" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}"/>'
    for idx, (cx, cy) in enumerate([(1390, 95), (1310, 165), (1470, 165), (1265, 235), (1355, 235)]):
        s += f'<circle class="node-orb" cx="{cx}" cy="{cy}" r="14" style="animation-delay:{idx*0.6:.1f}s"/>'

    # Isometric-style Core & Page Frame Matrices (bottom corners)
    for i in range(8):
        x = 1230 + (i % 4) * 56
        y = 735 + (i // 4) * 44
        s += f'<rect class="core-tile" x="{x}" y="{y}" width="46" height="34" rx="7" style="animation-duration:{1.8+r()*2.5:.1f}s;animation-delay:-{r()*2:.1f}s"/>'

    for i in range(12):
        x = 110 + (i % 6) * 38
        y = 735 + (i // 6) * 44
        s += f'<rect class="core-tile" x="{x}" y="{y}" width="30" height="34" rx="6" style="animation-duration:{2.2+r()*3:.1f}s;animation-delay:-{r()*3:.1f}s"/>'

    # Kernel Run-Queue Bus Packets
    s += '<line class="edge-line" x1="570" y1="815" x2="1030" y2="815"/>'
    for idx, col in enumerate(["#22D3EE", "#818CF8", "#22C55E"]):
        s += f'<rect class="bus-pkt" x="570" y="809" width="32" height="12" rx="6" fill="{col}" style="animation-delay:{idx*1.6:.1f}s"/>'

    s += "</svg>"
    return base64.b64encode(s.encode()).decode()


# Inject Design System CSS ONCE outside the run_every fragment (prevents entrance animation flicker)
st.markdown(
    f"""
    <style>
    :root {{
        --bg-base: #0B0F17;
        --card-bg: rgba(18, 24, 38, 0.74);
        --card-border: rgba(255, 255, 255, 0.08);
        --accent: #22D3EE;
        --green: #22C55E;
        --amber: #F59E0B;
        --red: #EF4444;
    }}

    .stApp {{
        background-color: var(--bg-base);
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        font-variant-numeric: tabular-nums;
    }}

    [data-testid="stHeader"], [data-testid="stAppViewContainer"] {{
        background: transparent;
    }}

    /* 3D Perspective OS Scene Backdrop */
    .stApp::before {{
        content: "";
        position: fixed;
        inset: 0;
        z-index: 0;
        pointer-events: none;
        opacity: 0.9;
        background: url("data:image/svg+xml;base64,{build_3d_os_backdrop_b64()}") center/cover no-repeat;
    }}

    /* Soft Vignette so foreground cards stay razor-sharp */
    .stApp::after {{
        content: "";
        position: fixed;
        inset: 0;
        z-index: 0;
        pointer-events: none;
        background: radial-gradient(ellipse at 50% 35%, rgba(11,15,23,0.28) 0%, rgba(11,15,23,0.88) 100%);
    }}

    .block-container, section[data-testid="stSidebar"] {{
        position: relative;
        z-index: 1;
        padding-top: 1.4rem !important;
    }}

    /* Static Entrance Animation (only runs once on initial load, outside fragment) */
    @keyframes fadeSlideUp {{
        from {{ opacity: 0; transform: translateY(12px); }}
        to {{ opacity: 1; transform: translateY(0); }}
    }}

    .hero-shell {{
        animation: fadeSlideUp 0.55s cubic-bezier(0.16, 1, 0.3, 1) both;
        background: linear-gradient(135deg, rgba(18, 24, 38, 0.85) 0%, rgba(15, 23, 42, 0.68) 100%);
        border: 1px solid rgba(255, 255, 255, 0.09);
        border-top: 1px solid rgba(34, 211, 238, 0.28);
        border-radius: 16px;
        padding: 18px 24px;
        backdrop-filter: blur(16px);
        box-shadow: 0 18px 40px -15px rgba(0, 0, 0, 0.65);
        margin-bottom: 14px;
    }}

    /* 3D Glassmorphic KPI Cards */
    .kpi-card {{
        background: var(--card-bg);
        border: 1px solid var(--card-border);
        border-top: 1px solid rgba(255, 255, 255, 0.14);
        border-radius: 14px;
        padding: 14px 16px 10px 16px;
        backdrop-filter: blur(14px);
        box-shadow: 0 12px 28px -10px rgba(0, 0, 0, 0.6);
        transition: transform 0.28s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.3s ease, box-shadow 0.3s ease;
    }}
    .kpi-card:hover {{
        transform: translateY(-4px) scale(1.01);
        border-color: rgba(34, 211, 238, 0.42);
        box-shadow: 0 18px 34px -10px rgba(34, 211, 238, 0.16);
    }}
    .kpi-label {{
        color: #94A3B8;
        font-size: 0.78rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        margin-bottom: 4px;
    }}
    .kpi-val {{
        color: #F8FAFC;
        font-size: 1.55rem;
        font-weight: 700;
        line-height: 1.15;
    }}
    .kpi-sub {{
        font-size: 0.78rem;
        margin-top: 4px;
        font-weight: 500;
    }}

    /* Pulsing LIVE Beacon */
    @keyframes pulseBeacon {{
        0%, 100% {{ transform: scale(1); opacity: 1; box-shadow: 0 0 0 0 rgba(34, 197, 94, 0.6); }}
        50% {{ transform: scale(1.15); opacity: 0.85; box-shadow: 0 0 0 6px rgba(34, 197, 94, 0); }}
    }}
    .live-dot {{
        display: inline-block;
        width: 9px;
        height: 9px;
        border-radius: 50%;
        background: #22C55E;
        margin-right: 7px;
        animation: pulseBeacon 2s infinite;
    }}

    /* Alert Card with Slow Red Glow ONLY when Critical */
    @keyframes criticalGlow {{
        0%, 100% {{ box-shadow: 0 0 0 1px rgba(239, 68, 68, 0.45), 0 8px 24px rgba(239, 68, 68, 0.14); }}
        50% {{ box-shadow: 0 0 0 1px rgba(239, 68, 68, 0.85), 0 8px 32px rgba(239, 68, 68, 0.30); }}
    }}
    .alert-card {{
        background: rgba(18, 24, 38, 0.84);
        border-radius: 14px;
        padding: 14px 18px;
        backdrop-filter: blur(14px);
        margin-bottom: 12px;
        transition: all 0.4s ease;
    }}
    .alert-critical {{
        border: 1px solid rgba(239, 68, 68, 0.65);
        animation: criticalGlow 2.8s ease-in-out infinite;
    }}
    .alert-warning {{
        border: 1px solid rgba(245, 158, 11, 0.5);
    }}

    /* Clean Tabs Styling */
    .stTabs [data-baseweb="tab-list"] {{
        gap: 8px;
        background: rgba(18, 24, 38, 0.65);
        padding: 6px;
        border-radius: 12px;
        border: 1px solid rgba(255, 255, 255, 0.06);
    }}
    .stTabs [data-baseweb="tab"] {{
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}

    @media (prefers-reduced-motion: reduce) {{
        *, *::before, *::after {{
            animation: none !important;
            transition: none !important;
        }}
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

# Session State Initialization
if "history" not in st.session_state:
    st.session_state.history = deque(maxlen=150)
if "incidents" not in st.session_state:
    st.session_state.incidents = deque(maxlen=50)
if "last_sample_ts" not in st.session_state:
    st.session_state.last_sample_ts = None
if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = [
        {
            "role": "assistant",
            "content": "Hello! I am **Smart OS Doctor** grounded in live `/proc` telemetry. Ask me *'Why is CPU high?'*, *'Check zombie processes'*, or *'stop PID 1234'*.",
        }
    ]
if "pending_stop" not in st.session_state:
    st.session_state.pending_stop = None
if "pending_zombie_action" not in st.session_state:
    st.session_state.pending_zombie_action = None
if "queued_ai_prompt" not in st.session_state:
    st.session_state.queued_ai_prompt = None

# Sidebar Controls
with st.sidebar:
    st.markdown("### :material/tune: Telemetry Controls")
    auto_refresh = st.toggle("Auto-Refresh Live Stream", value=True)
    refresh_interval = st.slider("Sampling Interval (sec)", min_value=1, max_value=10, value=2)
    if st.button(":material/refresh: Refresh Now", use_container_width=True):
        st.rerun()

run_every = refresh_interval if auto_refresh else None


def compute_health_score(snapshot: dict) -> int:
    cpu = snapshot["cpu"].get("ewma_percent", snapshot["cpu"]["usage_percent"])
    ram = snapshot["memory"]["ram_percent"]
    swap = snapshot["memory"]["swap_percent"]
    zombies = snapshot["process_summary"]["zombie"]
    score = 100.0
    score -= max(0.0, (cpu - 25.0) * 0.55)
    score -= max(0.0, (ram - 45.0) * 0.50)
    score -= swap * 0.25
    score -= zombies * 8.0
    return int(max(5, min(100, round(score))))


def render_health_gauge_svg(score: int, status: str) -> str:
    color = "#22C55E" if status == "Healthy" else ("#F59E0B" if status == "Warning" else "#EF4444")
    radius = 32
    circumference = 2 * 3.14159 * radius
    offset = circumference * (1 - score / 100.0)
    return f"""
    <div style="display:flex;align-items:center;gap:14px;justify-content:flex-end;">
        <div style="text-align:right;">
            <div style="font-size:0.75rem;color:#94A3B8;text-transform:uppercase;letter-spacing:0.06em;">Health Score</div>
            <span style="display:inline-block;margin-top:4px;padding:3px 10px;border-radius:999px;font-size:0.78rem;font-weight:700;background:{color}22;color:{color};border:1px solid {color}66;">
                {status.upper()}
            </span>
        </div>
        <svg width="82" height="82" viewBox="0 0 82 82">
            <circle cx="41" cy="41" r="{radius}" fill="none" stroke="rgba(255,255,255,0.09)" stroke-width="7"/>
            <circle cx="41" cy="41" r="{radius}" fill="none" stroke="{color}" stroke-width="7"
                    stroke-dasharray="{circumference:.1f}" stroke-dashoffset="{offset:.1f}"
                    stroke-linecap="round" transform="rotate(-90 41 41)"
                    style="transition: stroke-dashoffset 0.6s ease, stroke 0.4s ease;"/>
            <text x="41" y="46" text-anchor="middle" fill="#F8FAFC" font-size="18" font-weight="700">{score}</text>
        </svg>
    </div>
    """


def build_sparkline_svg(values: list, color: str) -> str:
    if len(values) < 2:
        return '<svg width="100%" height="26"></svg>'
    recent = values[-24:]
    vmin, vmax = min(recent), max(recent)
    span = (vmax - vmin) if (vmax - vmin) > 0.5 else 1.0
    pts = []
    for i, v in enumerate(recent):
        x = (i / (len(recent) - 1)) * 140
        y = 24 - ((v - vmin) / span) * 20
        pts.append(f"{x:.1f},{y:.1f}")
    poly = " ".join(pts)
    return f"""
    <svg width="100%" height="26" viewBox="0 0 140 26" preserveAspectRatio="none" style="margin-top:6px;display:block;">
        <polyline fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="{poly}"/>
    </svg>
    """


def get_60s_delta(history_list: list, key: str, current_val: float, invert_good: bool = True):
    """Compare current value against ~60s ago; return (text, color)."""
    if len(history_list) < 15:
        return "— Baseline", "#94A3B8"
    target_idx = max(0, len(history_list) - 30)
    past_val = history_list[target_idx].get(key, current_val)
    diff = round(current_val - past_val, 1)
    if abs(diff) < 0.5:
        return "● Steady (60s)", "#94A3B8"
    arrow = "▲" if diff > 0 else "▼"
    is_worse = (diff > 0) if invert_good else (diff < 0)
    color = "#EF4444" if is_worse else "#22C55E"
    return f"{arrow} {abs(diff)} vs 60s ago", color


@st.fragment(run_every=run_every)
def render_live_observatory():
    snapshot = get_system_snapshot(interval=float(refresh_interval))
    st.session_state.latest_snapshot = snapshot
    cpu = snapshot["cpu"]
    mem = snapshot["memory"]
    proc_sum = snapshot["process_summary"]

    sample_ts = snapshot.get("timestamp_ms", int(time.time() * 1000))
    sample_time_str = datetime.fromtimestamp(sample_ts / 1000.0).strftime("%H:%M:%S")

    if st.session_state.last_sample_ts != sample_ts:
        st.session_state.last_sample_ts = sample_ts
        st.session_state.history.append({
            "time": sample_time_str,
            "cpu": cpu["usage_percent"],
            "ram": mem["ram_percent"],
            "swap": mem["swap_percent"],
            "ctxt": cpu["context_switches_per_sec"],
            "procs": proc_sum["total"],
            "zombies": proc_sum["zombie"],
        })
        for a in snapshot["alerts"]:
            st.session_state.incidents.appendleft({
                "time": sample_time_str,
                "level": a["level"].upper(),
                "title": a["title"],
                "detail": a["detail"],
                "cause": f"{a.get('cause_name', 'System')} (PID {a.get('cause_pid', '-')})",
            })

    hist_list = list(st.session_state.history)
    health_score = compute_health_score(snapshot)

    # Top Command Header
    st.markdown('<div class="hero-shell">', unsafe_allow_html=True)
    h_left, h_right = st.columns([2.2, 1])
    with h_left:
        st.markdown(
            f"""
            <div style="display:flex;align-items:center;gap:10px;">
                <span style="font-size:1.75rem;font-weight:800;color:#F8FAFC;letter-spacing:-0.02em;">Smart OS Doctor</span>
                <span style="font-size:0.75rem;font-weight:700;padding:3px 10px;border-radius:999px;background:rgba(34,211,238,0.14);color:#22D3EE;border:1px solid rgba(34,211,238,0.35);">
                    <span class="live-dot"></span>LIVE STREAM
                </span>
            </div>
            <div style="color:#94A3B8;font-size:0.9rem;margin-top:4px;">
                Real-time Linux <code>/proc</code> kernel telemetry, <code>pidfd</code> process safety &amp; Gemini diagnostics
                &nbsp;•&nbsp; Uptime: <strong style="color:#E2E8F0;">{round(snapshot['uptime_seconds']/60, 1)}m</strong>
                &nbsp;•&nbsp; Updated: <strong style="color:#22D3EE;">{sample_time_str}</strong>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with h_right:
        st.markdown(render_health_gauge_svg(health_score, snapshot["health_status"]), unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # Compact Cause-Driven Alert Card (Replaces Bare Red Banner)
    if snapshot["alerts"]:
        primary = snapshot["alerts"][0]
        sev_cls = "alert-critical" if primary["level"] == "critical" else "alert-warning"
        badge_col = "#EF4444" if primary["level"] == "critical" else "#F59E0B"
        cause_pid = primary.get("cause_pid", 0)
        cause_name = primary.get("cause_name", "System")

        st.markdown(
            f"""
            <div class="alert-card {sev_cls}">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                    <div>
                        <span style="font-weight:800;color:{badge_col};text-transform:uppercase;font-size:0.78rem;letter-spacing:0.05em;">
                            ● {primary['level']} ALERT
                        </span>
                        <span style="color:#F8FAFC;font-weight:700;font-size:1rem;margin-left:8px;">{primary['title']}</span>
                        <div style="color:#CBD5E1;font-size:0.86rem;margin-top:3px;">{primary['detail']}</div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if cause_pid and cause_pid > 2:
            ac1, ac2, ac3 = st.columns([1.2, 1.2, 3])
            with ac1:
                if st.button(f":material/psychology: Explain {cause_name}", key="alert_explain_btn", use_container_width=True):
                    st.session_state.queued_ai_prompt = f"Explain why {cause_name} (PID {cause_pid}) is causing {primary['title']} and what I should do."
                    st.rerun(scope="app")
            with ac2:
                if st.button(f":material/stop_circle: Stop Safely ({cause_pid})", key="alert_stop_btn", use_container_width=True):
                    res = request_process_stop(int(cause_pid), confirmed=False)
                    if res["status"] == "blocked":
                        st.error(res["message"])
                    elif res["status"] == "confirmation_required":
                        st.session_state.pending_stop = {
                            "pid": int(cause_pid),
                            "force": False,
                            "start_time": res["start_time"],
                            "token": res["token"],
                            "message": res["message"],
                        }

    # Confirmation Banners (Global inside fragment so user can confirm immediately)
    if st.session_state.pending_stop:
        pending = st.session_state.pending_stop
        st.warning(f"**Confirm Process Termination:** {pending['message']}")
        cy, cn = st.columns(2)
        with cy:
            if st.button(":material/check_circle: Confirm & Execute pidfd_send_signal", use_container_width=True):
                exec_res = request_process_stop(
                    pending["pid"],
                    confirmed=True,
                    force=pending["force"],
                    expected_start_time=pending.get("start_time"),
                    token=pending.get("token"),
                )
                if exec_res["status"] == "terminated":
                    st.success(exec_res["message"])
                else:
                    st.error(exec_res["message"])
                st.session_state.pending_stop = None
        with cn:
            if st.button(":material/cancel: Cancel", use_container_width=True):
                st.session_state.pending_stop = None

    if st.session_state.pending_zombie_action:
        pz = st.session_state.pending_zombie_action
        st.warning(f"**Confirm Parent Signal:** {pz['message']}")
        zy, zn = st.columns(2)
        with zy:
            if st.button(":material/check_circle: Confirm Parent Action", use_container_width=True):
                exec_res = request_zombie_parent_action(
                    pz["zombie_pid"],
                    action=pz["action"],
                    confirmed=True,
                    expected_start_time=pz["start_time"],
                    token=pz["token"],
                )
                if exec_res["status"] == "completed":
                    st.success(exec_res["message"])
                else:
                    st.error(exec_res["message"])
                st.session_state.pending_zombie_action = None
        with zn:
            if st.button(":material/cancel: Cancel Parent Action", use_container_width=True):
                st.session_state.pending_zombie_action = None

    # 6 Glassmorphic KPI Cards with Sparklines & Real 60s Deltas
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    cpu_delta_txt, cpu_delta_col = get_60s_delta(hist_list, "cpu", cpu["usage_percent"], invert_good=True)
    ram_delta_txt, ram_delta_col = get_60s_delta(hist_list, "ram", mem["ram_percent"], invert_good=True)
    swap_delta_txt, swap_delta_col = get_60s_delta(hist_list, "swap", mem["swap_percent"], invert_good=True)
    ctxt_delta_txt, ctxt_delta_col = get_60s_delta(hist_list, "ctxt", cpu["context_switches_per_sec"], invert_good=True)

    kpis = [
        (c1, "CPU Load", f"{cpu['usage_percent']}%", cpu_delta_txt, cpu_delta_col, [x["cpu"] for x in hist_list], "#22D3EE"),
        (c2, "RAM Used", f"{mem['ram_percent']}%", ram_delta_txt, ram_delta_col, [x["ram"] for x in hist_list], "#818CF8"),
        (c3, "Swap Used", f"{mem['swap_percent']}%", swap_delta_txt, swap_delta_col, [x["swap"] for x in hist_list], "#F59E0B"),
        (c4, "Ctx Switches/s", f"{cpu['context_switches_per_sec']:,}", ctxt_delta_txt, ctxt_delta_col, [x["ctxt"] for x in hist_list], "#38BDF8"),
        (c5, "Processes", f"{proc_sum['total']}", f"● {proc_sum['running']} running", "#22C55E", [x["procs"] for x in hist_list], "#22C55E"),
        (c6, "Zombies (Z)", f"{proc_sum['zombie']}", "● Action needed" if proc_sum["zombie"] > 0 else "● Clean state", "#EF4444" if proc_sum["zombie"] > 0 else "#22C55E", [x["zombies"] for x in hist_list], "#EF4444"),
    ]
    for col, title, val, sub, sub_col, spark_vals, spark_col in kpis:
        with col:
            st.markdown(
                f"""
                <div class="kpi-card">
                    <div class="kpi-label">{title}</div>
                    <div class="kpi-val">{val}</div>
                    <div class="kpi-sub" style="color:{sub_col};">{sub}</div>
                    {build_sparkline_svg(spark_vals, spark_col)}
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.write("")

    # Navigation Tabs (Clean, Spacious, Non-Cramped)
    tab_overview, tab_procs, tab_mem, tab_incidents = st.tabs([
        ":material/monitoring: Overview",
        ":material/account_tree: Processes",
        ":material/memory: Memory",
        ":material/history: Incidents",
    ])

    with tab_overview:
        st.markdown("#### :material/show_chart: Live Kernel Resource Timeline (Sliding Window)")
        hist_df = pd.DataFrame(hist_list)
        if not hist_df.empty:
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=hist_df["time"], y=hist_df["cpu"], mode="lines", name="CPU %",
                line=dict(color="#22D3EE", width=2.2), fill="tozeroy", fillcolor="rgba(34, 211, 238, 0.12)"
            ))
            fig.add_trace(go.Scatter(
                x=hist_df["time"], y=hist_df["ram"], mode="lines", name="RAM %",
                line=dict(color="#818CF8", width=2.2), fill="tozeroy", fillcolor="rgba(129, 140, 248, 0.10)"
            ))
            fig.add_hline(y=80, line_dash="dash", line_color="rgba(239, 68, 68, 0.55)", annotation_text="80% Threshold")
            fig.update_layout(
                height=310,
                uirevision="live",
                paper_bgcolor="rgba(18,24,38,0.55)",
                plot_bgcolor="rgba(11,15,23,0.45)",
                font=dict(color="#CBD5E1"),
                margin=dict(l=16, r=16, t=32, b=16),
                hovermode="x unified",
                yaxis=dict(range=[0, 100], gridcolor="rgba(255,255,255,0.06)", title="Utilization (%)"),
                xaxis=dict(gridcolor="rgba(255,255,255,0.04)", title="Collector Timestamp"),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            st.plotly_chart(fig, use_container_width=True)

        if snapshot["zombies"]:
            st.markdown("#### :material/warning: Zombie Process Remediation")
            for z in snapshot["zombies"]:
                zc1, zc2, zc3 = st.columns([2.4, 1.1, 1.1])
                with zc1:
                    st.warning(f"Zombie **{z['name']}** (PID `{z['pid']}`) — Parent: **{z['parent_name']}** (PPID `{z['ppid']}`)")
                with zc2:
                    if st.button(f"Send SIGCHLD ({z['ppid']})", key=f"sigchld_{z['pid']}", use_container_width=True):
                        res = request_zombie_parent_action(z["pid"], action="sigchld", confirmed=False)
                        if res["status"] == "blocked":
                            st.error(res["message"])
                        else:
                            st.session_state.pending_zombie_action = {
                                "zombie_pid": z["pid"], "action": "sigchld",
                                "start_time": res["start_time"], "token": res["token"], "message": res["message"],
                            }
                with zc3:
                    if st.button(f"Terminate Parent ({z['ppid']})", key=f"termparent_{z['pid']}", use_container_width=True):
                        res = request_zombie_parent_action(z["pid"], action="terminate", confirmed=False)
                        if res["status"] == "blocked":
                            st.error(res["message"])
                        else:
                            st.session_state.pending_zombie_action = {
                                "zombie_pid": z["pid"], "action": "terminate",
                                "start_time": res["start_time"], "token": res["token"], "message": res["message"],
                            }

    with tab_procs:
        st.markdown("#### :material/list_alt: Process Explorer & Safe `pidfd` Control")
        f1, f2 = st.columns([2, 1])
        with f1:
            search_term = st.text_input("Search by process name or PID", placeholder="e.g. firefox, python3, 4521...")
        with f2:
            state_filter = st.selectbox("Filter by State", ["All", "R (Running)", "S (Sleeping)", "Z (Zombie)", "I (Idle)"])

        all_df = pd.DataFrame(snapshot["all_processes"])
        if not all_df.empty:
            all_df["rss_mb"] = (all_df["rss_kb"] / 1024.0).round(2)
            total_mem_kb = max(1, snapshot["memory"]["total_mb"] * 1024.0)
            all_df["ram_percent"] = ((all_df["rss_kb"] / total_mem_kb) * 100.0).round(2)

            if search_term.strip():
                q = search_term.strip().lower()
                all_df = all_df[
                    all_df["name"].str.lower().str.contains(q, na=False) | all_df["pid"].astype(str).str.contains(q)
                ]
            if state_filter != "All":
                code = state_filter[0]
                all_df = all_df[all_df["state"] == code]

            view_df = all_df[["pid", "ppid", "name", "state", "cpu_percent", "ram_percent", "rss_mb", "threads", "nice"]].head(50)
            st.dataframe(
                view_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "pid": st.column_config.NumberColumn("PID", format="%d"),
                    "ppid": st.column_config.NumberColumn("PPID", format="%d"),
                    "name": "Process",
                    "state": "State",
                    "cpu_percent": st.column_config.ProgressColumn("CPU %", min_value=0, max_value=100, format="%.1f%%"),
                    "ram_percent": st.column_config.ProgressColumn("RAM %", min_value=0, max_value=100, format="%.1f%%"),
                    "rss_mb": st.column_config.NumberColumn("RSS (MB)", format="%.1f"),
                    "threads": "Threads",
                    "nice": "Nice",
                },
            )

        st.markdown("##### :material/shield: Safe Process Action")
        p1, p2, p3 = st.columns([1.2, 1.5, 1.3])
        default_pid = int(snapshot["top_memory_processes"][0]["pid"]) if snapshot["top_memory_processes"] else 1
        with p1:
            target_pid = st.number_input("Target PID", min_value=1, step=1, value=default_pid)
        with p2:
            sig_choice = st.selectbox("Signal", ["SIGTERM (15) - Graceful", "SIGKILL (9) - Force"])
        with p3:
            st.write("")
            st.write("")
            if st.button(":material/stop_circle: Request Stop", type="primary", use_container_width=True):
                res = request_process_stop(int(target_pid), confirmed=False)
                if res["status"] == "blocked":
                    st.error(res["message"])
                elif res["status"] == "confirmation_required":
                    st.session_state.pending_stop = {
                        "pid": int(target_pid),
                        "force": "SIGKILL" in sig_choice,
                        "start_time": res["start_time"],
                        "token": res["token"],
                        "message": res["message"],
                    }

    with tab_mem:
        st.markdown("#### :material/memory: RAM & Swap Breakdown")
        mc1, mc2, mc3 = st.columns(3)
        mc1.metric("Physical RAM Used", f"{mem['used_mb']} MB", f"of {mem['total_mb']} MB ({mem['ram_percent']}%)")
        mc2.metric("Available RAM", f"{mem['available_mb']} MB", "Reclaimable + Free")
        mc3.metric("Swap Space Used", f"{mem['swap_used_mb']} MB", f"of {mem['swap_total_mb']} MB ({mem['swap_percent']}%)")

        mem_df = pd.DataFrame(snapshot["top_memory_processes"][:10])
        if not mem_df.empty:
            fig_m = go.Figure(go.Bar(
                x=mem_df["rss_mb"][::-1],
                y=mem_df["name"][::-1] + " (" + mem_df["pid"][::-1].astype(str) + ")",
                orientation="h",
                marker_color="#818CF8",
            ))
            fig_m.update_layout(
                height=320,
                paper_bgcolor="rgba(18,24,38,0.55)",
                plot_bgcolor="rgba(11,15,23,0.45)",
                font=dict(color="#CBD5E1"),
                margin=dict(l=16, r=16, t=24, b=16),
                xaxis=dict(title="Resident Set Size (MB)", gridcolor="rgba(255,255,255,0.06)"),
            )
            st.plotly_chart(fig_m, use_container_width=True)

    with tab_incidents:
        st.markdown("#### :material/history: Severity-Coded Incident Feed")
        inc_list = list(st.session_state.incidents)
        if not inc_list:
            st.success(":material/check_circle: No anomalies or threshold breaches recorded in this session.")
        else:
            st.dataframe(pd.DataFrame(inc_list), use_container_width=True, hide_index=True)


# Render Live Fragment at Top
render_live_observatory()

st.divider()

# Dedicated Full-Width AI Doctor Section (Outside run_every fragment so chat is never interrupted!)
snap_now = st.session_state.get("latest_snapshot")
snap_badge_time = datetime.fromtimestamp(snap_now["timestamp_ms"] / 1000.0).strftime("%H:%M:%S") if snap_now else "--:--:--"

ai_head_l, ai_head_r = st.columns([2.5, 1])
with ai_head_l:
    st.markdown("### :material/smart_toy: AI Doctor — Kernel Diagnostic Copilot")
with ai_head_r:
    st.markdown(
        f'<div style="text-align:right;margin-top:8px;"><span style="font-size:0.78rem;padding:4px 12px;border-radius:999px;background:rgba(34,211,238,0.12);color:#22D3EE;border:1px solid rgba(34,211,238,0.3);">Based on live snapshot • {snap_badge_time}</span></div>',
        unsafe_allow_html=True,
    )

qa1, qa2, qa3, qa4 = st.columns(4)
quick_prompt = st.session_state.pop("queued_ai_prompt", None)
with qa1:
    if st.button(":material/speed: Why is CPU high?", use_container_width=True):
        quick_prompt = "Why is my CPU usage at its current level right now?"
with qa2:
    if st.button(":material/memory: Analyze RAM & Swap", use_container_width=True):
        quick_prompt = "Analyze my current RAM and Swap utilization."
with qa3:
    if st.button(":material/bug_report: Check Zombies", use_container_width=True):
        quick_prompt = "Are there any zombie processes and what should I do?"
with qa4:
    if st.button(":material/swap_horiz: Context Switches", use_container_width=True):
        quick_prompt = "Explain the current context switches per second and scheduler activity."

chat_box = st.container(height=360)
with chat_box:
    for msg in st.session_state.chat_messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

user_input = st.chat_input("Ask Smart OS Doctor about CPU, RAM, zombies, or type 'stop PID <number>'...")
active_query = quick_prompt or user_input

if active_query:
    st.session_state.chat_messages.append({"role": "user", "content": active_query})
    current_snap = st.session_state.get("latest_snapshot") or get_system_snapshot()
    with st.spinner("Gemini is analyzing live /proc telemetry..."):
        ai_out = ask_os_assistant(active_query, current_snap)
    reply_full = f"{ai_out['reply']}\n\n*— {ai_out['source']}*"
    st.session_state.chat_messages.append({"role": "assistant", "content": reply_full})

    if ai_out.get("stop_target"):
        target = ai_out["stop_target"]
        check = request_process_stop(target["pid"], confirmed=False)
        if check["status"] == "blocked":
            st.session_state.chat_messages.append({"role": "assistant", "content": f"**Safety Block:** {check['message']}"})
        elif check["status"] == "confirmation_required":
            st.session_state.pending_stop = {
                "pid": target["pid"],
                "force": False,
                "start_time": check["start_time"],
                "token": check["token"],
                "message": check["message"],
            }
    st.rerun()
