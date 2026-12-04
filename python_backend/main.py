from typing import Optional
from python_backend.collector_client import get_streamed_metrics
from python_backend.analyzer import analyze_metrics
from python_backend.safety import validate_process_action, terminate_process, handle_zombie_parent


def get_system_snapshot(interval: float = 2.0) -> dict:
    """Collect live streamed /proc telemetry and return analyzed system health."""
    raw = get_streamed_metrics(interval=interval)
    return analyze_metrics(raw)


def request_process_stop(pid: int, confirmed: bool = False, force: bool = False, expected_start_time: Optional[int] = None) -> dict:
    """Validate and optionally terminate a process with TOCTOU start_time verification."""
    snapshot = get_system_snapshot()
    processes = snapshot["all_processes"]

    validation = validate_process_action(pid, processes)
    if not validation["allowed"]:
        return {"status": "blocked", "message": validation["reason"]}

    if not confirmed:
        proc = validation["process"]
        return {
            "status": "confirmation_required",
            "message": f"Confirm termination of '{proc['name']}' (PID {pid}, RAM: {round(proc['rss_kb']/1024, 2)} MB)?",
            "process": proc,
            "start_time": validation["start_time"],
        }

    result = terminate_process(pid, processes, force=force, expected_start_time=expected_start_time)
    return {
        "status": "terminated" if result["success"] else "error",
        "message": result["message"],
    }


def request_zombie_parent_action(zombie_pid: int, action: str = "sigchld", confirmed: bool = False, expected_start_time: Optional[int] = None) -> dict:
    """Validate and send SIGCHLD or SIGTERM to a zombie's parent process (PPID)."""
    snapshot = get_system_snapshot()
    processes = snapshot["all_processes"]

    zombie = next((p for p in processes if p["pid"] == zombie_pid and p.get("state") == "Z"), None)
    if not zombie:
        return {"status": "blocked", "message": f"Zombie PID {zombie_pid} not found."}

    ppid = zombie.get("ppid", 0)
    validation = validate_process_action(ppid, processes)
    if not validation["allowed"]:
        return {"status": "blocked", "message": f"Parent blocked: {validation['reason']}"}

    if not confirmed:
        action_desc = "Send SIGCHLD (17)" if action == "sigchld" else "Send SIGTERM (15)"
        return {
            "status": "confirmation_required",
            "message": f"Confirm {action_desc} to parent '{validation['process']['name']}' (PPID {ppid}) of Zombie PID {zombie_pid}?",
            "ppid": ppid,
            "start_time": validation["start_time"],
        }

    result = handle_zombie_parent(zombie_pid, processes, action=action, expected_start_time=expected_start_time)
    return {
        "status": "completed" if result["success"] else "error",
        "message": result["message"],
    }
