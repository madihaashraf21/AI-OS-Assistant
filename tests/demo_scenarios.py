import os
import sys
import time


def spawn_zombie(duration: int = 30):
    """Fork a child process that exits immediately while parent sleeps (creates a real Zombie 'Z' process)."""
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    else:
        print(f"[DEMO] Spawned Zombie child PID: {pid} (Parent PID: {os.getpid()}) for {duration} seconds.")
        print("[DEMO] Refresh the Streamlit dashboard now and ask Gemini: 'Are there any zombie processes?'")
        time.sleep(duration)
        os.waitpid(pid, 0)
        print("[DEMO] Parent reaped zombie process cleanly.")


def stress_cpu(duration: int = 20):
    """Generate controlled CPU load on one core for testing high CPU detection."""
    print(f"[DEMO] Running CPU stress loop on PID {os.getpid()} for {duration} seconds...")
    end_time = time.time() + duration
    while time.time() < end_time:
        _ = sum(i * i for i in range(10000))
    print("[DEMO] CPU stress test finished.")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "zombie"
    if mode == "cpu":
        stress_cpu()
    else:
        spawn_zombie()
