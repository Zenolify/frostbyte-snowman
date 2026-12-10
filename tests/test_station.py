import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch
from http.server import ThreadingHTTPServer

from server import Handler, LinuxMetrics, Station


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.s = Station(":memory:", "trigger", Path(self.temp.name))
        self.addCleanup(self.s.db.close)
        self.now = 120

    def read(self, *cpus):
        for cpu in cpus:
            self.now += 2
            self.s.sample(dict(cpu=cpu, ram=27, disk=40, uptime=3600), self.now)

    def test_contiguous_samples_and_recovery(self):
        self.read(80, 79, 80)
        self.assertFalse(self.s.paused)
        self.read(80, 97)
        self.assertTrue(self.s.paused)
        self.assertEqual(self.s.action("diary", self.now, 2), "Diary paused")
        self.read(55, 55, 56, 55, 55)
        self.assertTrue(self.s.paused)
        self.read(55)
        self.assertFalse(self.s.paused)
        self.assertEqual(self.s.action("diary", self.now, 2), "Diary entry saved")
        repairs = [e["title"] for e in self.s.snapshot()["events"] if e["kind"] == "repair"]
        self.assertEqual(repairs, ["Diary resumed", "Diary paused"])

    def test_manual_fix_and_stale_readings(self):
        self.s.action("auto-off", self.now)
        self.read(81)
        self.assertEqual(self.s.action("fix",self.now), "Checking for sustained load")
        self.read(83)
        self.assertFalse(self.s.paused)
        self.assertEqual(self.s.action("fix",self.now+12),"Waiting for fresh telemetry")
        self.assertEqual(self.s.action("fix",self.now),"Paused diary work")
        self.read(10,10,10)
        self.assertFalse(self.s.paused)
        self.assertEqual(self.s.action("fix",self.now),"No repair needed")

    def test_duplicate_and_late_bot_deliveries(self):
        self.read(20)
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _:self.s.action("diary", self.now, 2), range(8)))
        self.assertEqual(results.count("Diary entry saved"),1)
        self.assertEqual(results.count("Already recorded"),7)
        self.assertEqual(self.s.action("diary", self.now, 1),"Expired diary tick")

    def test_local_diary_and_settings_survive_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp,"station.db")
            s = Station(db, data_dir=Path(temp))
            for t in range(0,75,2):
                s.sample(dict(cpu=10,ram=10,disk=10,uptime=t),t)
                s.diary(t)
            s.action("auto-off",74)
            s.db.close()
            other = Station(db, data_dir=Path(temp))
            self.addCleanup(other.db.close)
            self.assertFalse(other.auto)
            self.assertEqual(other.action("diary",74,1),"Local scheduler owns the diary")
            self.assertEqual(sum(e["kind"]=="diary" for e in other.snapshot()["events"]),2)

    def test_live_linux_collector(self):
        sensor = LinuxMetrics()
        time.sleep(.08)
        m = sensor.read()
        for key in ("cpu","ram","disk"):
            self.assertTrue(0 <= m[key] <= 100)
        self.assertGreater(m["uptime"],0)

    def test_http_control_keys_and_real_bot_route(self):
        httpd = ThreadingHTTPServer(("127.0.0.1",0),partial(Handler,station=self.s))
        worker=threading.Thread(target=httpd.serve_forever,daemon=True)
        worker.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.s.sample(dict(cpu=20,ram=30,disk=40,uptime=50),time.time())
        base = f"http://127.0.0.1:{httpd.server_port}"
        with patch.dict(os.environ,{"FROSTBYTE_DIARY_KEY":"test-diary","FROSTBYTE_OPERATOR_KEY":"test-operator"}):
            self.assertIn(b'"mode": "live"',urlopen(base+"/api/status").read())
            self.assertIn(b"Station overview",urlopen(base+"/").read())
            self.assertIn(b"notes",urlopen(base+"/api/state").read())
            self.assertIn(b'"pokes": 1',urlopen(Request(base+"/api/poke",method="POST")).read())
            for path, key in [("fix",""),("diary","test-operator"),("auto-off","test-diary")]:
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(base+"/api/"+path,method="POST",headers={"X-Frostbyte-Key":key}))
                self.assertEqual(err.exception.code,401)
            response=urlopen(Request(base+"/api/diary",method="POST",headers={
                "X-Frostbyte-Key":"test-diary","X-Frostbyte-Minute":str(int(time.time()//60))}))
            self.assertIn(b"Diary entry saved",response.read())
            response=urlopen(Request(base+"/api/auto-off",method="POST",headers={"X-Frostbyte-Key":"test-operator"}))
            self.assertIn(b"off",response.read())


if __name__=="__main__":
    unittest.main()
