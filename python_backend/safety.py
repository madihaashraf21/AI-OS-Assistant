import errno
import os
import secrets
import signal
import time
from typing import Dict, Any, Optional, Set

CRITICAL_EXE_PREFIXES = (
    "/usr/lib/systemd/",
    "/lib/systemd/",
    "/sbin/",
    "/usr/sbin/",
)

CRITICAL_EXE_BASENAMES = {
    "systemd", "init", "gnome-shell", "Xorg", "Xwayland",
    "dbus-daemon", "sshd", "NetworkManager", "pipewire", "wireplumber",
}

# One-time confirmation tokens: token -> {"pid", "start_time", "action", "expires_at"}
_PENDING_TOKENS: Dict[str, Dict[str, Any]] = {}


def _get_protected_process_tree(processes: list, extra_pids: Optional[Set[int]] = None) -> Set[int]:
    """Protect self, parent shell/ancestors, and collector child processes."""
    protected: Set[int] = {1, 2, os.getpid(), os.getppid()}
    if extra_pids:
        protected.update(extra_pids)

    ppid_map = {p["pid"]: p.get("ppid", 0) for p in processes}
    curr = os.getpid()
    for _ in range(15):
        parent = ppid_map.get(curr, 0)
        if parent <= 1:
            break
        protected.add(parent)
        curr = parent

    # Also protect any children of our process (e.g., c_collector/monitor)
    my_pid = os.getpid()
    for p in processes:
        if p.get("ppid") == my_pid:
            protected.add(p["pid"])

    return protected


def _inspect_proc_security(pid: int) -> Dict[str, Any]:
    """Read live UID, /proc/[pid]/exe, flags (PF_KTHREAD), and start_time."""
    info: Dict[str, Any] = {"exists": False, "uid": None, "exe": "", "is_kthread": False, "start_time": None}
    try:
        st = os.stat(f"/proc/{pid}")
        info["uid"] = st.st_uid
        info["exists"] = True
    except OSError:
        return info

    try:
        info["exe"] = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        info["exe"] = ""

    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as f:
            line = f.read()
        rparen = line.rfind(")")
        if rparen != -1 and rparen + 2 < len(line):
            fields = line[rparen + 2 :].split()
            flags = int(fields[6]) if len(fields) > 6 else 0
            info["is_kthread"] = bool(flags & 0x00200000)
            info["start_time"] = int(fields[19]) if len(fields) > 19 else None
    except (OSError, ValueError):
        info["exists"] = False

    return info


def issue_confirmation_token(pid: int, start_time: int, action: str, ttl_sec: float = 30.0) -> str:
    """Issue a one-time, time-limited token bound to (pid, start_time, action)."""
    now = time.time()
    expired = [k for k, v in _PENDING_TOKENS.items() if v["expires_at"] < now]
    for k in expired:
        _PENDING_TOKENS.pop(k, None)

    token = secrets.token_urlsafe(16)
    _PENDING_TOKENS[token] = {
        "pid": pid,
        "start_time": start_time,
        "action": action,
        "expires_at": now + ttl_sec,
    }
    return token


def consume_confirmation_token(token: Optional[str], pid: int, start_time: int, action: str) -> Optional[str]:
    """Validate and consume a one-time token; returns error string if invalid."""
    if not token or token not in _PENDING_TOKENS:
        return "Invalid or already-used confirmation token. Please request the action again."
    entry = _PENDING_TOKENS.pop(token)
    if time.time() > entry["expires_at"]:
        return "Confirmation expired (30s limit). Please request the action again."
    if entry["pid"] != pid or entry["start_time"] != start_time or entry["action"] != action:
        return "Confirmation mismatch: target process or action changed."
    return None


def validate_process_action(pid: int, processes: list, extra_protected_pids: Optional[Set[int]] = None) -> Dict[str, Any]:
    """Validate process eligibility using kernel flags, UID, exe path, process tree, and start_time."""
    if not isinstance(pid, int) or pid <= 0:
        return {"allowed": False, "reason": f"Invalid PID: {pid}. Must be a positive integer."}

    protected_pids = _get_protected_process_tree(processes, extra_protected_pids)
    if pid in protected_pids:
        return {"allowed": False, "reason": f"Blocked: PID {pid} belongs to the protected OS or Smart OS Doctor process tree."}

    proc = next((p for p in processes if p["pid"] == pid), None)
    if not proc:
        return {"allowed": False, "reason": f"Process PID {pid} was not found (already exited)."}

    sec = _inspect_proc_security(pid)
    if not sec["exists"] or sec["start_time"] is None:
        return {"allowed": False, "reason": f"Process PID {pid} exited before validation completed."}

    if sec["is_kthread"] or proc.get("is_kthread") == 1 or proc.get("ppid") == 2:
        return {"allowed": False, "reason": f"Blocked: PID {pid} is a kernel thread (PF_KTHREAD)."}

    if sec["uid"] == 0 or (sec["uid"] is not None and sec["uid"] != os.getuid()):
        return {"allowed": False, "reason": f"Blocked: PID {pid} is owned by UID {sec['uid']} (root or another user)."}

    exe_path = sec["exe"]
    exe_base = os.path.basename(exe_path)
    if any(exe_path.startswith(pfx) for pfx in CRITICAL_EXE_PREFIXES) or exe_base in CRITICAL_EXE_BASENAMES:
        return {"allowed": False, "reason": f"Blocked: Executable '{exe_path or proc['name']}' is a protected system binary."}

    if proc.get("state") == "Z":
        ppid = proc.get("ppid", 0)
        return {
            "allowed": False,
            "reason": (
                f"Process '{proc['name']}' (PID {pid}) is a Zombie (Z) and cannot be killed directly. "
                f"Use parent remediation on PPID {ppid} instead."
            ),
        }

    recorded_start = proc.get("start_time")
    if recorded_start and sec["start_time"] != recorded_start:
        return {"allowed": False, "reason": f"TOCTOU Guard: PID {pid} was reused by another process."}

    return {
        "allowed": True,
        "process": proc,
        "start_time": sec["start_time"],
        "reason": f"Process '{proc['name']}' (PID {pid}) verified.",
    }


def _send_signal_via_pidfd(pid: int, expected_start_time: int, sig: int) -> Dict[str, Any]:
    """Open a race-free pidfd, verify start_time, and deliver signal via pidfd_send_signal."""
    fd = -1
    try:
        fd = os.pidfd_open(pid, 0)
        sec = _inspect_proc_security(pid)
        if not sec["exists"] or sec["start_time"] != expected_start_time:
            return {"success": False, "message": f"TOCTOU Race Prevented: PID {pid} identity changed after pidfd_open."}
        signal.pidfd_send_signal(fd, sig)
        return {"success": True, "message": "Signal delivered via race-free pidfd."}
    except ProcessLookupError:
        return {"success": False, "message": f"Process PID {pid} already exited (ESRCH)."}
    except PermissionError:
        return {"success": False, "message": f"Permission denied (EPERM) signaling PID {pid}."}
    except OSError as e:
        if e.errno == errno.ESRCH:
            return {"success": False, "message": f"Process PID {pid} already exited (ESRCH)."}
        if e.errno == errno.EPERM:
            return {"success": False, "message": f"Permission denied (EPERM) signaling PID {pid}."}
        return {"success": False, "message": f"OS signal error: {e.strerror}"}
    finally:
        if fd >= 0:
            os.close(fd)


def terminate_process(
    pid: int,
    processes: list,
    force: bool = False,
    expected_start_time: Optional[int] = None,
    token: Optional[str] = None,
    extra_protected_pids: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    check = validate_process_action(pid, processes, extra_protected_pids)
    if not check["allowed"]:
        return {"success": False, "message": check["reason"]}

    start_time = expected_start_time or check["start_time"]
    action_key = "sigkill" if force else "sigterm"
    tok_err = consume_confirmation_token(token, pid, start_time, action_key)
    if tok_err:
        return {"success": False, "message": tok_err}

    sig = signal.SIGKILL if force else signal.SIGTERM
    sig_name = "SIGKILL (9)" if force else "SIGTERM (15)"
    res = _send_signal_via_pidfd(pid, start_time, sig)
    if res["success"]:
        return {"success": True, "message": f"Sent {sig_name} to '{check['process']['name']}' (PID {pid}) via pidfd."}
    return res


def handle_zombie_parent(
    zombie_pid: int,
    processes: list,
    action: str = "sigchld",
    expected_start_time: Optional[int] = None,
    token: Optional[str] = None,
    extra_protected_pids: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    zombie = next((p for p in processes if p["pid"] == zombie_pid and p.get("state") == "Z"), None)
    if not zombie:
        return {"success": False, "message": f"Zombie PID {zombie_pid} already reaped (ESRCH)."}

    ppid = zombie.get("ppid", 0)
    check = validate_process_action(ppid, processes, extra_protected_pids)
    if not check["allowed"]:
        return {"success": False, "message": f"Parent protection: {check['reason']}"}

    start_time = expected_start_time or check["start_time"]
    action_key = f"zombie_{action}"
    tok_err = consume_confirmation_token(token, ppid, start_time, action_key)
    if tok_err:
        return {"success": False, "message": tok_err}

    sig = signal.SIGCHLD if action == "sigchld" else signal.SIGTERM
    sig_label = "SIGCHLD (17)" if action == "sigchld" else "SIGTERM (15)"
    res = _send_signal_via_pidfd(ppid, start_time, sig)
    if res["success"]:
        return {
            "success": True,
            "message": f"Sent {sig_label} to parent '{check['process']['name']}' (PPID {ppid}) via pidfd.",
        }
    return res
