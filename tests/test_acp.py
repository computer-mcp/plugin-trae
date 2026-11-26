import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'bin'))
from plugin_runtime import EventBuffer, Failure
from trae_acp import ACPPeer, NativeError


class ACPTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.events = EventBuffer()

    def peer(self, scenario='normal', initialize=True):
        with patch.dict(os.environ, {'TRAE_FIXTURE': scenario}):
            peer = ACPPeer(str(ROOT / 'tests/Fixtures/acp.py'), self.directory.name)
        self.addCleanup(peer.close)
        if initialize:
            peer.initialize('0.1.0', self.events)
        return peer

    def opened(self, scenario='normal'):
        peer = self.peer(scenario)
        peer.open_session('new', None, self.events)
        return peer

    def prompt_async(self, peer):
        stopped = threading.Event()
        result = {}

        def perform():
            try:
                result['value'] = peer.prompt('fixture', self.events, stopped, timeout=3)
            except Exception as error:
                result['error'] = error

        worker = threading.Thread(target=perform)
        worker.start()

        def cleanup():
            stopped.set()
            worker.join(6)
            self.assertFalse(worker.is_alive())

        self.addCleanup(cleanup)
        return stopped, worker, result

    def wait_permission(self, peer):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            pending = peer.permissions()
            if pending:
                return pending[0]
            time.sleep(.01)
        self.fail('ACP permission did not arrive')

    def test_negotiation_session_stream_exact_integer_and_cleanup(self):
        peer = self.opened()
        self.assertEqual(peer.prompt('fixture', self.events, threading.Event()), {'stopReason': 'end_turn'})
        event = self.events.page()['events'][0]['event']
        self.assertEqual(event['update']['_meta']['exact_integer'], 9007199254740993)
        command = json.loads((Path(self.directory.name) / 'native-process.json').read_text())['argv']
        self.assertEqual(command[:4], ['--sandbox', 'read-only', '--ask-for-approval', 'on-request'])
        peer.close()
        self.assertTrue(peer.cleanup_confirmed)

    def test_capabilities_required_before_session_dispatch(self):
        peer = self.peer('missing-capabilities')
        self.assertTrue(peer.supports('new'))
        for operation in ('load', 'resume', 'fork'):
            with self.subTest(operation=operation), self.assertRaises(Failure) as caught:
                peer.open_session(operation, 'native-session', self.events)
            self.assertEqual(caught.exception.code, 'unsupported_capability')

    def test_wrong_native_identity_is_rejected(self):
        peer = self.peer('wrong-version', initialize=False)
        with self.assertRaises(Failure) as caught:
            peer.initialize('0.1.0', self.events)
        self.assertEqual(caught.exception.code, 'incompatible_vendor')

    def test_wrong_native_version_is_rejected_before_acp_start(self):
        with self.assertRaises(Failure) as caught:
            self.peer('wrong-native-version', initialize=False)
        self.assertEqual(caught.exception.code, 'incompatible_vendor')
        self.assertFalse((Path(self.directory.name) / 'native-process.json').exists())

    def test_auth_error_is_explicit_and_does_not_authenticate(self):
        peer = self.peer('auth')
        with self.assertRaises(NativeError) as caught:
            peer.open_session('new', None, self.events)
        self.assertEqual(caught.exception.native_code, -32000)
        self.assertEqual(str(caught.exception), 'Authentication required')
        self.assertIsNone(peer.session_id)

    def test_existing_session_identity_and_fork_identity(self):
        for operation in ('load', 'resume', 'fork'):
            with self.subTest(operation=operation):
                peer = self.peer()
                result = peer.open_session(operation, 'original-native-id', self.events)
                expected = 'forked-native-session' if operation == 'fork' else 'original-native-id'
                self.assertEqual(result['session_id'], expected)
                peer.close()

    def test_early_update_cannot_bind_another_session(self):
        peer = self.peer('wrong-session')
        with self.assertRaises(Failure) as caught:
            peer.open_session('new', None, self.events)
        self.assertEqual(caught.exception.code, 'invalid_vendor_response')

    def test_explicit_permission_filters_persistent_options_and_consumes_once(self):
        peer = self.opened('permission')
        _, worker, result = self.prompt_async(peer)
        pending = self.wait_permission(peer)
        self.assertEqual([x['optionId'] for x in pending['options']], ['once', 'reject'])
        with self.assertRaises(Failure):
            peer.decide(pending['permission_id'], 'always')
        peer.decide(pending['permission_id'], 'once')
        with self.assertRaises(Failure):
            peer.decide(pending['permission_id'], 'once')
        worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result.get('value'), {'stopReason': 'end_turn'})
        outcome = json.loads((Path(self.directory.name) / 'permission-outcome.json').read_text())
        self.assertEqual(outcome['result'], {'outcome': {'outcome': 'selected', 'optionId': 'once'}})
        records = [row['event'] for row in self.events.page()['events']]
        self.assertEqual(records[0]['tool_call']['title'], 'Fixture file write')
        self.assertEqual(records[-1]['kind'], 'permission_response')
        self.assertTrue(records[-1]['response_written'])

    def test_cancel_resolves_pending_permission_without_approval(self):
        peer = self.opened('permission-cancel')
        stopped, worker, result = self.prompt_async(peer)
        self.wait_permission(peer)
        stopped.set()
        worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result.get('value'), {'stopReason': 'cancelled'})
        outcome = json.loads((Path(self.directory.name) / 'permission-outcome.json').read_text())
        self.assertEqual(outcome['result'], {'outcome': {'outcome': 'cancelled'}})

    def test_inconsistent_vendor_results_never_become_success(self):
        cases = [('wrong-correlation', 'invalid_vendor_response'), ('duplicate-json', 'invalid_vendor_response'),
                 ('oversized', 'frame_too_large'), ('bad-stop', 'invalid_vendor_response'),
                 ('eof', 'connection_closed'), ('permission-early-result', 'invalid_vendor_response'),
                 ('permission-wrong-session', 'invalid_vendor_response')]
        for scenario, expected in cases:
            with self.subTest(scenario=scenario):
                peer = self.opened(scenario)
                with self.assertRaises(Failure) as caught:
                    peer.prompt('fixture', self.events, threading.Event(), timeout=3)
                self.assertEqual(caught.exception.code, expected)
                self.assertTrue(peer.poisoned)
                peer.close()
                self.assertTrue(peer.cleanup_confirmed)

    def test_unadvertised_client_filesystem_method_is_not_executed(self):
        peer = self.opened('client-method')
        self.assertEqual(peer.prompt('fixture', self.events, threading.Event()), {'stopReason': 'end_turn'})
        outcome = json.loads((Path(self.directory.name) / 'unsupported-outcome.json').read_text())
        self.assertEqual(outcome['error']['code'], -32601)

    def test_fixture_observes_inherited_container_paths_and_persistent_state(self):
        root = Path(self.directory.name)
        variables = {}
        for name in ('HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME', 'TMPDIR'):
            directory = root / name
            directory.mkdir()
            variables[name] = str(directory)
        for count in (1, 2):
            with patch.dict(os.environ, variables):
                peer = self.opened('container')
            nonce = f'container-{count}'
            peer.prompt(json.dumps({'nonce': nonce, 'outside': {}}), self.events, threading.Event())
            peer.close()
            record = json.loads((root / 'host6-observation.json').read_text())
            self.assertEqual(record['nonce'], nonce)
            self.assertEqual(record['boundaries'], [])
            self.assertEqual(record['paths'], variables)
            self.assertTrue(Path(record['cwd']).samefile(root))
            for directory in variables.values():
                self.assertEqual((Path(directory) / 'trae-container-marker').read_text(), 'x' * count)

    def test_injected_cleanup_uncertainty_retains_session_turn_and_capacity(self):
        from plugin_runtime import Job
        from trae_sessions import Trae
        adapter = Trae(str(ROOT / 'tests/Fixtures/acp.py'), '0.1.0')
        self.addCleanup(adapter.shutdown)
        close = ACPPeer.close
        def uncertain(peer):
            close(peer)
            raise Failure('cleanup_unconfirmed', 'Injected missing cleanup receipt')
        with patch.dict(os.environ, {'TRAE_FIXTURE': 'normal'}), \
                patch('trae_sessions.os.getcwd', return_value=self.directory.name), \
                patch.object(ACPPeer, 'close', uncertain):
            for _ in range(4):
                handle = adapter.open({}, Job('session-origin'))['session_handle']
                session = adapter.session(handle)
                deadline = time.monotonic() + 5
                while session.info()['state'] != 'ready':
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.01)
                # A retained turn shares the same uncertain session ownership.
                turn = adapter.prompt({'session_handle': handle, 'prompt': 'fixture'}, Job('turn-origin'))['turn_id']
                while not adapter.turn(turn).done:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.01)
                adapter.session_close({'session_handle': handle}, Job())
                self.assertFalse(session.info()['cleanup_confirmed'])
                self.assertEqual(session.info()['cleanup_error']['code'], 'cleanup_unconfirmed')
                self.assertFalse(session.settled())
                self.assertEqual({r['state'] for r in session.work_resources()}, {'uncertain'})
                with self.assertRaises(Failure):
                    adapter.session_release({'session_handle': handle}, Job())
                with self.assertRaises(Failure):
                    adapter.turn_release({'turn_id': turn}, Job())
            with self.assertRaises(Failure) as caught:
                adapter.open({}, Job())
            self.assertEqual(caught.exception.code, 'capacity')
            self.assertEqual(len(adapter.work_resources()), 8)

    def test_queued_prompt_cancel_keeps_native_session_and_sibling_usable(self):
        from plugin_runtime import Job
        from trae_sessions import Trae

        adapter = Trae(str(ROOT / 'tests/Fixtures/acp.py'), '0.1.0')
        self.addCleanup(adapter.shutdown)
        job = Job()

        def wait_for(read, predicate):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                value = read()
                if predicate(value):
                    return value
                time.sleep(.01)
            self.fail(f'Session or turn did not reach its expected state: {value}')

        def start(handle, prompt):
            return adapter.prompt({'session_handle': handle, 'prompt': prompt}, job)['turn_id']

        def result(turn):
            return wait_for(lambda: adapter.turn_result({'turn_id': turn}, job),
                            lambda value: value['completed'])

        with patch.dict(os.environ, {'TRAE_FIXTURE': 'normal'}), \
                patch('trae_sessions.os.getcwd', return_value=self.directory.name):
            first, sibling = [adapter.open({}, job)['session_handle'] for _ in range(2)]
            for handle in (first, sibling):
                wait_for(lambda: adapter.session_status({'session_handle': handle}, job),
                         lambda value: value['state'] == 'ready')

        peer = adapter.session(first).peer
        sibling_peer = adapter.session(sibling).peer
        arrived, proceed = threading.Event(), threading.Event()
        prompt = peer.prompt

        def before_dispatch(*args):
            arrived.set()
            if not proceed.wait(8):
                raise AssertionError('Prompt dispatch barrier timed out')
            return prompt(*args)

        with patch.object(peer, 'prompt', side_effect=before_dispatch), \
                patch.object(peer.process, 'send', wraps=peer.process.send) as writes:
            try:
                turn = start(first, 'cancel before dispatch')
                self.assertTrue(arrived.wait(8))
                adapter.turn_cancel({'turn_id': turn}, job)
            finally:
                proceed.set()
            cancelled = result(turn)
            self.assertEqual(cancelled['state'], 'cancelled')
            self.assertEqual(cancelled['error']['code'], 'cancelled')
            self.assertIsNone(cancelled['native'])
            writes.assert_not_called()

        self.assertFalse(peer.poisoned)
        self.assertEqual(result(start(first, 'next prompt'))['native'], {'stopReason': 'end_turn'})
        self.assertEqual(result(start(sibling, 'sibling prompt'))['native'], {'stopReason': 'end_turn'})
        self.assertIs(adapter.session(first).peer, peer)
        self.assertIs(adapter.session(sibling).peer, sibling_peer)

    def test_transaction_admission_and_prompt_timeout(self):
        peer = self.opened('cancel')
        _, worker, result = self.prompt_async(peer)
        deadline = time.monotonic() + 2
        while not (Path(self.directory.name) / 'prompt-started').exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)
        with self.assertRaises(Failure) as caught:
            peer.prompt('second', self.events, threading.Event())
        self.assertEqual(caught.exception.code, 'session_busy')
        worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result['error'].code, 'timeout')
        self.assertTrue(peer.poisoned)


if __name__ == '__main__':
    unittest.main()
