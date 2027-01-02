import argparse
import base64
import hmac
import io
import ipaddress
import math
import re
import json
import os
from settings_env import setting
import socket
import sqlite3
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit, urlunsplit, parse_qs

import accounts
import browser_sessions
import browser_security
import integrations
import diagnostics
import management_access
import management_schedule
from controller import recovery_controller
from local_files import PUBLIC_DIRECTORY, checked_directory, open_regular
from station import Station

from pet import Pet


ROOT = Path(__file__).resolve().parent
PUBLIC = PUBLIC_DIRECTORY


class FailedAuth:
    # Track local and private access separately. Proxied requests can share
    # a socket address and forwarded headers cannot establish identity.
    limit = 12
    window_seconds = 30

    def __init__(self):
        self.lock = threading.Lock()
        self.failures = 0
        self.expires = 0

    def check(self, authenticate, allowed=None):
        with self.lock:
            now = monotonic()
            if now >= self.expires:
                self.failures = 0
            if self.failures >= self.limit:
                return None, math.ceil(self.expires - now)
            role = authenticate()
            if role is None or (allowed is not None and not allowed(role)):
                role = None
                if self.failures == 0:
                    self.expires = now + self.window_seconds
                self.failures += 1
            return role, 0


class Access:
    """Authenticate every request when private viewing is enabled, including assets."""
    def __init__(self, cfg):
        enabled = cfg.get('privateAccess', False)
        login = cfg.get('browserLogin', False)
        if type(login) is not bool or (login and not enabled):
            raise ValueError('browserLogin requires privateAccess and a boolean flag')
        named = cfg.get('browserAccounts', False)
        if type(named) is not bool or (named and not login):
            raise ValueError('browserAccounts requires browserLogin and a boolean flag')
        self.accounts = accounts.Accounts() if named else None
        self.enabled = enabled
        self.sessions = browser_sessions.Sessions() if login else None
        self.activity = browser_security.SecurityActivity() if login else None
        self.host = cfg.get('privateHost')
        self.gate = None
        if 'cloudflareAccess' in cfg:
            from cloud_plan import AccessGate
            self.gate = AccessGate(cfg)
        self.viewer = self.admin = None
        self.local_failures = FailedAuth()
        self.private_failures = FailedAuth()
        if type(enabled) is not bool:
            raise ValueError('privateAccess must be a boolean')
        viewer = setting('VIEW_PASSWORD')
        admin = setting('ADMIN_PASSWORD')
        if named and admin is None:
            raise ValueError('browserAccounts requires the local bootstrap admin password')
        self.totp = browser_security.Totp(cfg.get('browserTotp', False), login, admin is not None,
                                          viewer=not named or viewer is not None)
        if not enabled:
            if 'privateHost' in cfg or viewer is not None or admin is not None:
                raise ValueError('Set privateAccess to true before configuring dashboard access')
            return
        if 'privateHost' in cfg:
            label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
            if (not isinstance(self.host, str) or len(self.host) > 253
                    or not re.fullmatch(rf'(?:{label}\.)+[a-z]{{2,63}}', self.host)
                    or self.host.endswith('.localhost')):
                raise ValueError('privateHost must be an exact lowercase private DNS name')
        if not named or viewer is not None:
            self.viewer = self.credential('viewer', viewer)
        if admin is not None:
            if admin == viewer:
                raise ValueError('Dashboard passwords must be different')
            self.admin = self.credential('admin', admin)

    @staticmethod
    def credential(user, password):
        if not password or not re.fullmatch('[a-zA-Z0-9_-]{32,128}', password):
            raise ValueError(f'Set a random 32–128 character URL-safe {user} password in the environment')
        return base64.b64encode(f'{user}:{password}'.encode('ascii'))

    def role(self, header):
        if not self.enabled:
            return 'admin'
        scheme, _, value = header.partition(' ')
        if scheme.lower() == 'basic':
            supplied = value.encode('latin-1')
            if self.viewer and hmac.compare_digest(self.viewer, supplied):
                return 'viewer'
            if self.admin and hmac.compare_digest(self.admin, supplied):
                return 'admin'
        return None


class RequestReader(io.RawIOBase):
    """Limit the total time allowed to send one HTTP request."""

    def __init__(self, connection, idle_timeout, request_timeout):
        super().__init__()
        self.connection = connection
        self.idle_timeout = idle_timeout
        self.deadline = monotonic() + request_timeout

    def readable(self):
        return True

    def readinto(self, buffer):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        self.connection.settimeout(min(self.idle_timeout, remaining))
        return self.connection.recv_into(buffer)


class Handler(SimpleHTTPRequestHandler):
    timeout = 5
    request_timeout = 15

    def setup(self):
        super().setup()
        self.rfile.close()
        self.rfile = io.BufferedReader(RequestReader(self.connection, self.timeout, self.request_timeout))

    def __init__(self, *args, pet, access, require_config=False, service_mode=False, **kwargs):
        self.require_config = require_config
        self.service_mode = service_mode
        self.access = access
        self.pet = pet
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def send_json(self, payload, status=200):
        body = json.dumps(payload, separators=(',', ':'), ensure_ascii=False).encode('utf-8', 'replace')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        # The default handler logs raw request targets, including query strings.
        pass

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'")
        self.send_header('X-Content-Type-Options', 'nosniff')
        super().end_headers()

    def json_object(self):
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or self.headers.get('Transfer-Encoding') is not None:
            raise ValueError('Send a small JSON object with a content length')
        length = int(lengths[0])
        if not 0 < length <= 4096 or self.headers.get_content_type() != 'application/json':
            raise ValueError('Send a small JSON object')
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError('Incomplete request body')
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError('Expected an object')
        return body

    def login_response(self, status, *, token=None, retry=0):
        self.send_response(status)
        if token is not None:
            self.send_header('Set-Cookie', browser_sessions.cookie(self.private, token))
        if retry:
            self.send_header('Retry-After', str(retry))
        if status == 303:
            self.send_header('Location', '/login.html')
        self.send_header('Content-Length', '0')
        self.end_headers()
        return False

    def login(self, host, previous):
        try:
            body = self.json_object()
            name, password = body['username'], body['password']
            if not isinstance(name, str) or not isinstance(password, str) or ':' in name:
                raise ValueError
            encoded = base64.b64encode((name + ':' + password).encode()).decode()
        except (KeyError, ValueError, RecursionError):
            return self.login_response(400)
        store = self.access.accounts
        if store:
            with store.lock:
                return self.finish_login(host, previous, body, name, password, encoded)
        return self.finish_login(host, previous, body, name, password, encoded)

    def finish_login(self, host, previous, body, name, password, encoded):
        failures = self.access.private_failures if self.private else self.access.local_failures
        store = self.access.accounts
        identity = None
        secret = None
        totp = self.access.totp

        def authenticate():
            nonlocal identity, secret
            if not store or name in accounts.RESERVED:
                return self.access.role('Basic ' + encoded)
            try:
                _, records = store.read(self.pet.data_dir)
                record = store.authenticate(records, name, password)
                if record is not None and record['role'] in accounts.ROLES:
                    if totp.secrets:
                        secret = browser_security.decode_secret(record.get('totp'), 'named account')
                    identity = 'account:' + name
                    return record['role']
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                pass
            return None

        def allowed(role):
            return (not self.private or role == 'viewer') and (
                not totp.secrets or totp.verify(identity or role, body.get('code'), self.pet.data_dir, secret=secret))

        role, retry = failures.check(authenticate, allowed)
        if retry:
            self.access.activity.record('login-throttled', self.private)
            return self.login_response(429, retry=retry)
        if not role:
            self.access.activity.record('login-denied', self.private)
            return self.login_response(401)
        token = self.access.sessions.issue(host, role, previous, identity=identity, browser=self.headers.get('User-Agent', ''))
        self.access.activity.record('login-accepted', self.private, role)
        return self.login_response(204, token=token)

    def parse_request(self):
        if not super().parse_request():
            return False
        port = self.server.server_port
        host = self.headers.get('Host', '')
        private = host == self.access.host
        expected = ('https://' if private else 'http://') + host
        origins = self.headers.get_all('Origin', [])
        sites = self.headers.get_all('Sec-Fetch-Site', [])
        published = private and self.access.gate is not None
        # Accept browser navigation following Access authentication, never cross-site API calls.
        redirect = (published and self.command == 'GET' and self.path in ('/', '/index.html', '/login.html')
                    and self.headers.get_all('Sec-Fetch-Mode') == ['navigate'] and not origins)
        if (self.headers.get_all('Host') != [host]
                or (private and not self.access.enabled)
                or (not private and (
                    not ipaddress.ip_address(self.client_address[0]).is_loopback
                    or host not in (f'127.0.0.1:{port}', f'localhost:{port}')))
                or not self.path.startswith('/') or self.headers.defects
                or len(self.headers.get_all('Authorization', [])) > 1
                or sites and sites not in (['same-origin'], ['none']) and not redirect
                or origins and origins != [expected]
                or (not published and any(h.lower().startswith(('forwarded', 'x-forwarded-', 'x-real-ip', 'cf-'))
                                          for h in self.headers))
                or (published and (not ipaddress.ip_address(self.client_address[0]).is_loopback
                                   or not self.access.gate.accepts(self.headers)))):
            self.send_error(403)
            return False
        sessions = self.access.sessions
        self.private = private
        if sessions:
            if self.command in ('GET', 'HEAD') and self.path in ('/login.html', '/login.js'):
                return True
            if self.command == 'GET' and self.path == '/api/login/options':
                self.send_json({'totp': bool(self.access.totp.secrets)})
                return False
            token = browser_sessions.read_token(self.headers.get_all('Cookie', []), private)
            if self.command == 'POST':
                if origins != [expected]:
                    self.send_error(403)
                    return False
                if self.path == '/api/login':
                    return self.login(host, token)
                if self.path == '/api/logout':
                    role = sessions.lookup(host, token, revoke=True)
                    if role:
                        self.access.activity.record('logout', private, role)
                    return self.login_response(204, token='')
            self.session_key = (host, token)
            role = sessions.lookup(host, token)
            if not role:
                if self.command == 'GET' and urlsplit(self.path).path in ('/', '/index.html', '/developer/', '/companion.html'):
                    return self.login_response(303)
                return self.login_response(401)
            retry = 0
        elif not self.access.enabled:
            role, retry = 'admin', 0
        else:
            failures = self.access.private_failures if private else self.access.local_failures
            auth = self.headers.get('Authorization', '')
            role, retry = failures.check(lambda: self.access.role(auth)) if auth else (None, 0)
        if retry:
            self.send_response(429)
            self.send_header('Retry-After', str(retry))
            self.send_header('Content-Length', '0')
            self.end_headers()
            return False
        if role is None:
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="ServerByte"')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return False
        self.role = role
        self.operator = role == 'operator' and not private and not self.service_mode
        self.viewer = self.service_mode or role != 'admin'
        path = urlsplit(self.path).path
        subscription = (self.command == 'POST' and path == '/api/push'
                        and not self.service_mode and self.pet.station.push.enabled
                        and not self.access.accounts and not private)
        operator_insights = self.operator and self.command == 'GET' and path == '/api/insights3'
        if ((private and role != 'viewer')
                or (self.command == 'POST' and origins != [expected])
                or (self.viewer and not subscription and not operator_insights and (self.command not in ('GET', 'HEAD')
                                     or path not in ('/', '/index.html', '/app.js', '/style.css',
                                                     '/dashboard.js', '/dashboard.css', '/admin-tools.js', '/admin-tools.css',
                                                     '/reports.js', '/accounts.js', '/accounts.css', '/portal.js', '/portal.css',
                                                     '/management.css', '/management.js', '/access4.js',
                                                     '/services4.js', '/docker4.js',
                                                     '/applications.js', '/applications.css',
                                                     '/incidents.js', '/incidents.css',
                                                     '/topology.js', '/topology.css',
                                                     '/display.js', '/display.css',
                                                     '/intelligence.js', '/intelligence.css', '/insights3.js', '/insights3.css', '/route-save.js',
                                                     '/remote-access.js', '/remote-access.css', '/manifest.webmanifest', '/sw.js', '/mobile.js', '/mobile.css',
                                                     '/companion.html', '/companion.js', '/companion.css',
                                                     '/diagnostics.js', '/diagnostics.css', '/apple-touch-icon.png',
                                                     '/icon-192.png', '/icon-512.png', '/api/push',
                                                     '/scene.js', '/serverbyte.png', '/favicon.ico',
                                                     '/api/state', '/api/history', '/api/summary', '/api/boot-host')))):
            self.send_error(403)
            return False
        return True

    def viewer_state(self, view):
        # Never request inventory or load the developer view for a viewer.
        state = self.pet.station.snapshot(view if view in ('monitor', 'dashboard') else 'pet')
        pet = self.pet.snapshot()
        settings = {k: state['settings'][k] for k in ('name', 'theme', 'hat', 'cpu', 'ram', 'disk', 'serverName', 'chassis')}
        services = {}
        for name, row in state['services'].items():
            incident = row['incident']
            services[name] = {k: row[k] for k in ('kind', 'ok', 'ms', 'detail', 'maintenance',
                                                   'maintenanceWindow') if k in row}
            services[name]['activity'] = {k: v for k, v in row['activity'].items()
                                          if type(v) in (bool, int, float) and k in (
                                              'photos', 'videos', 'bitrateBps', 'tunnelReady', 'streams', 'transcoding', 'assets', 'newAssets', 'storageBytes',
                                              'failedJobs', 'activeJobs', 'jobsUnavailable', 'lastSync',
                                              'syncFailures', 'certificateDays', 'spotifyConfigured', 'ageSeconds',
                                              'playersOnline', 'playersMax', 'lastBackup',
                                              'backupAgeSeconds', 'syncPercent')}
            version = row['activity'].get('version')
            if isinstance(version, str) and re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}', version):
                services[name]['activity']['version'] = version
            services[name]['incident'] = {k: incident[k] for k in ('since', 'outageSeconds', 'lastOutageSeconds')
                                           if k in incident}
        return dict(readOnly=True, vitals=pet['vitals'], pokes=pet['pokes'], notes=[],
                    recovery={'resting': pet['recovery']['resting']}, services=services, settings=settings,
                    hotDrive=state.get('hotDrive', False), progress=state['progress'], system=state['system'], alerts=state['alerts'],
                    unconfirmedAlerts=state['unconfirmedAlerts'],
                    persisted=state['persisted'], lastCheck=state['lastCheck'], network=state.get('network', []),
                    drives=state.get('drives', {}), containers={}, peers={}, docker='Unavailable')

    def management_request(self, category):
        if self.viewer or self.private or self.service_mode:
            return self.send_error(403)
        if category == 'overview' and self.command == 'GET':
            return self.send_json({'categories': [key for key in management_access.CATEGORIES
                                                  if management_access.allowed(self, key)]})
        try:
            body = self.json_object() if self.command == 'POST' else None
            with management_access.guard(self, category) as allowed:
                if not allowed:
                    raise PermissionError
                # Keep authorization and dispatch together so a revocation cannot
                # race an action. Read the request body before taking the lock.
                if body is None:
                    result = self._management_snapshot(category)
                else:
                    result = self._management_action(category, body)
        except PermissionError:
            return self.send_json({'error': 'Management access denied.'}, 403)
        except (TypeError, KeyError, ValueError, RecursionError, OverflowError):
            return self.send_json({'error': 'Check the request, confirmation and configured permissions.'}, 400)
        except (OSError, RuntimeError, sqlite3.Error):
            return self.send_json({'error': 'Management unavailable. Check local status before retrying.'}, 503)
        self.send_json(result)

    def _management_snapshot(self, category):
        station = self.pet.station
        if category == 'security':
            return management_access.snapshot(self)
        if category == 'maintenance':
            return management_schedule.snapshot(station)
        if category == 'domains':
            return management_schedule.domains(station)
        if category == 'services':
            return station.managed_services.snapshot()
        if category == 'docker':
            return station.managed_docker.snapshot()
        raise PermissionError

    def _management_action(self, category, body):
        station = self.pet.station
        actions = {
            'security': lambda: management_access.act(self, body),
            'maintenance': lambda: management_schedule.change(station, body),
            'services': lambda: station.managed_services.act(body),
            'docker': lambda: station.managed_docker.act(body),
        }
        if category not in actions:
            raise PermissionError
        reading_logs = category == 'docker' and body.get('action') == 'logs'
        if not reading_logs and body.get('confirm') is not True:
            raise ValueError('Explicit confirmation required')
        with station._transaction():
            station.event('Administration', 'Management request', category)
        return actions[category]()

    def account_request(self):
        store = self.access.accounts
        if not store or self.viewer or self.private or not management_access.is_bootstrap(self):
            self.send_error(403)
            return
        try:
            body = self.json_object() if self.command == 'POST' else None
            with management_access.LOCK, store.lock:
                sessions = self.access.sessions
                if sessions.lookup(*self.session_key) != 'admin':
                    self.send_error(403)
                    return
                target, records = store.read(self.pet.data_dir)
                if body is not None:
                    changed = store.update(target, records, body, self.access.totp)
                    if changed:
                        sessions.revoke_identity('account:' + changed)
                result = store.snapshot(records)
                result['totp'] = bool(self.access.totp.secrets)
        except ValueError as error:
            self.send_json({'error': str(error)}, 400)
        except (OSError, KeyError, TypeError, RecursionError):
            self.send_json({'error': 'Unable to open the local account store'}, 400)
        else:
            self.send_json(result)

    def admin_request(self):
        tools = getattr(self.server, 'admin_tools', None)
        if self.service_mode or self.viewer or self.private or tools is None:
            self.send_error(403)
            return
        from admin_tools import AdminError
        try:
            if self.command == 'GET':
                result = tools.snapshot()
            else:
                body = self.json_object()
                with management_access.legacy_guard(self, None) as allowed:
                    if allowed:
                        result = tools.mutate(body)
                if not allowed:
                    return self.send_error(403)
        except AdminError as error:
            self.send_json({'error': str(error)}, error.status)
        except (OSError, sqlite3.Error, TypeError, ValueError, KeyError, RecursionError):
            self.send_json({'error': 'Unable to complete the request. Check the local files and try again.'}, 400)
        else:
            self.send_json(result)

    def send_history(self, days):
        result = self.pet.station.history(days)
        if self.viewer and 'driveHistory' in result:
            result = {key: value for key, value in result.items() if key != 'driveHistory'}
        self.send_json(result)

    def incident_sources(self):
        with self.pet.lock:
            events = list(self.pet.events)
        return dict(worker_events=events,
                    security_events=self.access.activity.snapshot() if self.access.sessions else ())

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/boot-host':
            if not self.service_mode:
                self.send_error(404)
                return
            vitals = self.pet.boot_snapshot()
            self.send_json({key: vitals[key] for key in (
                'hostFresh', 'sampleAt', 'cpuPercent', 'memoryPercent', 'memoryTotal', 'uptimeSeconds', 'uptimeSource')})
        elif path == '/api/dashboard-layout':
            import dashboard_layouts
            return dashboard_layouts.handle(self)
        elif path == '/api/incidents':
            import incident_timeline
            try:
                result = incident_timeline.snapshot(self.pet.station, **self.incident_sources())
            except sqlite3.Error:
                return self.send_json({'error': 'Incident history unavailable.'}, 503)
            return self.send_json(result)
        elif path.startswith('/api/manage/'):
            return self.management_request(path.removeprefix('/api/manage/'))
        elif path == '/api/application-history':
            from application_history import history
            try:
                query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=2)
                result = history(self.pet.station, query)
            except ValueError:
                return self.send_json({'error': 'Select a configured application.'}, 400)
            except sqlite3.Error:
                return self.send_json({'error': 'History unavailable.'}, 503)
            return self.send_json(result)
        elif path == '/api/accounts':
            return self.account_request()
        elif path == '/api/admin-tools':
            return self.admin_request()
        elif path == '/api/health-report':
            from health_reports import summary
            try:
                query = parse_qs(urlsplit(self.path).query, max_num_fields=1, keep_blank_values=True)
                if query.get('days') not in (['1'], ['7'], ['30']):
                    raise ValueError
                self.send_json(summary(self.pet.station, int(query['days'][0])))
            except ValueError:
                self.send_json({'error': 'Choose 1, 7 or 30 days.'}, 400)
            except sqlite3.Error:
                self.send_json({'error': 'History unavailable.'}, 503)
        elif path == '/api/insights3':
            from web_reports import summary
            try:
                days = parse_qs(urlsplit(self.path).query, max_num_fields=2).get('days', ['1'])
                if days not in (['1'], ['7']):
                    raise ValueError
                self.send_json(summary(self.pet.station, int(days[0]), self.operator))
            except ValueError:
                self.send_json({'error': 'Choose a day or a week.'}, 400)
            except sqlite3.Error:
                self.send_json({'error': 'History unavailable.'}, 503)
        elif path == '/api/state':
            view = parse_qs(urlsplit(self.path).query).get('view', ['all'])[0]
            if view == 'diagnostics':
                view = 'developer'
            if view not in ('dashboard', 'pet', 'monitor', 'developer', 'all'):
                self.send_error(400)
                return
            if self.viewer:
                state = self.viewer_state(view)
            else:
                if view in ('dashboard', 'monitor', 'all') and self.pet.station.cfg.get('peers'):
                    self.pet.station.request_peers()
                if view in ('monitor', 'all'):
                    self.pet.station.request_inventory()
                state = self.pet.snapshot()
                if view == 'dashboard':
                    state.update(self.pet.station.snapshot(view, dashboard_uptime=True))
                else:
                    state.update(self.pet.station.snapshot(view))
                if view == 'monitor':
                    state['proxyDomains'] = {name: spec['domain'] for name, spec in self.pet.station.specs.items()
                                             if spec.get('kind') == 'caddy' and spec.get('domain')}
                    state['intelligence'] = self.pet.station.intelligence()
                if view in ('monitor', 'developer'):
                    state['localHardware'] = self.pet.station.insights.snapshot()
            if not self.viewer and view in ('dashboard', 'all'):
                updater = getattr(self.server, 'installed_updater', None)
                if updater is not None:
                    state['updates'] = updater.dashboard_status()
            if not state['vitals']['hostFresh'] and 'network' in state:
                state['network'] = [None, None]
            if self.access.sessions:
                state["browserLogin"] = True
                state["role"] = self.role
                if self.access.accounts and not self.viewer and not self.private:
                    state["browserAccounts"] = True
                    import dashboard_layouts
                    state['layoutScope'] = dashboard_layouts.session_scope(self)
                if not self.viewer and view == "developer":
                    state["securityEvents"] = self.access.activity.snapshot()
            self.send_json(state)
        elif path == '/api/summary':
            v = self.pet.current_vitals()
            self.send_json(dict(cpu=v['cpuPercent'], ram=v['memoryPercent'], disk=v['diskPercent'],
                                services=self.pet.station.healthy_count()))
        elif path == '/api/history':
            days = parse_qs(urlsplit(self.path).query).get('days', ['1'])[0]
            if days in ('5m', '15m', '1h'):
                self.send_history(days)
            elif days == 'live':
                self.send_json(self.pet.station.live_history())
            elif days in ('1', '7', '30'):
                self.send_history(int(days))
            else:
                self.send_error(400)
        elif path == '/api/push':
            self.send_json(dict(key=None if (self.service_mode or self.private or
                                             (self.viewer and self.access.accounts)) else self.pet.station.push.public))
        elif path == '/api/config-validation':
            self.send_json(diagnostics.configuration_status(require_file=self.require_config, access_validator=Access))
        elif path == '/api/event-history':
            try:
                query = parse_qs(urlsplit(self.path).query, max_num_fields=8)
                self.send_json(diagnostics.history(
                    self.pet.station, query, worker_events=self.pet.diagnostics()['events'],
                    security_events=self.access.activity.snapshot() if self.access.sessions else ()))
            except ValueError:
                self.send_json({'error': 'Invalid event filter'}, 400)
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
        if path == '/api/dashboard-layout':
            import dashboard_layouts
            return dashboard_layouts.handle(self)
        if path == '/api/incidents':
            import incident_timeline
            try:
                result = incident_timeline.annotate(self.pet.station, self.json_object(), **self.incident_sources())
            except (ValueError, RecursionError):
                return self.send_json({'error': 'Check the incident and annotation.'}, 400)
            except sqlite3.Error:
                return self.send_json({'error': 'Incident annotations unavailable.'}, 503)
            return self.send_json(result)
        if path.startswith('/api/manage/'):
            return self.management_request(path.removeprefix('/api/manage/'))
        if path == '/api/remote-access':
            tools = getattr(self.server, 'admin_tools', None)
            if self.private or self.viewer or self.service_mode or tools is None:
                return self.send_error(403)
            import remote_settings
            try:
                body = self.json_object()
                with management_access.legacy_guard(self, None) as allowed:
                    if allowed:
                        result = remote_settings.handle(tools, self.access, body)
                if not allowed:
                    return self.send_error(403)
            except ValueError as error:
                return self.send_json({'error': str(error)}, 400)
            except (OSError, KeyError, TypeError, RecursionError):
                return self.send_json({'error': 'Check local configuration and request fields.'}, 400)
            return self.send_json(result)
        if path == '/api/accounts':
            return self.account_request()
        if path == '/api/admin-tools':
            return self.admin_request()
        if path == '/api/poke':
            self.send_json({'pokes': self.pet.poke()})
        elif path in ('/api/simulate', '/api/demo'):
            self.send_json(self.pet.start_demo())
        elif path in ('/api/push', '/api/settings', '/api/ask', '/api/recover'):
            try:
                body = self.json_object()
                station = self.pet.station
                if path == '/api/push':
                    station.push.update(body)
                    self.send_json({'ok': True})
                elif path == '/api/settings':
                    with management_access.legacy_guard(self, None) as allowed:
                        if allowed:
                            result = station.configure(body)
                    if not allowed:
                        return self.send_error(403)
                    self.send_json(result)
                elif path == '/api/ask':
                    self.send_json(dict(message=station.report(str(body.get('question', ''))[:500])))
                elif body.get('confirm') is True and isinstance(body.get('name'), str):
                    with management_access.legacy_guard(self, 'docker') as allowed:
                        if allowed:
                            result = dict(message=station.recover(body['name'], manual=True))
                    if not allowed:
                        return self.send_error(403)
                    self.send_json(result)
                else:
                    raise ValueError('Explicit confirmation required')
            except (TypeError, ValueError) as error:
                self.send_json({'error': str(error)}, 400)
        else:
            self.send_json({'error': 'Unknown API route'}, 404)

    def send_head(self):
        target = Path(self.translate_path(self.path))
        url = urlsplit(self.path)
        try:
            if not target.is_relative_to(PUBLIC):
                raise OSError('Static path is outside the document root')
            try:
                checked_directory(target)
            except OSError:
                if url.path.endswith('/'):
                    raise
                stream, info = open_regular(target)
            else:
                if not url.path.endswith('/'):
                    self.send_response(301)
                    self.send_header('Location', urlunsplit(url._replace(path=url.path + '/')))
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return None
                for index in ('index.html', 'index.htm'):
                    try:
                        candidate = target / index
                        stream, info = open_regular(candidate)
                        target = candidate
                        break
                    except OSError:
                        continue
                else:
                    raise FileNotFoundError
        except OSError:
            self.send_error(404)
            return None

        try:
            self.send_response(200)
            self.send_header('Content-Type', 'application/manifest+json' if target.suffix == '.webmanifest' else self.guess_type(str(target)))
            self.send_header('Content-Length', str(info.st_size))
            self.send_header('Last-Modified', self.date_time_string(info.st_mtime))
            self.end_headers()
        except BaseException:
            stream.close()
            raise
        return stream


class DashboardServer(ThreadingHTTPServer):
    max_connections = 16
    request_queue_size = 16

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # Handler exceptions can include raw request data.
        pass

    def server_bind(self):
        if os.name == 'nt':
            # Windows SO_REUSEADDR can allow a second server on an active port.
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main(argv=None, *, ready=None, browser_setup=None, service_mode=False, stop_event=None, boot_host=None, installed_updater=None):
    parser = argparse.ArgumentParser(description='Run the ServerByte snow globe.')
    parser.add_argument('--host', default='127.0.0.1', choices=['127.0.0.1'])
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--note-interval', type=int, default=60)
    parser.add_argument('--docker-warmup', type=int, default=0, metavar='SECONDS')
    parser.add_argument('--require-config', action='store_true')
    args = parser.parse_args(argv)
    if not 0 <= args.docker_warmup <= 1800:
        parser.error('--docker-warmup must be between 0 and 1800 seconds')
    if args.note_interval < 1:
        parser.error('--note-interval must be at least one second')

    config_requested = args.require_config or setting('CONFIG') is not None
    args.require_config = config_requested or browser_setup is not None
    if service_mode:
        if browser_setup is not None or stop_event is None or not setting('DATA_DIR'):
            raise ValueError('Service requires an isolated data folder and stop event')
        cfg = {'services': {}}
    else:
        cfg = integrations.config(require_file=args.require_config)
    if browser_setup is not None:
        cfg = browser_setup(cfg)
    access = Access(cfg)
    try:
        with recovery_controller(cfg):
            if service_mode:
                serve(args, cfg, access, ready=ready, stop_event=stop_event)
            else:
                serve(args, cfg, access, ready=ready, boot_host=boot_host, installed_updater=installed_updater)
    except BlockingIOError:
        parser.error('Another recovery controller is active. Stop it before starting this instance.')
    except sqlite3.Error:
        parser.error('Cannot open the monitor database. Check for another instance or storage errors.')


def serve(args, cfg, access, *, ready=None, stop_event=None, boot_host=None, installed_updater=None):
    pet = Pet(Path(setting('DATA_DIR', ROOT / '.data')), boot_host=boot_host)
    pet.station = Station(pet, cfg, docker_warmup=args.docker_warmup)
    service = stop_event is not None
    handler = partial(Handler, pet=pet, access=access, service_mode=service,
                      require_config=getattr(args, 'require_config', False))
    gate = threading.Event()
    workers = []

    def start(target, *arguments):
        def run():
            gate.wait()
            if not pet.stop.is_set():
                target(*arguments)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        workers.append(worker)

    try:
        with DashboardServer((args.host, args.port), handler) as server:
            if not service:
                from admin_tools import AdminTools
                server.admin_tools = AdminTools(pet.station, port=server.server_port)
            # Join active HTTP handlers before a snapshot or service shutdown.
            server.daemon_threads = not service and installed_updater is None
            if installed_updater is not None:
                server.installed_updater = installed_updater
            start(pet.sample_loop, pet.station.pulse)
            start(pet.station.run)
            if not service:
                options = cfg.get('networkInsights', {})
                if any(options.get(k) for k in ('probesEnabled', 'measurementsEnabled', 'speedTestEnabled')):
                    start(pet.station.network_insights.run, pet.stop)
                start(pet.station.background)
                start(pet.note_loop, args.note_interval)
                if pet.trigger.key:
                    start(pet.trigger.run_loop)
            print(f'ServerByte is listening at http://{args.host}:{server.server_port}', flush=True)
            if installed_updater is not None:
                installed_updater.startup_check(pet.station)
            if ready is not None:
                ready(server, pet)
            if installed_updater is not None:
                installed_updater.accept_startup()
            gate.set()
            if service:
                server.timeout = 0.5
                while not stop_event.is_set():
                    server.handle_request()
            else:
                server.serve_forever(poll_interval=2)
    except KeyboardInterrupt:
        pass
    finally:
        pet.stop.set()
        gate.set()
        if installed_updater is not None:
            pet.station.drain(workers)
        elif service:
            for worker in workers:
                worker.join()
            pet.station.db.close()


if __name__ == '__main__':
    main()
