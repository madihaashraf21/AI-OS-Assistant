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
    """Fallback single-shot execution of the C collector (takes last JSON object)."""
    _ensure_binary()
    res = subprocess.run(
        [str(C_BINARY)],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    # Single-shot emits warm-up JSON followed by measured JSON
    chunks = [c.strip() for c in res.stdout.strip().split("\n}\n") if c.strip()]
    last_json = chunks[-1] if chunks[-1].endswith("}") else chunks[-1] + "\n}"
    data = json.loads(last_json)
    data["collector_mode"] = "oneshot_fallback"
    data["is_stale"] = False
    return data


class StreamingCollectorClient:
    """Singleton C collector client with backoff restart, stderr drain, and staleness detection."""

    def __init__(self, interval: float = 2.0):
        self.interval = interval
        self._proc: Optional[subprocess.Popen] = None
        self._latest: Optional[Dict[str, Any]] = None
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._restart_failures = 0
        self._next_restart_at = 0.0

    @property
    def collector_pid(self) -> Optional[int]:
        return self._proc.pid if self._proc and self._proc.poll() is None else None

    def start(self):
        if self._running and self._proc and self._proc.poll() is None:
            return
        if time.time() < self._next_restart_at:
            return
        try:
            _ensure_binary()
            self._running = True
            self._proc = subprocess.Popen(
                [str(C_BINARY), "--stream", "--interval", str(self.interval)],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            self._restart_failures = 0
            self._thread = threading.Thread(target=self._reader_loop, daemon=True)
            self._thread.start()
        except Exception:
            self._restart_failures += 1
            backoff = min(30.0, 1.5 ** self._restart_failures)
            self._next_restart_at = time.time() + backoff

    def _reader_loop(self):
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        for line in proc.stdout:
            if not self._running:
                break
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                with self._lock:
                    # Prefer non-warming samples once available
                    if parsed.get("warming_up") and self._latest is not None and not self._latest.get("warming_up"):
                        continue
                    self._latest = parsed
            except json.JSONDecodeError:
                continue

    def get_latest(self) -> Dict[str, Any]:
        if not self._proc or self._proc.poll() is not None:
            self.start()

        deadline = time.time() + 2.5
        while time.time() < deadline:
            with self._lock:
                if self._latest is not None and not self._latest.get("warming_up", False):
                    sample = dict(self._latest)
                    ts_ms = sample.get("timestamp_ms", int(time.time() * 1000))
                    age_sec = max(0.0, (time.time() * 1000.0 - ts_ms) / 1000.0)
                    sample["is_stale"] = age_sec > max(10.0, 4.0 * self.interval)
                    sample["collector_pid"] = self.collector_pid
                    sample["collector_mode"] = "stream"
                    return sample
            time.sleep(0.08)

        return _one_shot_collect()


_fallback_singleton: Optional[StreamingCollectorClient] = None


def _get_singleton_client(interval: float = 2.0) -> StreamingCollectorClient:
    try:
        import streamlit as st

        @st.cache_resource
        def _cached_client(iv: float) -> StreamingCollectorClient:
            c = StreamingCollectorClient(interval=iv)
            c.start()
            return c

        return _cached_client(interval)
    except Exception:
        global _fallback_singleton
        if _fallback_singleton is None:
            _fallback_singleton = StreamingCollectorClient(interval=interval)
            _fallback_singleton.start()
        return _fallback_singleton


def get_streamed_metrics(interval: float = 2.0) -> Dict[str, Any]:
    client = _get_singleton_client(interval=interval)
    return client.get_latest()
