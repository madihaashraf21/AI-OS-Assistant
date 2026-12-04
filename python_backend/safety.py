import os
import signal
from typing import Dict, Any, Optional

CRITICAL_PROCESS_NAMES = {
    "systemd", "init", "kthreadd", "gnome-shell", "xorg", "xwayland",
    "dbus-daemon", "sshd", "networkmanager", "systemd-journald",
    "systemd-udevd", "systemd-logind", "pulseaudio", "pipewire",
    "bash", "zsh", "streamlit",
}


def read_live_start_time(pid: int) -> Optional[int]:
    """Read field 22 (starttime in clock ticks) directly from /proc/[pid]/stat to prevent PID-reuse TOCTOU."""
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as f:
            line = f.read()
        rparen = line.rfind(")")
        if rparen == -1 or rparen + 2 >= len(line):
            return None
        fields = line[rparen + 2 :].split()
        # Field 3 is index 0; field 22 (starttime) is index 19
        return int(fields[19]) if len(fields) > 19 else None
    except (OSError, ValueError):
        return None


def validate_process_action(pid: int, processes: list, allow_zombie_parent: bool = False) -> Dict[str, Any]:
    """Validate whether a PID exists, is safe to signal, and capture its start_time."""
    if not isinstance(pid, int) or pid <= 0:
        return {"allowed": False, "reason": f"Invalid PID: {pid}. Must be a positive integer."}

    if pid in (1, 2) or pid == os.getpid():
        return {"allowed": False, "reason": f"PID {pid} is a protected core/self process and cannot be signaled."}

    proc = next((p for p in processes if p["pid"] == pid), None)
    if not proc:
        return {"allowed": False, "reason": f"Process with PID {pid} was not found (it may have already exited)."}

    name_lower = proc.get("name", "").lower()
    if name_lower in CRITICAL_PROCESS_NAMES or proc.get("ppid") == 2:
        return {
            "allowed": False,
            "reason": f"Blocked: '{proc['name']}' (PID {pid}) is a critical OS/system process.",
        }

    if proc.get("state") == "Z" and not allow_zombie_parent:
        ppid = proc.get("ppid", 0)
        return {
            "allowed": False,
            "reason": (
                f"Process '{proc['name']}' (PID {pid}) is a Zombie (Z) process and cannot be killed directly. "
                f"Use 'Send SIGCHLD to parent' or 'Terminate parent' on PPID {ppid} instead."
            ),
        }

    live_start = read_live_start_time(pid)
    recorded_start = proc.get("start_time")
    if live_start is None:
        return {"allowed": False, "reason": f"Process PID {pid} exited before validation completed."}
    if recorded_start and live_start != recorded_start:
        return {"allowed": False, "reason": f"TOCTOU Guard: PID {pid} was reused by a new process. Action aborted."}

    return {
        "allowed": True,
        "process": proc,
        "start_time": live_start,
        "reason": f"Process '{proc['name']}' (PID {pid}) verified for safe signal delivery.",
    }


def terminate_process(pid: int, processes: list, force: bool = False, expected_start_time: Optional[int] = None) -> Dict[str, Any]:
    """Send SIGTERM/SIGKILL after re-verifying start_time right before os.kill()."""
    check = validate_process_action(pid, processes)
    if not check["allowed"]:
        return {"success": False, "message": check["reason"]}

    target_start = expected_start_time or check["start_time"]
    current_start = read_live_start_time(pid)
    if current_start is None or current_start != target_start:
        return {
            "success": False,
            "message": f"TOCTOU Race Prevented: PID {pid} changed identity before signal was sent.",
        }

    sig = signal.SIGKILL if force else signal.SIGTERM
    sig_name = "SIGKILL (9)" if force else "SIGTERM (15)"

    try:
        os.kill(pid, sig)
        return {"success": True, "message": f"Sent {sig_name} to '{check['process']['name']}' (PID {pid})."}
    except ProcessLookupError:
        return {"success": False, "message": f"Process PID {pid} no longer exists."}
    except PermissionError:
        return {"success": False, "message": f"Permission denied to terminate PID {pid}."}
    except Exception as e:
        return {"success": False, "message": f"System call failed: {str(e)}"}


def handle_zombie_parent(zombie_pid: int, processes: list, action: str = "sigchld", expected_start_time: Optional[int] = None) -> Dict[str, Any]:
    """Safely notify (SIGCHLD) or terminate a zombie's parent process (PPID) with full blacklist & TOCTOU checks."""
    zombie = next((p for p in processes if p["pid"] == zombie_pid and p.get("state") == "Z"), None)
    if not zombie:
        return {"success": False, "message": f"Zombie PID {zombie_pid} no longer exists (already reaped)."}

    ppid = zombie.get("ppid", 0)
    check = validate_process_action(ppid, processes)
    if not check["allowed"]:
        return {"success": False, "message": f"Parent protection: {check['reason']}"}

    target_start = expected_start_time or check["start_time"]
    current_start = read_live_start_time(ppid)
    if current_start is None or current_start != target_start:
        return {"success": False, "message": f"TOCTOU Guard: Parent PID {ppid} changed before signal delivery."}

    sig = signal.SIGCHLD if action == "sigchld" else signal.SIGTERM
    sig_label = "SIGCHLD (17)" if action == "sigchld" else "SIGTERM (15)"

    try:
        os.kill(ppid, sig)
        return {
            "success": True,
            "message": f"Sent {sig_label} to parent '{check['process']['name']}' (PPID {ppid}) of zombie PID {zombie_pid}.",
        }
    except PermissionError:
        return {"success": False, "message": f"Permission denied to signal parent PPID {ppid}."}
    except Exception as e:
        return {"success": False, "message": f"Failed to signal parent PPID {ppid}: {str(e)}"}
