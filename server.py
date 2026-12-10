import argparse
import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from pet import Pet


ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / 'public'


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, pet, **kwargs):
        self.pet = pet
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def send_json(self, payload, status=200, headers=()):
        body = json.dumps(payload).encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/state':
            self.send_json(self.pet.snapshot())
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
        elif path == '/api/demo':
            self.send_json(self.pet.start_demo())
        elif path == '/api/burn':
            wait = self.pet.start_burn()
            if wait:
                self.send_json({'error': 'Burn is running or cooling down', 'retryAfter': wait}, 429, [('Retry-After', str(wait))])
            else:
                self.send_json(self.pet.burn.snapshot())
        else:
            self.send_json({'error': 'Unknown API route'}, 404)

    def list_directory(self, path):
        self.send_error(404)


def main():
    parser = argparse.ArgumentParser(description='Run the Frostbyte snow globe.')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--note-interval', type=int, default=60)
    args = parser.parse_args()
    if args.note_interval < 1:
        parser.error('--note-interval must be at least one second')

    pet = Pet(Path(os.environ.get('FROSTBYTE_DATA_DIR', ROOT / '.data')))
    with ThreadingHTTPServer((args.host, args.port), partial(Handler, pet=pet)) as server:
        threading.Thread(target=pet.sample_loop, daemon=True).start()
        threading.Thread(target=pet.note_loop, args=(args.note_interval,), daemon=True).start()
        if pet.trigger.key:
            threading.Thread(target=pet.trigger.run_loop, daemon=True).start()
        print(f'Frostbyte is listening at http://{args.host}:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            pet.stop.set()


if __name__ == '__main__':
    main()
