from python_backend.collector import collect_system_metrics
from python_backend.analyzer import analyze_metrics
from python_backend.safety import validate_process_action, terminate_process


def get_system_snapshot() -> dict:
    """Collect live /proc telemetry via C and return analyzed system health."""
    raw = collect_system_metrics()
    return analyze_metrics(raw)


def request_process_stop(pid: int, confirmed: bool = False, force: bool = False) -> dict:
    """Validate and optionally terminate a process with mandatory confirmation."""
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
        }

    result = terminate_process(pid, processes, force=force)
    return {
        "status": "terminated" if result["success"] else "error",
        "message": result["message"],
    }


if __name__ == "__main__":
    snap = get_system_snapshot()
    print("=== System Snapshot ===")
    print(f"Health: {snap['health_status']} | CPU: {snap['cpu']['usage_percent']}% | RAM: {snap['memory']['ram_percent']}%")
    print("Test blocking PID 1:", request_process_stop(1, confirmed=True))
    print("Test invalid PID -5:", request_process_stop(-5, confirmed=True))
