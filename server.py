"""Frostbyte's Linux station. Run with Python 3.9+ on the host being monitored."""
import datetime as dt
import hmac
import json
import os
import shutil
import sqlite3
import threading
import time
from collections import deque
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
SAMPLE_SECONDS = 2
HOT = 80
COOL = 55
WINDOW = 3


def stamp(now):
    return dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat()


class LinuxMetrics:
    def __init__(self):
        self.previous = self.cpu_ticks()

    @staticmethod
    def cpu_ticks():
        # Guest ticks are already included in user/nice.
        fields = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(fields), fields[3] + fields[4]

    def read(self):
        total, idle = self.cpu_ticks()
        old_total, old_idle = self.previous
        self.previous = total, idle
        delta = total - old_total
        if delta <= 0:
            return None
        cpu = 100 * (1 - (idle - old_idle) / delta)
        memory = {line.split(":")[0]: int(line.split()[1]) for line in
                  Path("/proc/meminfo").read_text().splitlines() if line.startswith(("MemTotal:", "MemAvailable:"))}
        disk = shutil.disk_usage("/")
        return dict(cpu=round(max(0, min(100, cpu)), 1),
                    ram=round(100 * (1 - memory["MemAvailable"] / memory["MemTotal"]), 1),
                    disk=round(100 * disk.used / disk.total, 1),
                    uptime=int(float(Path("/proc/uptime").read_text().split()[0])))


class Station:
    def __init__(self, database, driver="local"):
        if driver not in {"local", "trigger"}:
            raise ValueError("FROSTBYTE_DIARY must be local or trigger")
        self.driver = driver
        self.lock = threading.RLock()
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at REAL, kind TEXT, title TEXT, detail TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), auto INTEGER, paused INTEGER, last_slot INTEGER)")
        self.db.execute("INSERT OR IGNORE INTO settings VALUES (1,1,0,-1)")
        auto, paused, self.last_slot = self.db.execute("SELECT auto,paused,last_slot FROM settings").fetchone()
        self.auto, self.paused = bool(auto), bool(paused)
        self.high = self.low = 0
        self.history = deque(maxlen=60)
        self.event("system", "Station online", "Linux telemetry collector started.", time.time())

    def event(self, kind, title, detail, now):
        self.db.execute("INSERT INTO events(at,kind,title,detail) VALUES (?,?,?,?)", (now, kind, title, detail))
        self.db.execute("DELETE FROM events WHERE id <= (SELECT MAX(id)-250 FROM events)")
        self.db.commit()

    def save(self):
        self.db.execute("UPDATE settings SET auto=?,paused=?,last_slot=? WHERE id=1", (self.auto,self.paused,self.last_slot))

    def sample(self, metrics, now):
        with self.lock:
            if self.history and now - dt.datetime.fromisoformat(self.history[-1]["at"]).timestamp() > SAMPLE_SECONDS * 2:
                self.high = self.low = 0
            self.history.append(dict(metrics, at=stamp(now)))
            self.high = self.high + 1 if metrics["cpu"] >= HOT else 0
            self.low = self.low + 1 if metrics["cpu"] <= COOL else 0
            if self.paused and self.low >= WINDOW:
                self.paused = False
                self.save()
                self.event("repair", "Diary resumed", "Three cool CPU readings. Diary work can run again.", now)
            elif self.auto and not self.paused and self.high >= WINDOW:
                self.pause("Automatic repair", now)
            if self.driver == "local":
                self.diary(now)

    def pause(self, actor, now):
        self.paused = True
        self.save()
        self.event("repair", "Diary paused", actor + " deferred Frostbyte’s next diary jobs.", now)

    def diary(self, now):
        with self.lock:
            if not self.history or now - dt.datetime.fromisoformat(self.history[-1]["at"]).timestamp() > 10:
                return "Waiting for fresh telemetry"
            if self.paused:
                return "Diary paused"
            slot = int(now // 60)
            if slot <= self.last_slot:
                return "Already recorded"
            self.last_slot = slot
            self.save()
            m = self.history[-1]
            self.event("diary", "Diary entry saved", f"CPU {m['cpu']}% · Memory {m['ram']}% · Disk {m['disk']}%.", now)
            return "Diary entry saved"

    def action(self, action, now, scheduled_slot=None):
        with self.lock:
            if action == "diary":
                if self.driver != "trigger":
                    return "Local scheduler owns the diary"
                if scheduled_slot is not None and scheduled_slot != int(now // 60):
                    return "Expired diary tick"
                return self.diary(now)
            if action in ("auto-on", "auto-off"):
                enabled = action == "auto-on"
                if self.auto != enabled:
                    self.auto = enabled
                    self.save()
                    self.event("system", "Auto-fix " + ("enabled" if enabled else "disabled"), "Operator updated the repair setting.", now)
                return "Auto-fix is " + ("on" if enabled else "off")
            if self.paused:
                return "Diary already paused; monitoring recovery"
            if not self.history or now - dt.datetime.fromisoformat(self.history[-1]["at"]).timestamp() > 10:
                return "Waiting for fresh telemetry"
            if self.high >= WINDOW:
                self.pause("Manual repair", now)
                return "Paused diary work"
            return "No repair needed" if self.history[-1]["cpu"] < HOT else "Checking for sustained load"

    def snapshot(self):
        with self.lock:
            rows = self.db.execute("SELECT id,at,kind,title,detail FROM events ORDER BY id DESC LIMIT 32").fetchall()
            return dict(mode="live", host=os.uname().nodename, auto=self.auto, paused=self.paused, driver=self.driver,
                        high=self.high, history=list(self.history), events=[
                            dict(id=i, at=stamp(t), kind=k, title=s, detail=d) for i,t,k,s,d in rows])


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, station, **kwargs):
        self.station = station
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def reply(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if urlsplit(self.path).path == "/api/status":
            return self.reply(200, self.station.snapshot())
        super().do_GET()

    def do_POST(self):
        action = urlsplit(self.path).path.removeprefix("/api/")
        if action not in ("fix", "auto-on", "auto-off", "diary") or not self.path.startswith("/api/"):
            return self.reply(404, {"message": "Unknown action"})
        key = os.environ.get("FROSTBYTE_DIARY_KEY" if action == "diary" else "FROSTBYTE_OPERATOR_KEY", "")
        token = self.headers.get("X-Frostbyte-Key", "")
        if not key or not hmac.compare_digest(token.encode(), key.encode()):
            return self.reply(HTTPStatus.UNAUTHORIZED, {"message": "A valid station key is required."})
        slot = self.headers.get("X-Frostbyte-Minute")
        if action == "diary" and (not slot or not slot.isascii() or not slot.isdecimal() or len(slot) > 12):
            return self.reply(400, {"message": "A UTC minute number is required"})
        return self.reply(200, {"message": self.station.action(action, time.time(), int(slot) if action == "diary" else None)})


def main():
    driver = os.getenv("FROSTBYTE_DIARY", "local")
    station = Station(os.getenv("FROSTBYTE_DB", str(ROOT / "station.sqlite3")), driver)
    metrics = LinuxMetrics()
    def watch():
        while True:
            time.sleep(SAMPLE_SECONDS)
            try:
                sample = metrics.read()
                if sample is not None:
                    station.sample(sample, time.time())
            except (OSError, ValueError, KeyError, sqlite3.Error) as error:
                print(f"Collector: {error}", flush=True)
    server = ThreadingHTTPServer((os.getenv("HOST", "127.0.0.1"), int(os.getenv("PORT", "8000"))), partial(Handler, station=station))
    threading.Thread(target=watch, daemon=True).start()
    print(f"Frostbyte listening on {server.server_address}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
