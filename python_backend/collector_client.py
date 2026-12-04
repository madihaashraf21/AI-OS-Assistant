import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional, Dict, Any

BASE_DIR = Path(__file__).resolve().parent.parent
C_BINARY = BASE_DIR / "c_collector" / "monitor"
C_SOURCE = BASE_DIR / "c_collector" / "monitor.c"


def _ensure_binary():
    if not C_BINARY.exists():
        subprocess.run(
            ["gcc", "-Wall", "-O2", str(C_SOURCE), "-o", str(C_BINARY)],
            check=True,
        )


def _one_shot_collect() -> Dict[str, Any]:
    """Fallback single-shot execution of the C collector."""
    _ensure_binary()
    res = subprocess.run(
        [str(C_BINARY)],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    return json.loads(res.stdout)


class StreamingCollectorClient:
    """Maintains a persistent C collector process in --stream mode with automatic fallback."""

    def __init__(self, interval: float = 2.0):
        self.interval = interval
        self._proc: Optional[subprocess.Popen] = None
        self._latest: Optional[Dict[str, Any]] = None
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self):
        if self._running and self._proc and self._proc.poll() is None:
            return
        _ensure_binary()
        self._running = True
        self._proc = subprocess.Popen(
            [str(C_BINARY), "--stream", "--interval", str(self.interval)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def _reader_loop(self):
        assert self._proc is not None and self._proc.stdout is not None
        for line in self._proc.stdout:
            if not self._running:
                break
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                with self._lock:
                    self._latest = parsed
            except json.JSONDecodeError:
                continue

    def get_latest(self) -> Dict[str, Any]:
        """Return latest streamed snapshot, or fallback to one-shot subprocess."""
        if not self._running or not self._proc or self._proc.poll() is not None:
            try:
                self.start()
            except Exception:
                return _one_shot_collect()

        deadline = time.time() + self.interval + 1.2
        while time.time() < deadline:
            with self._lock:
                if self._latest is not None:
                    return self._latest
            time.sleep(0.1)

        return _one_shot_collect()


_client_instance: Optional[StreamingCollectorClient] = None


def get_streamed_metrics(interval: float = 2.0) -> Dict[str, Any]:
    global _client_instance
    if _client_instance is None:
        _client_instance = StreamingCollectorClient(interval=interval)
        _client_instance.start()
    return _client_instance.get_latest()
