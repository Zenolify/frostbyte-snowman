import os
import subprocess
import sys
import threading
import time

DURATION = 10
COOLDOWN = 30
SCRIPT = f'import time\nend = time.time() + {DURATION}\nwhile time.time() < end: pass'


class Burner:
    """Real, short CPU load for the live demo. The child processes also end on their own."""

    def __init__(self):
        self.lock = threading.Lock()
        self.processes = []
        self.last_start = None

    def active(self):
        self.processes = [process for process in self.processes if process.poll() is None]
        return bool(self.processes)

    def retry_after(self):
        if self.last_start is None:
            return 0
        return max(0, round(COOLDOWN - (time.monotonic() - self.last_start)))

    def start(self):
        """Return the number of processes started, or 0 while one is running or cooling down."""
        with self.lock:
            if self.active() or self.retry_after():
                return 0
            count = min(os.cpu_count() or 1, 4)
            self.processes = [subprocess.Popen([sys.executable, '-c', SCRIPT]) for _ in range(count)]
            self.last_start = time.monotonic()
            return count

    def stop(self):
        with self.lock:
            stopped = len(self.processes) if self.active() else 0
            for process in self.processes:
                process.terminate()
            for process in self.processes:
                process.wait()
            self.processes = []
            return stopped

    def snapshot(self):
        with self.lock:
            return {'active': self.active(), 'retryAfter': self.retry_after()}
