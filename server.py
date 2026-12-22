import argparse
import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from pet import Pet


ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / 'public'


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, pet, owner_url='', **kwargs):
        self.pet = pet
        self.owner_url = owner_url
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def translate_path(self, path):
        if self.pet.guest:
            route = urlsplit(path).path
            if route == '/':
                return str(PUBLIC / 'guest.html')
            if route == '/demo/':
                return str(PUBLIC / 'index.html')
        return super().translate_path(path)

    def send_json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/owner' and self.pet.guest and self.owner_url:
            self.send_response(302)
            self.send_header('Location', self.owner_url)
            self.end_headers()
        elif path == '/api/state':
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
        target = urlsplit(self.path)
        path = target.path
        if path == '/api/poke':
            self.send_json({'pokes': self.pet.poke()})
        elif path == '/api/demo':
            self.send_json(self.pet.start_demo())
        elif path in {'/api/diagnosis', '/api/diagnosis/apply'}:
            if self.pet.guest:
                self.send_json({'message': 'Sign in as an owner to use AI diagnosis.'}, 403)
                return
            if self.headers.get('X-Frostbyte-Action') != '1':
                self.send_json({'message': 'Open the Frostbyte developer dashboard to use this action.'}, 403)
                return
            if path == '/api/diagnosis':
                payload, status = self.pet.start_diagnosis()
            else:
                run_id = parse_qs(target.query).get('run', [''])[0]
                payload, status = self.pet.apply_diagnosis_cleanup(run_id)
            self.send_json(payload, status)
        else:
            self.send_json({'error': 'Unknown API route'}, 404)

    def list_directory(self, path):
        self.send_error(404)


def serve(pet, args):
    owner_url = os.environ.get('FROSTBYTE_OWNER_URL', '')
    with ThreadingHTTPServer((args.host, args.port), partial(Handler, pet=pet, owner_url=owner_url)) as server:
        threading.Thread(target=pet.sample_loop, daemon=True).start()
        if not pet.guest:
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


def main():
    parser = argparse.ArgumentParser(description='Run the Frostbyte snow globe.')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--note-interval', type=int, default=60)
    parser.add_argument('--guest', action='store_true', help='Serve the public demo with sample readings.')
    args = parser.parse_args()
    if args.note_interval < 1:
        parser.error('--note-interval must be at least one second')

    if args.guest:
        with TemporaryDirectory(prefix='frostbyte-guest-') as directory:
            serve(Pet(Path(directory), guest=True), args)
    else:
        serve(Pet(Path(os.environ.get('FROSTBYTE_DATA_DIR', ROOT / '.data'))), args)


if __name__ == '__main__':
    main()
