import multiprocessing as mp, os, time
def burn():
    end = time.time() + 20
    while time.time() < end:
        pass
if __name__ == "__main__":
    workers = max(2, os.cpu_count() or 2)
    print(f"Spawning {workers} CPU workers for 20s (PID: {os.getpid()})...")
    procs = [mp.Process(target=burn) for _ in range(workers)]
    for pr in procs: pr.start()
    for pr in procs: pr.join()
