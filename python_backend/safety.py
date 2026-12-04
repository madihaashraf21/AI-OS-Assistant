import os
import signal
from typing import Dict, Any

CRITICAL_PROCESS_NAMES = {
    "systemd",
    "init",
    "kthreadd",
    "gnome-shell",
    "xorg",
    "xwayland",
    "dbus-daemon",
    "sshd",
    "networkmanager",
    "systemd-journald",
    "systemd-udevd",
    "systemd-logind",
    "pulseaudio",
    "pipewire",
    "bash",
    "zsh",
    "streamlit",
}


def validate_process_action(pid: int, processes: list) -> Dict[str, Any]:
    """Validate whether a PID exists and is safe to terminate."""
    if not isinstance(pid, int) or pid <= 0:
        return {"allowed": False, "reason": f"Invalid PID: {pid}. Must be a positive integer."}

    if pid in (1, 2) or pid == os.getpid():
        return {"allowed": False, "reason": f"PID {pid} is a protected core/self process and cannot be terminated."}

    proc = next((p for p in processes if p["pid"] == pid), None)
    if not proc:
        return {"allowed": False, "reason": f"Process with PID {pid} was not found (it may have already exited)."}

    name_lower = proc.get("name", "").lower()
    if name_lower in CRITICAL_PROCESS_NAMES or proc.get("ppid") == 2:
        return {
            "allowed": False,
            "reason": f"Blocked: '{proc['name']}' (PID {pid}) is a critical OS/system process.",
        }

    if proc.get("state") == "Z":
        return {
            "allowed": False,
            "reason": (
                f"Process '{proc['name']}' (PID {pid}) is a Zombie (Z) process — it has already terminated. "
                f"To clean it up, inspect or restart its parent process (PPID {proc.get('ppid')})."
            ),
        }

    return {
        "allowed": True,
        "process": proc,
        "reason": f"Process '{proc['name']}' (PID {pid}) is eligible for safe termination.",
    }


def terminate_process(pid: int, processes: list, force: bool = False) -> Dict[str, Any]:
    """Send SIGTERM (or SIGKILL if force=True) after passing all safety checks."""
    check = validate_process_action(pid, processes)
    if not check["allowed"]:
        return {"success": False, "message": check["reason"]}

    sig = signal.SIGKILL if force else signal.SIGTERM
    sig_name = "SIGKILL (9)" if force else "SIGTERM (15)"

    try:
        os.kill(pid, sig)
        return {
            "success": True,
            "message": f"Sent {sig_name} to '{check['process']['name']}' (PID {pid}).",
        }
    except ProcessLookupError:
        return {"success": False, "message": f"Process PID {pid} no longer exists."}
    except PermissionError:
        return {
            "success": False,
            "message": f"Permission denied to terminate PID {pid}. It belongs to root or another user.",
        }
    except Exception as e:
        return {"success": False, "message": f"System call failed: {str(e)}"}
