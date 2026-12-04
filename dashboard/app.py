import sys
import time
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from python_backend.main import get_system_snapshot, request_process_stop
from ai.assistant import ask_os_assistant

st.set_page_config(
    page_title="Smart OS Doctor — AI Linux Monitor",
    page_icon="🖥️",
    layout="wide",
)

if "history" not in st.session_state:
    st.session_state.history = []
if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = [
        {
            "role": "assistant",
            "content": "Hello! I am **Smart OS Doctor** powered by **Google Gemini** and live Linux `/proc` telemetry. Ask me anything like *'Why is my system slow?'*, *'Are there any zombie processes?'*, or *'Stop PID 1234'*.",
        }
    ]
if "pending_stop" not in st.session_state:
    st.session_state.pending_stop = None

snapshot = get_system_snapshot()
cpu = snapshot["cpu"]
mem = snapshot["memory"]
proc_sum = snapshot["process_summary"]

st.session_state.history.append({
    "time": time.strftime("%H:%M:%S"),
    "cpu": cpu["usage_percent"],
    "ram": mem["ram_percent"],
    "ctxt": cpu["context_switches_per_sec"],
})
st.session_state.history = st.session_state.history[-30:]

# Header
col_title, col_refresh = st.columns([4, 1])
with col_title:
    st.title("🖥️ Smart OS Doctor — AI Linux Monitor & Process Manager")
    st.caption(
        f"Hybrid C (`/proc` Telemetry) + Python IPC + Google Gemini | "
        f"Uptime: **{round(snapshot['uptime_seconds'] / 60, 1)} mins** | "
        f"System Health: **{snapshot['health_status']}**"
    )
with col_refresh:
    st.write("")
    if st.button("🔄 Refresh Telemetry", use_container_width=True):
        st.rerun()

# Alerts Banner
for alert in snapshot["alerts"]:
    if alert["level"] == "critical":
        st.error(f"🚨 **{alert['title']}:** {alert['detail']}")
    elif alert["level"] == "warning":
        st.warning(f"⚠️ **{alert['title']}:** {alert['detail']}")
    else:
        st.info(f"ℹ️ **{alert['title']}:** {alert['detail']}")

# Top KPI Metrics
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("CPU Usage", f"{cpu['usage_percent']}%", f"{cpu['context_switches_per_sec']} ctxt/s")
m2.metric("RAM Usage", f"{mem['ram_percent']}%", f"{mem['used_mb']} / {mem['total_mb']} MB")
m3.metric("Swap Usage", f"{mem['swap_percent']}%", f"{mem['swap_used_mb']} / {mem['swap_total_mb']} MB")
m4.metric("Active Processes", f"{proc_sum['total']}", f"Running: {proc_sum['running']} | Sleeping: {proc_sum['sleeping']}")
m5.metric("Zombie Processes (Z)", f"{proc_sum['zombie']}", "Needs Parent Inspection" if proc_sum["zombie"] > 0 else "Clean")

st.divider()

# Main Layout
left_col, right_col = st.columns([1.35, 1])

with left_col:
    st.subheader("📊 Live Kernel Resource Trends")
    hist_df = pd.DataFrame(st.session_state.history)

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=hist_df["time"], y=hist_df["cpu"], mode="lines+markers", name="CPU %", line=dict(color="#ef4444", width=2)))
    fig.add_trace(go.Scatter(x=hist_df["time"], y=hist_df["ram"], mode="lines+markers", name="RAM %", line=dict(color="#3b82f6", width=2)))
    fig.update_layout(
        height=260,
        margin=dict(l=10, r=10, t=20, b=10),
        yaxis=dict(range=[0, 100], title="Utilization (%)"),
        xaxis=dict(title="Time"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig, use_container_width=True)

    st.subheader("⚙️ Top Resource-Consuming Processes (`/proc/[pid]`)")
    top_df = pd.DataFrame(snapshot["top_memory_processes"])[
        ["pid", "ppid", "name", "state", "rss_mb", "ram_percent", "threads", "priority", "nice"]
    ]
    top_df.columns = ["PID", "PPID", "Process Name", "State", "RAM (MB)", "RAM %", "Threads", "Priority", "Nice"]
    st.dataframe(top_df, use_container_width=True, hide_index=True)

    st.subheader("🛡️ Safe Process Control (`kill()` System Call)")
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
                    "message": res["message"],
                }

    if st.session_state.pending_stop:
        pending = st.session_state.pending_stop
        st.warning(f"⚠️ **Confirmation Required:** {pending['message']}")
        b_yes, b_no = st.columns(2)
        with b_yes:
            if st.button("✅ Confirm & Execute kill()", use_container_width=True):
                exec_res = request_process_stop(pending["pid"], confirmed=True, force=pending["force"])
                if exec_res["status"] == "terminated":
                    st.success(exec_res["message"])
                else:
                    st.error(exec_res["message"])
                st.session_state.pending_stop = None
                time.sleep(0.5)
                st.rerun()
        with b_no:
            if st.button("❌ Cancel", use_container_width=True):
                st.session_state.pending_stop = None
                st.rerun()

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

    chat_container = st.container(height=420)
    with chat_container:
        for msg in st.session_state.chat_messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

    user_input = st.chat_input("Ask about CPU, RAM, zombies, or 'stop PID <number>'...")
    active_query = quick_prompt or user_input

    if active_query:
        st.session_state.chat_messages.append({"role": "user", "content": active_query})
        with st.spinner("Gemini is analyzing live /proc telemetry..."):
            ai_out = ask_os_assistant(active_query, snapshot)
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
                    "message": check["message"],
                }

        st.rerun()
