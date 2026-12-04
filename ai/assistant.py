import os
import re
import requests
from typing import Dict, Any, Optional
from dotenv import load_dotenv

load_dotenv()


def build_telemetry_context(snapshot: Dict[str, Any]) -> str:
    """Summarize live OS snapshot into compact context for Gemini."""
    cpu = snapshot["cpu"]
    mem = snapshot["memory"]
    proc_sum = snapshot["process_summary"]
    top_procs = snapshot["top_memory_processes"][:5]

    top_lines = "\n".join(
        f"  - PID {p['pid']} ({p['name']}): State={p['state']}, RAM={p['rss_mb']} MB ({p['ram_percent']}%), Threads={p['threads']}, Priority={p['priority']}, Nice={p['nice']}"
        for p in top_procs
    )

    zombie_info = "None"
    if snapshot["zombies"]:
        zombie_info = ", ".join(
            f"PID {z['pid']} ({z['name']}, Parent PPID {z['ppid']} - {z['parent_name']})"
            for z in snapshot["zombies"]
        )

    alerts_info = "None"
    if snapshot["alerts"]:
        alerts_info = "; ".join(f"[{a['level'].upper()}] {a['title']}: {a['detail']}" for a in snapshot["alerts"])

    return (
        f"System Health: {snapshot['health_status']} | Uptime: {round(snapshot['uptime_seconds'] / 60, 1)} mins\n"
        f"CPU Usage: {cpu['usage_percent']}% | Context Switches/sec: {cpu['context_switches_per_sec']}\n"
        f"RAM: {mem['used_mb']} MB / {mem['total_mb']} MB ({mem['ram_percent']}%) | Swap: {mem['swap_used_mb']} MB / {mem['swap_total_mb']} MB ({mem['swap_percent']}%)\n"
        f"Processes: Total={proc_sum['total']}, Running={proc_sum['running']}, Sleeping={proc_sum['sleeping']}, Zombie={proc_sum['zombie']}\n"
        f"Zombie Details: {zombie_info}\n"
        f"Active Alerts: {alerts_info}\n"
        f"Top 5 Memory Processes:\n{top_lines}"
    )


def detect_stop_intent(user_query: str, processes: list) -> Optional[Dict[str, Any]]:
    """Detect if the user is asking to stop/kill a specific PID or process name."""
    q = user_query.lower().strip()
    action_words = ("kill", "stop", "terminate", "close", "end", "band")
    if not any(word in q for word in action_words):
        return None

    pid_match = re.search(r"\bpid\s*[:#]?\s*(\d+)\b|\b(\d{2,7})\b", q)
    if pid_match:
        pid_str = pid_match.group(1) or pid_match.group(2)
        pid = int(pid_str)
        proc = next((p for p in processes if p["pid"] == pid), None)
        return {"pid": pid, "name": proc["name"] if proc else f"PID {pid}"}

    for p in processes:
        pname = p["name"].lower()
        if len(pname) >= 3 and pname in q:
            return {"pid": p["pid"], "name": p["name"]}

    return None


def _call_gemini_api(system_prompt: str, user_prompt: str) -> Dict[str, Any]:
    """Call Google Gemini API with automatic fallback across fast models if one returns 503."""
    load_dotenv(override=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    primary_model = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview").strip()

    if not api_key:
        return {"ok": False, "error": "GEMINI_API_KEY missing in .env"}

    candidate_models = []
    for m in [primary_model, "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite-preview", "gemini-3-flash-preview", "gemini-2.5-flash-lite"]:
        if m and m not in candidate_models:
            candidate_models.append(m)

    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 1024},
    }

    last_error = "Unknown error"
    for model in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                return {"ok": True, "text": text, "model": model}
            last_error = f"HTTP {resp.status_code} ({model})"
        except Exception as e:
            last_error = str(e)

    return {"ok": False, "error": last_error}


def _offline_fallback(snapshot: Dict[str, Any]) -> str:
    """Emergency offline response if internet is disconnected during demo."""
    cpu = snapshot["cpu"]
    mem = snapshot["memory"]
    top_proc = snapshot["top_memory_processes"][0] if snapshot["top_memory_processes"] else {"name": "N/A", "pid": 0, "rss_mb": 0}
    return (
        f"**System Health: {snapshot['health_status']}** — CPU is at **{cpu['usage_percent']}%** "
        f"({cpu['context_switches_per_sec']} context switches/sec) and RAM is at **{mem['ram_percent']}%** "
        f"({mem['used_mb']} MB / {mem['total_mb']} MB). Top consumer: **{top_proc['name']}** (PID `{top_proc['pid']}`, `{top_proc['rss_mb']} MB`)."
    )


def ask_os_assistant(user_query: str, snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Generate an AI response grounded in live /proc telemetry using Google Gemini."""
    stop_target = detect_stop_intent(user_query, snapshot["all_processes"])
    context = build_telemetry_context(snapshot)

    system_prompt = (
        "You are Smart OS Doctor, an intelligent Linux Operating System diagnostic assistant. "
        "Answer the user's question clearly and concisely using ONLY the live /proc telemetry provided. "
        "Explain OS concepts (CPU scheduling, RAM/Swap, process states R/S/Z, threads, context switches) accurately. "
        "Never invent PIDs or metrics not present in the telemetry."
    )
    user_prompt = f"LIVE SYSTEM TELEMETRY:\n{context}\n\nUSER QUESTION: {user_query}"

    gemini_res = _call_gemini_api(system_prompt, user_prompt)
    if gemini_res["ok"]:
        return {
            "reply": gemini_res["text"],
            "source": f"Google Gemini ({gemini_res['model']})",
            "stop_target": stop_target,
        }

    return {
        "reply": f"{_offline_fallback(snapshot)}\n\n*(API Notice: {gemini_res['error']})*",
        "source": "Offline Fallback",
        "stop_target": stop_target,
    }
