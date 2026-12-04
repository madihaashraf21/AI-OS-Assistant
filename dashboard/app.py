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
    page_title="Smart OS Doctor — AI Linux Monitor",
    page_icon="🖥️",
    layout="wide",
)

if "history" not in st.session_state:
    st.session_state.history = deque(maxlen=150)
if "last_sample_ts" not in st.session_state:
    st.session_state.last_sample_ts = None
if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = [
        {
            "role": "assistant",
            "content": "Hello! I am **Smart OS Doctor** powered by **Google Gemini** and live `/proc` telemetry. Ask me *'Why is my system slow?'*, *'Are there any zombie processes?'*, or *'stop PID 1234'*.",
        }
    ]
if "pending_stop" not in st.session_state:
    st.session_state.pending_stop = None
if "pending_zombie_action" not in st.session_state:
    st.session_state.pending_zombie_action = None

with st.sidebar:
    st.header("Telemetry Controls")
    auto_refresh = st.toggle("Auto-Refresh Live Stream", value=True)
    refresh_interval = st.slider("Refresh Interval (sec)", min_value=1, max_value=10, value=2)
    if st.button("Manual Refresh Now", use_container_width=True):
        st.rerun()

run_every = refresh_interval if auto_refresh else None


@st.fragment(run_every=run_every)
def render_live_telemetry():
    snapshot = get_system_snapshot(interval=float(refresh_interval))
    st.session_state.latest_snapshot = snapshot
    cpu = snapshot["cpu"]
    mem = snapshot["memory"]
    proc_sum = snapshot["process_summary"]

    sample_ts = snapshot.get("timestamp_ms", int(time.time() * 1000))
    sample_time_str = datetime.fromtimestamp(sample_ts / 1000.0).strftime("%H:%M:%S")

    # De-duplicate chart points by collector sample timestamp
    if st.session_state.last_sample_ts != sample_ts:
        st.session_state.last_sample_ts = sample_ts
        st.session_state.history.append({
            "time": sample_time_str,
            "cpu": cpu["usage_percent"],
            "ram": mem["ram_percent"],
            "ctxt": cpu["context_switches_per_sec"],
        })

    stale_badge = " | ⚠️ **Collector Stale**" if snapshot.get("is_stale") else ""
    st.title("🖥️ Smart OS Doctor — AI Linux Monitor & Process Manager")
    st.caption(
        f"Streaming C (`/proc`) + pidfd Safety + Google Gemini | "
        f"Uptime: **{round(snapshot['uptime_seconds'] / 60, 1)} mins** | "
        f"Health: **{snapshot['health_status']}** | "
        f"Sample: **{sample_time_str}**{stale_badge}"
    )

    for alert in snapshot["alerts"]:
        if alert["level"] == "critical":
            st.error(f"🚨 **{alert['title']}:** {alert['detail']}")
        elif alert["level"] == "warning":
            st.warning(f"⚠️ **{alert['title']}:** {alert['detail']}")
        else:
            st.info(f"ℹ️ **{alert['title']}:** {alert['detail']}")

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("CPU Usage", f"{cpu['usage_percent']}%", f"EWMA {cpu.get('ewma_percent', cpu['usage_percent'])}% | {cpu['context_switches_per_sec']} ctxt/s", delta_color="off")
    m2.metric("RAM Usage", f"{mem['ram_percent']}%", f"{mem['used_mb']} / {mem['total_mb']} MB", delta_color="off")
    m3.metric("Swap Usage", f"{mem['swap_percent']}%", f"{mem['swap_used_mb']} / {mem['swap_total_mb']} MB", delta_color="off")
    m4.metric("Active Processes", f"{proc_sum['total']}", f"Running: {proc_sum['running']} | Sleeping: {proc_sum['sleeping']}", delta_color="off")
    m5.metric("Zombie Processes (Z)", f"{proc_sum['zombie']}", "Parent Action Needed" if proc_sum["zombie"] > 0 else "Clean", delta_color="off")

    st.divider()

    st.subheader("📊 Live Kernel Resource Trends (Collector Timestamps)")
    hist_df = pd.DataFrame(list(st.session_state.history))
    if not hist_df.empty:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=hist_df["time"], y=hist_df["cpu"], mode="lines", name="CPU %", line=dict(color="#ef4444", width=2)))
        fig.add_trace(go.Scatter(x=hist_df["time"], y=hist_df["ram"], mode="lines", name="RAM %", line=dict(color="#3b82f6", width=2)))
        fig.update_layout(
            height=260,
            uirevision="live",
            margin=dict(l=10, r=10, t=20, b=10),
            yaxis=dict(range=[0, 100], title="Utilization (%)"),
            xaxis=dict(title="Collector Time"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig, use_container_width=True)

    if snapshot["zombies"]:
        st.subheader("🧟 Zombie Processes Detected — Parent Remediation")
        for z in snapshot["zombies"]:
            zc1, zc2, zc3 = st.columns([2.2, 1.2, 1.2])
            with zc1:
                st.warning(f"Zombie **{z['name']}** (PID `{z['pid']}`) — Parent: **{z['parent_name']}** (PPID `{z['ppid']}`)")
            with zc2:
                if st.button(f"Send SIGCHLD to parent ({z['ppid']})", key=f"sigchld_{z['pid']}", use_container_width=True):
                    res = request_zombie_parent_action(z["pid"], action="sigchld", confirmed=False)
                    if res["status"] == "blocked":
                        st.error(res["message"])
                    else:
                        st.session_state.pending_zombie_action = {
                            "zombie_pid": z["pid"],
                            "action": "sigchld",
                            "start_time": res["start_time"],
                            "token": res["token"],
                            "message": res["message"],
                        }
            with zc3:
                if st.button(f"Terminate parent ({z['ppid']})", key=f"termparent_{z['pid']}", use_container_width=True):
                    res = request_zombie_parent_action(z["pid"], action="terminate", confirmed=False)
                    if res["status"] == "blocked":
                        st.error(res["message"])
                    else:
                        st.session_state.pending_zombie_action = {
                            "zombie_pid": z["pid"],
                            "action": "terminate",
                            "start_time": res["start_time"],
                            "token": res["token"],
                            "message": res["message"],
                        }

    if st.session_state.pending_zombie_action:
        pz = st.session_state.pending_zombie_action
        st.warning(f"⚠️ **Confirm Parent Signal:** {pz['message']}")
        zy, zn = st.columns(2)
        with zy:
            if st.button("✅ Confirm Parent Action", use_container_width=True):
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
            if st.button("❌ Cancel Parent Action", use_container_width=True):
                st.session_state.pending_zombie_action = None

    st.subheader("⚙️ Top Resource-Consuming Processes (`/proc/[pid]`)")
    top_df = pd.DataFrame(snapshot["top_memory_processes"])[
        ["pid", "ppid", "name", "state", "cpu_percent", "rss_mb", "ram_percent", "threads", "nice"]
    ]
    top_df.columns = ["PID", "PPID", "Process Name", "State", "CPU %", "RAM (MB)", "RAM %", "Threads", "Nice"]
    st.dataframe(top_df, use_container_width=True, hide_index=True)

    st.subheader("🛡️ Safe Process Control (`pidfd_send_signal` Guard)")
    c_pid, c_sig, c_btn = st.columns([1.5, 1.5, 1.2])
    with c_pid:
        target_pid = st.number_input("Enter Target PID", min_value=1, step=1, value=int(top_df.iloc[0]["PID"]))
    with c_sig:
        sig_choice = st.selectbox("Signal Type", ["SIGTERM (15) - Graceful", "SIGKILL (9) - Force"])
    with c_btn:
        st.write("")
        st.write("")
        if st.button("Request Stop", type="primary", use_container_width=True):
            res = request_process_stop(int(target_pid), confirmed=False)
            if res["status"] == "blocked":
                st.error(res["message"])
                st.session_state.pending_stop = None
            elif res["status"] == "confirmation_required":
                st.session_state.pending_stop = {
                    "pid": int(target_pid),
                    "force": "SIGKILL" in sig_choice,
                    "start_time": res["start_time"],
                    "token": res["token"],
                    "message": res["message"],
                }

    if st.session_state.pending_stop:
        pending = st.session_state.pending_stop
        st.warning(f"⚠️ **Confirmation Required:** {pending['message']}")
        b_yes, b_no = st.columns(2)
        with b_yes:
            if st.button("✅ Confirm & Execute pidfd_send_signal", use_container_width=True):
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
        with b_no:
            if st.button("❌ Cancel", use_container_width=True):
                st.session_state.pending_stop = None


left_col, right_col = st.columns([1.35, 1])

with left_col:
    render_live_telemetry()

with right_col:
    st.subheader("🤖 Smart OS Doctor (Gemini AI)")
    q1, q2 = st.columns(2)
    quick_prompt = None
    with q1:
        if st.button("🐢 Why is system slow?", use_container_width=True):
            quick_prompt = "Why is my system slow right now?"
        if st.button("🧟 Check Zombie processes", use_container_width=True):
            quick_prompt = "Are there any zombie processes?"
    with q2:
        if st.button("🧠 Analyze RAM & Swap", use_container_width=True):
            quick_prompt = "Analyze my RAM and Swap memory usage"
        if st.button("⚡ CPU & Context Switches", use_container_width=True):
            quick_prompt = "Explain current CPU load, threads, and context switching"

    chat_container = st.container(height=480)
    with chat_container:
        for msg in st.session_state.chat_messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

    user_input = st.chat_input("Ask about CPU, RAM, zombies, or 'stop PID <number>'...")
    active_query = quick_prompt or user_input

    if active_query:
        st.session_state.chat_messages.append({"role": "user", "content": active_query})
        current_snap = st.session_state.get("latest_snapshot") or get_system_snapshot()
        with st.spinner("Gemini is analyzing sanitized /proc telemetry..."):
            ai_out = ask_os_assistant(active_query, current_snap)
        reply_full = f"{ai_out['reply']}\n\n*— Powered by {ai_out['source']}*"
        st.session_state.chat_messages.append({"role": "assistant", "content": reply_full})

        if ai_out.get("stop_target"):
            target = ai_out["stop_target"]
            check = request_process_stop(target["pid"], confirmed=False)
            if check["status"] == "blocked":
                st.session_state.chat_messages.append({"role": "assistant", "content": f"🛡️ **Safety Block:** {check['message']}"})
            elif check["status"] == "confirmation_required":
                st.session_state.pending_stop = {
                    "pid": target["pid"],
                    "force": False,
                    "start_time": check["start_time"],
                    "token": check["token"],
                    "message": check["message"],
                }
        st.rerun()
