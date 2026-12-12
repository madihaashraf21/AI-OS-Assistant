import os, time
if __name__ == "__main__":
    print(f"Allocating 1.5 GB RAM for 20s (PID: {os.getpid()})...")
    buf = bytearray(1536 * 1024 * 1024)
    for i in range(0, len(buf), 4096): buf[i] = 1
    time.sleep(20)
