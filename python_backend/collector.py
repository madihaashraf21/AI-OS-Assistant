import json
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
C_BINARY = BASE_DIR / "c_collector" / "monitor"
C_SOURCE = BASE_DIR / "c_collector" / "monitor.c"


def ensure_binary():
    """Compile monitor.c automatically if the binary is missing."""
    if not C_BINARY.exists():
        subprocess.run(
            ["gcc", "-Wall", "-O2", str(C_SOURCE), "-o", str(C_BINARY)],
            check=True,
        )


def collect_system_metrics() -> dict:
    """Execute the C collector via IPC (subprocess) and parse JSON output."""
    ensure_binary()
    result = subprocess.run(
        [str(C_BINARY)],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    return json.loads(result.stdout)


if __name__ == "__main__":
    data = collect_system_metrics()
    print(f"Uptime: {data['uptime_seconds']}s | CPU: {data['cpu']['usage_percent']}% | Processes: {data['process_summary']['total']}")
