import argparse
import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

import integrations
from station import Station

from pet import Pet


ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / 'public'


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, pet, **kwargs):
        self.pet = pet
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def send_json(self, payload, status=200):
        body = json.dumps(payload, separators=(',', ':'), ensure_ascii=False).encode('utf-8', 'replace')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'")
        self.send_header('X-Content-Type-Options', 'nosniff')
        super().end_headers()

    def parse_request(self):
        if not super().parse_request():
            return False
        port = self.server.server_port
        host = self.headers.get('Host', '')
        trusted = host in (f'127.0.0.1:{port}', f'localhost:{port}')
        if (not trusted or self.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site')
                or any(h in self.headers for h in ('Forwarded', 'X-Forwarded-For', 'X-Real-IP'))
                or (self.command == 'POST' and self.headers.get('Origin') != 'http://' + host)):
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/state':
            view = parse_qs(urlsplit(self.path).query).get('view', ['all'])[0]
            if view not in ('pet', 'monitor', 'developer', 'all'):
                self.send_error(400)
                return
            if view in ('monitor', 'all'):
                self.pet.station.request_inventory()
            self.send_json({**self.pet.snapshot(), **self.pet.station.snapshot(view)})
        elif path == '/api/summary':
            v = self.pet.current_vitals()
            self.send_json(dict(cpu=v['cpuPercent'], ram=v['memoryPercent'], disk=v['diskPercent'],
                                services=self.pet.station.healthy_count()))
        elif path == '/api/history':
            days = parse_qs(urlsplit(self.path).query).get('days', ['1'])[0]
            if days in ('1', '7', '30'):
                self.send_json(self.pet.station.history(int(days)))
            else:
                self.send_error(400)
        elif path == '/api/report':
            self.send_json(dict(summary=self.pet.station.report(), diagnostics=self.pet.diagnostics(),
                                events=self.pet.station.snapshot('developer')['events']))
        elif path == '/api/diagnostics':
            self.send_json(self.pet.diagnostics())
        elif path == '/api/diagnostic-report':
            report = self.pet.latest_report()
            self.send_json(report or {'error': 'No recent report'}, 200 if report else 404)
        elif path.startswith('/api/'):
            self.send_json({'error': 'Unknown API route'}, 404)
        else:
            super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == '/api/poke':
            self.send_json({'pokes': self.pet.poke()})
        elif path in ('/api/simulate', '/api/demo'):
            self.send_json(self.pet.start_demo())
        elif path in ('/api/settings', '/api/ask', '/api/recover'):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 4096 or self.headers.get_content_type() != 'application/json':
                    raise ValueError('Send a small JSON object')
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError('Expected an object')
                station = self.pet.station
                if path == '/api/settings':
                    self.send_json(station.configure(body))
                elif path == '/api/ask':
                    self.send_json(dict(message=station.report(str(body.get('question', ''))[:500])))
                elif body.get('confirm') is True and isinstance(body.get('name'), str):
                    self.send_json(dict(message=station.recover(body['name'], manual=True)))
                else:
                    raise ValueError('Explicit confirmation required')
            except (TypeError, ValueError) as error:
                self.send_json({'error': str(error)}, 400)
        else:
            self.send_json({'error': 'Unknown API route'}, 404)

    def list_directory(self, path):
        self.send_error(404)


def main():
    parser = argparse.ArgumentParser(description='Run the Frostbyte snow globe.')
    parser.add_argument('--host', default='127.0.0.1', choices=['127.0.0.1'])
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--note-interval', type=int, default=60)
    args = parser.parse_args()
    if args.note_interval < 1:
        parser.error('--note-interval must be at least one second')

    pet = Pet(Path(os.environ.get('FROSTBYTE_DATA_DIR', ROOT / '.data')))
    pet.station = Station(pet, integrations.config())
    with ThreadingHTTPServer((args.host, args.port), partial(Handler, pet=pet)) as server:
        threading.Thread(target=pet.sample_loop, args=(pet.station.pulse,), daemon=True).start()
        for target in (pet.station.run, pet.station.background):
            threading.Thread(target=target, daemon=True).start()
        threading.Thread(target=pet.note_loop, args=(args.note_interval,), daemon=True).start()
        if pet.trigger.key:
            threading.Thread(target=pet.trigger.run_loop, daemon=True).start()
        print(f'Frostbyte is listening at http://{args.host}:{server.server_port}', flush=True)
        try:
            server.serve_forever(poll_interval=2)
        except KeyboardInterrupt:
            pass
        finally:
            pet.stop.set()


if __name__ == '__main__':
    main()
