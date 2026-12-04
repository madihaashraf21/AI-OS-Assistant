import json
import subprocess
import threading
import time
from typing import Optional, Dict, Any

from python_backend.collector import C_BINARY, ensure_binary, collect_system_metrics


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
        ensure_binary()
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
                return collect_system_metrics()

        # Wait briefly on initial startup if no line arrived yet
        deadline = time.time() + 2.5
        while time.time() < deadline:
            with self._lock:
                if self._latest is not None:
                    return self._latest
            time.sleep(0.1)

        return collect_system_metrics()


_client_instance: Optional[StreamingCollectorClient] = None


def get_streamed_metrics(interval: float = 2.0) -> Dict[str, Any]:
    global _client_instance
    if _client_instance is None:
        _client_instance = StreamingCollectorClient(interval=interval)
        _client_instance.start()
    return _client_instance.get_latest()
