"""Frostbyte's Linux station. Run with Python 3.9+ on the host being monitored."""
import argparse
import datetime as dt
import hmac
import json
import os
import socket
import sqlite3
import threading
import time
from collections import deque
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from pet import Pet, mood_for, read_cpu, sample_vitals, write_note

ROOT = Path(__file__).resolve().parent
SAMPLE_SECONDS = 2
HOT = 80


def stamp(now):
    return dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat()


class LinuxMetrics:
    def __init__(self, data_dir=ROOT):
        self.previous = read_cpu()
        self.data_dir = data_dir

    def read(self):
        vitals, self.previous = sample_vitals(self.data_dir, self.previous)
        try:
            memory = {line.split(":")[0]: int(line.split()[1]) for line in
                      Path("/proc/meminfo").read_text().splitlines() if line.startswith(("MemTotal:", "MemAvailable:"))}
            ram = round(100 * (1 - memory["MemAvailable"] / memory["MemTotal"]), 1)
        except (OSError, ValueError, KeyError, ZeroDivisionError):
            ram = None
        return dict(cpu=vitals["cpuPercent"], ram=ram, disk=vitals["diskPercent"],
                    uptime=vitals["uptimeSeconds"], uptimeSource=vitals["uptimeSource"])


class Station:
    def __init__(self, database, driver="local", data_dir=None, interval=60):
        if driver not in {"local", "trigger"}:
            raise ValueError("FROSTBYTE_DIARY must be local or trigger")
        self.driver = driver
        self.interval = interval
        self.pet = Pet(data_dir if data_dir is not None else ROOT / ".data")
        self.note_lock = threading.Lock()
        self.lock = threading.RLock()
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at REAL, kind TEXT, title TEXT, detail TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), auto INTEGER, paused INTEGER, last_slot INTEGER)")
        self.db.execute("INSERT OR IGNORE INTO settings VALUES (1,1,0,-1)")
        auto, paused, self.last_slot = self.db.execute("SELECT auto,paused,last_slot FROM settings").fetchone()
        self.auto, self.paused = bool(auto), bool(paused)
        self.pet.recovery.resting = self.paused
        if self.paused:
            self.pet.recovery.message = "Resting. Diary jobs paused while CPU load is high."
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
                self.pet.recovery.hot_samples = self.pet.recovery.cool_samples = 0
            self.history.append(dict(metrics, at=stamp(now)))
            with self.pet.lock:
                self.pet.vitals = dict(cpuPercent=metrics["cpu"], diskPercent=metrics["disk"],
                                       uptimeSeconds=metrics["uptime"], uptimeSource=metrics.get("uptimeSource","server"),
                                       mood=mood_for(metrics["cpu"], metrics["disk"]))
                self.pet.recovery.update(metrics["cpu"], self.auto)
                resting = self.pet.recovery.resting
            if resting != self.paused:
                if resting:
                    self.pause("Automatic repair", now)
                else:
                    self.paused = False
                    self.save()
                    self.event("repair", "Diary resumed", "Three cool CPU readings. Diary work can run again.", now)

    def pause(self, actor, now):
        self.paused = True
        with self.pet.lock:
            self.pet.recovery.resting = True
            self.pet.recovery.message = "Resting. Diary jobs paused while CPU load is high."
        self.save()
        self.event("repair", "Diary paused", actor + " deferred Frostbyte’s next diary jobs.", now)

    def fresh(self, now):
        return self.history and now - dt.datetime.fromisoformat(self.history[-1]["at"]).timestamp() <= 10

    def diary(self, now):
        # Serialise deliveries, but let telemetry and operator controls proceed during AI calls.
        with self.note_lock:
            with self.lock:
                if not self.fresh(now):
                    return "Waiting for fresh telemetry"
                if self.paused:
                    return "Diary paused"
                interval = 60 if self.driver == "trigger" else self.interval
                slot = int(now // interval) * interval
                if slot <= self.last_slot:
                    return "Already recorded"
                vitals = self.pet.snapshot()["vitals"]
            text = write_note(vitals)
            with self.lock:
                if self.paused:
                    return "Diary paused"
                self.last_slot = slot
                self.save()
                self.event("diary", "Diary entry saved", text, now)
                self.pet.record_note(text)
                return "Diary entry saved"

    def action(self, action, now, scheduled_slot=None):
        if action == "diary":
            if self.driver != "trigger":
                return "Local scheduler owns the diary"
            if scheduled_slot is not None and scheduled_slot != int(now // 60):
                return "Expired diary tick"
            return self.diary(now)
        with self.lock:
            if action in ("auto-on", "auto-off"):
                enabled = action == "auto-on"
                if self.auto != enabled:
                    self.auto = enabled
                    self.save()
                    self.event("system", "Auto-fix " + ("enabled" if enabled else "disabled"), "Operator updated the repair setting.", now)
                return "Auto-fix is " + ("on" if enabled else "off")
            if self.paused:
                return "Diary already paused; monitoring recovery"
            if not self.fresh(now) or self.history[-1]["cpu"] is None:
                return "Waiting for fresh telemetry"
            if self.pet.recovery.hot_samples >= 2:
                self.pause("Manual repair", now)
                return "Paused diary work"
            return "No repair needed" if self.history[-1]["cpu"] < HOT else "Checking for sustained load"

    def snapshot(self):
        with self.lock:
            rows = self.db.execute("SELECT id,at,kind,title,detail FROM events ORDER BY id DESC LIMIT 32").fetchall()
            return dict(mode="live", host=socket.gethostname(), auto=self.auto, paused=self.paused, driver=self.driver,
                        high=self.pet.recovery.hot_samples, history=list(self.history), events=[
                            dict(id=i, at=stamp(t), kind=k, title=s, detail=d) for i,t,k,s,d in rows])


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, station, **kwargs):
        self.station = station
        super().__init__(*args, directory=str(ROOT / "public"), **kwargs)

    def reply(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        target = urlsplit(self.path)
        if target.path == "/":
            self.send_response(302)
            self.send_header("Location", "/station/" + ("?" + target.query if target.query else ""))
            self.end_headers()
            return
        if target.path == "/api/state":
            return self.reply(200, self.station.pet.snapshot())
        if target.path == "/api/status":
            return self.reply(200, self.station.snapshot())
        if target.path.startswith("/api/"):
            return self.reply(404, {"error": "Unknown API route"})
        super().do_GET()

    def list_directory(self, path):
        self.send_error(404)

    def do_POST(self):
        action = urlsplit(self.path).path.removeprefix("/api/")
        if urlsplit(self.path).path == "/api/poke":
            return self.reply(200, {"pokes": self.station.pet.poke()})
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
    parser = argparse.ArgumentParser(description="Run Frostbyte's snow station.")
    parser.add_argument("--host", default=os.getenv("HOST","127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT","8000")))
    parser.add_argument("--note-interval", type=int, default=60)
    args = parser.parse_args()
    if args.note_interval < 1:
        parser.error("--note-interval must be at least one second")
    directory = Path(os.getenv("FROSTBYTE_DATA_DIR", str(ROOT / ".data")))
    directory.mkdir(parents=True, exist_ok=True)
    station = Station(os.getenv("FROSTBYTE_DB", str(directory / "station.sqlite3")),
                      os.getenv("FROSTBYTE_DIARY","local"), directory, args.note_interval)
    metrics = LinuxMetrics(directory)
    stop = station.pet.stop

    def watch():
        while not stop.wait(SAMPLE_SECONDS):
            try:
                station.sample(metrics.read(), time.time())
            except (OSError, ValueError, KeyError, sqlite3.Error) as error:
                print(f"Collector: {error}", flush=True)

    def diary_worker():
        while not stop.wait(min(args.note_interval, 2)):
            station.diary(time.time())

    with ThreadingHTTPServer((args.host,args.port), partial(Handler, station=station)) as server:
        threading.Thread(target=watch, daemon=True).start()
        if station.driver == "local":
            threading.Thread(target=diary_worker, daemon=True).start()
        print(f"Frostbyte listening on {server.server_address}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == "__main__":
    main()
