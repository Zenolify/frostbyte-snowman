import json
import os
import tempfile
import threading
import unittest
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import burn
import llm
import responder
from pet import Pet
from server import Handler
from trigger_recovery import TriggerRecovery

LLM_ENV = {'FROSTBYTE_LLM_BASE_URL': 'https://example.invalid', 'FROSTBYTE_LLM_MODEL': 'test'}


class ResponderTests(unittest.TestCase):
    def test_parse_decision_accepts_only_listed_actions(self):
        self.assertEqual(responder.parse_decision('{"action": "stop_burn", "reason": " burner is hot "}'), ('stop_burn', 'burner is hot'))
        self.assertEqual(responder.parse_decision('```json\n{"action": "none", "reason": "fine"}\n```'), ('none', 'fine'))
        for bad in ('{"action": "rm -rf /", "reason": "x"}', '{"action": "none"}', '{"action": "none", "reason": 3}',
                    '[1]', 'not json', '', None):
            self.assertIsNone(responder.parse_decision(bad), bad)

    def test_reason_is_truncated(self):
        _, reason = responder.parse_decision(json.dumps({'action': 'none', 'reason': 'x' * 500}))
        self.assertEqual(len(reason), 200)

    def test_top_processes_keeps_names_and_cpu_only(self):
        output = 'PID COMMAND %CPU\n 11 python3 93.0\n 12 sshd 0.1\n'
        with patch('responder.subprocess.run', return_value=MagicMock(stdout=output)):
            self.assertEqual(responder.top_processes(), [{'name': 'python3', 'cpu': '93.0'}, {'name': 'sshd', 'cpu': '0.1'}])
        with patch('responder.subprocess.run', side_effect=OSError):
            self.assertEqual(responder.top_processes(), [])

    def test_llm_chat_returns_none_when_unconfigured_or_failing(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(llm.configured())
            self.assertIsNone(llm.chat([]))
        with patch.dict(os.environ, LLM_ENV), patch('llm.urlopen', side_effect=OSError):
            self.assertIsNone(llm.chat([]))


class PetResponderTests(unittest.TestCase):
    def pet(self, directory):
        pet = Pet(Path(directory))
        pet.burn = MagicMock()
        return pet

    def test_model_decision_runs_the_action_and_is_logged(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = self.pet(directory)
            with patch('pet.responder.top_processes', return_value=[]), \
                    patch('pet.responder.decide', return_value=('stop_burn', 'The burner owns the CPU.')):
                pet.respond('cpu')
            pet.burn.stop.assert_called_once()
            self.assertEqual(pet.events[0]['title'], 'AI chose stop_burn')
            self.assertEqual(pet.events[0]['detail'], 'The burner owns the CPU.')
            self.assertFalse(pet.responding)

    def test_pause_diary_holds_notes_for_a_minute(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = self.pet(directory)
            with patch('pet.responder.top_processes', return_value=[]), \
                    patch('pet.responder.decide', return_value=('pause_diary', 'Give it a minute.')):
                pet.respond('cpu')
            self.assertGreater(pet.diary_hold_until, 0)
            with patch('pet.write_note') as write_note, patch.object(pet.stop, 'wait', side_effect=[False, True]):
                pet.note_loop(1)
            write_note.assert_not_called()

    def test_unusable_answer_is_recorded_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = self.pet(directory)
            with patch('pet.responder.top_processes', return_value=[]), patch('pet.responder.decide', return_value=None):
                pet.respond('disk')
            pet.burn.stop.assert_not_called()
            self.assertEqual(pet.events[0]['title'], 'AI responder unavailable')

    def test_maybe_respond_needs_a_model_and_respects_the_cooldown(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = self.pet(directory)
            with patch.dict(os.environ, {}, clear=True), patch('pet.threading.Thread') as thread:
                pet.maybe_respond('cpu')
                thread.assert_not_called()
            with patch.dict(os.environ, LLM_ENV), patch('pet.threading.Thread') as thread:
                pet.maybe_respond('cpu')
                pet.responding = False
                pet.maybe_respond('cpu')
                self.assertEqual(thread.call_count, 1)

    def test_diagnostics_expose_history_burn_and_ai(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            pet.history.append({'cpu': 5, 'disk': 40})
            state = pet.diagnostics()
            self.assertEqual(state['history'], [{'cpu': 5, 'disk': 40}])
            self.assertEqual(state['burn'], {'active': False, 'retryAfter': 0})
            self.assertIn('enabled', state['ai'])


    def test_state_shows_the_latest_ai_decision_and_recap_for_the_main_page(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            self.assertIsNone(pet.snapshot()['ai'])
            self.assertEqual(pet.snapshot()['recap'], {'status': 'disabled', 'summary': None, 'writer': None})
            pet.record_event('demo', 'Other', 'ignored')
            pet.record_event('ai', 'AI chose none', 'Nothing to fix.')
            pet.record_event('storage', 'Newer, not AI', 'ignored')
            latest = pet.snapshot()['ai']
            self.assertEqual((latest['title'], latest['detail']), ('AI chose none', 'Nothing to fix.'))
            self.assertEqual(pet.diagnostics()['ai']['actions'], list(responder.ACTIONS))
            self.assertEqual(pet.diagnostics()['ai']['latest'], latest)


class BurnerTests(unittest.TestCase):
    def test_burn_starts_once_then_cools_down_and_can_be_stopped(self):
        process = MagicMock()
        process.poll.return_value = None
        burner = burn.Burner()
        with patch('burn.subprocess.Popen', return_value=process) as popen, patch('burn.os.cpu_count', return_value=2):
            self.assertEqual(burner.start(), 2)
            self.assertEqual(popen.call_count, 2)
            self.assertEqual(burner.start(), 0)
            self.assertEqual(burner.stop(), 2)
            self.assertEqual(process.terminate.call_count, 2)
            self.assertFalse(burner.snapshot()['active'])
            self.assertGreater(burner.snapshot()['retryAfter'], 0)
            self.assertEqual(burner.start(), 0)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.pet = Pet(Path(self.directory.name))
        self.pet.burn = MagicMock()
        self.pet.burn.start.return_value = 2
        self.pet.burn.snapshot.return_value = {'active': True, 'retryAfter': 30}
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Handler, pet=self.pet))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.directory.cleanup()

    def call(self, path, method='GET'):
        with urlopen(Request(self.base + path, method=method), timeout=5) as response:
            return response.status, json.load(response)

    def test_state_poke_and_unknown_routes(self):
        self.assertIn('vitals', self.call('/api/state')[1])
        self.assertEqual(self.call('/api/poke', 'POST')[1], {'pokes': 1})
        with self.assertRaises(HTTPError) as error:
            self.call('/api/nope')
        self.assertEqual(error.exception.code, 404)

    def test_burn_route_returns_429_with_retry_after_during_cooldown(self):
        status, body = self.call('/api/burn', 'POST')
        self.assertEqual((status, body['active']), (200, True))
        self.assertEqual(self.pet.events[0]['title'], 'Live CPU burn started')
        self.pet.burn.start.return_value = 0
        with self.assertRaises(HTTPError) as error:
            self.call('/api/burn', 'POST')
        self.assertEqual(error.exception.code, 429)
        self.assertEqual(error.exception.headers['Retry-After'], '30')

    def test_diagnostics_route_includes_the_new_fields(self):
        _, body = self.call('/api/diagnostics')
        for key in ('history', 'burn', 'ai', 'trigger'):
            self.assertIn(key, body)


class TriggerClientTests(unittest.TestCase):
    def client(self, **env):
        with patch.dict(os.environ, {'TRIGGER_SECRET_KEY': 'key', **env}):
            return TriggerRecovery(threading.Event())

    def test_disabled_without_a_key(self):
        with patch.dict(os.environ, {}, clear=True):
            client = TriggerRecovery(threading.Event())
        client.enqueue('live', [])
        self.assertEqual(client.snapshot()['status'], 'disabled')

    def test_payload_carries_ai_actions_and_simulation_is_sent_once(self):
        client = self.client(FROSTBYTE_TRIGGER_DEMO='1')
        client.enqueue('live', [{'job': 'a', 'result': 'b'}], ['AI chose stop_burn: hot'])
        _, payload = client.work.get_nowait()
        self.assertEqual(payload['actions'], ['AI chose stop_burn: hot'])
        client.update(status='completed')
        client.enqueue('simulation', [])
        client.update(status='completed')
        client.work.get_nowait()
        client.enqueue('simulation', [])
        self.assertTrue(client.work.empty())

    def test_poll_reads_summary_and_writer_or_failure(self):
        client = self.client()
        with patch.object(client, 'request', return_value={'status': 'COMPLETED', 'output': {'summary': 'ok', 'writer': 'model'}}), \
                patch.object(client.stop, 'wait', return_value=False):
            client.poll('run_1')
        self.assertEqual((client.snapshot()['status'], client.snapshot()['summary'], client.snapshot()['writer']), ('completed', 'ok', 'model'))
        with patch.object(client, 'request', return_value={'status': 'FAILED'}), patch.object(client.stop, 'wait', return_value=False):
            client.poll('run_2')
        self.assertEqual(client.snapshot()['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
