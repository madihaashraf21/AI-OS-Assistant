import os, time
if __name__ == "__main__":
    print(f"Parent PID {os.getpid()} spawning 4 zombies for 25s...")
    for _ in range(4):
        if os.fork() == 0: os._exit(0)
    time.sleep(25)
    for _ in range(4): os.waitpid(-1, os.WNOHANG)
