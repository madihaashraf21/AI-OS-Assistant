from typing import Optional
from python_backend.collector_client import get_streamed_metrics
from python_backend.analyzer import analyze_metrics
from python_backend.safety import (
    validate_process_action,
    terminate_process,
    handle_zombie_parent,
    issue_confirmation_token,
)


def get_system_snapshot(interval: float = 2.0) -> dict:
    raw = get_streamed_metrics(interval=interval)
    return analyze_metrics(raw)


def request_process_stop(
    pid: int,
    confirmed: bool = False,
    force: bool = False,
    expected_start_time: Optional[int] = None,
    token: Optional[str] = None,
) -> dict:
    snapshot = get_system_snapshot()
    processes = snapshot["all_processes"]
    extra_pids = {snapshot["collector_pid"]} if snapshot.get("collector_pid") else None

    validation = validate_process_action(pid, processes, extra_protected_pids=extra_pids)
    if not validation["allowed"]:
        return {"status": "blocked", "message": validation["reason"]}

    start_time = validation["start_time"]
    action_key = "sigkill" if force else "sigterm"

    if not confirmed:
        proc = validation["process"]
        tok = issue_confirmation_token(pid, start_time, action_key)
        return {
            "status": "confirmation_required",
            "message": f"Stopping '{proc['name']}' (PID {pid}, RAM: {round(proc['rss_kb']/1024, 2)} MB) will close it immediately. Unsaved work may be lost.",
            "process": proc,
            "start_time": start_time,
            "token": tok,
        }

    result = terminate_process(
        pid,
        processes,
        force=force,
        expected_start_time=expected_start_time or start_time,
        token=token,
        extra_protected_pids=extra_pids,
    )
    return {
        "status": "terminated" if result["success"] else "error",
        "message": result["message"],
    }


def request_zombie_parent_action(
    zombie_pid: int,
    action: str = "sigchld",
    confirmed: bool = False,
    expected_start_time: Optional[int] = None,
    token: Optional[str] = None,
) -> dict:
    snapshot = get_system_snapshot()
    processes = snapshot["all_processes"]
    extra_pids = {snapshot["collector_pid"]} if snapshot.get("collector_pid") else None

    zombie = next((p for p in processes if p["pid"] == zombie_pid and p.get("state") == "Z"), None)
    if not zombie:
        return {"status": "blocked", "message": f"Zombie PID {zombie_pid} not found (already reaped)."}

    ppid = zombie.get("ppid", 0)
    validation = validate_process_action(ppid, processes, extra_protected_pids=extra_pids)
    if not validation["allowed"]:
        return {"status": "blocked", "message": f"Parent blocked: {validation['reason']}"}

    start_time = validation["start_time"]
    action_key = f"zombie_{action}"

    if not confirmed:
        tok = issue_confirmation_token(ppid, start_time, action_key)
        if action == "sigchld":
            warn_msg = (
                f"Send SIGCHLD (17) to parent '{validation['process']['name']}' (PPID {ppid}). "
                f"Note: This only reaps Zombie PID {zombie_pid} if the parent has a SIGCHLD handler calling wait()."
            )
        else:
            warn_msg = (
                f"WARNING: Terminating parent '{validation['process']['name']}' (PPID {ppid}) will also kill ALL other child processes of PPID {ppid} "
                f"before systemd (PID 1) adopts and reaps Zombie PID {zombie_pid}."
            )
        return {
            "status": "confirmation_required",
            "message": warn_msg,
            "ppid": ppid,
            "start_time": start_time,
            "token": tok,
        }

    result = handle_zombie_parent(
        zombie_pid,
        processes,
        action=action,
        expected_start_time=expected_start_time or start_time,
        token=token,
        extra_protected_pids=extra_pids,
    )
    return {
        "status": "completed" if result["success"] else "error",
        "message": result["message"],
    }
