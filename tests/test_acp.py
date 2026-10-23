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
