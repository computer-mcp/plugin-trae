import json
from pathlib import Path
import tempfile
import time
import unittest
import uuid

from support import PackagedAdapterTestCase, wait_file, wait_stopped

WORK_URI = 'computer-mcp://runtime/work/v1'


class AdapterTests(PackagedAdapterTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def client(self, scenario='normal'):
        return self.start_client(self.directory.name, {'TRAE_FIXTURE': scenario})

    def poll(self, client, name, args, predicate, *, may_fail=False):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            result = client.call(name, args)
            if not may_fail:
                self.assertFalse(result['result']['isError'], result)
            value = client.value(result)
            if predicate(value):
                return value
            time.sleep(.03)
        self.fail('Adapter did not reach expected state')

    def open(self, client, origin=None, **args):
        reply = client.wait(client.begin('trae.session.open', args, origin))
        self.assertFalse(reply['result']['isError'], reply)
        handle = client.value(reply)['session_handle']
        state = self.poll(client, 'trae.session.status', {'session_handle': handle},
                          lambda x: x['state'] == 'ready')
        expected = ('forked-native-session' if args.get('operation') == 'fork'
                    else args.get('native_session_id', 'native-session'))
        self.assertEqual(state['native_session_id'], expected)
        return handle

    def test_full_session_turn_and_work_lifetime(self):
        client = self.client()
        origin, turn_origin = str(uuid.uuid4()), str(uuid.uuid4())
        session = self.open(client, origin)
        result = client.wait(client.begin('trae.session.prompt', {'session_handle': session, 'prompt': 'fixture'}, turn_origin))
        turn = client.value(result)['turn_id']
        done = self.poll(client, 'trae.turn.result', {'turn_id': turn}, lambda x: x['completed'])
        self.assertEqual(done['native']['stopReason'], 'end_turn')
        command = wait_file(Path(self.directory.name) / 'native-process.json')['argv']
        self.assertEqual(command[:4], ['--sandbox', 'read-only', '--ask-for-approval', 'on-request'])
        page = client.value(client.call('trae.turn.events', {'turn_id': turn, 'limit': 1}))
        self.assertEqual(page['events'][0]['event']['update']['_meta']['exact_integer'], 9007199254740993)
        closed = client.value(client.call('trae.session.close', {'session_handle': session}, timeout=15))
        self.assertTrue(closed['cleanup_confirmed'])
        work = client.request('resources/read', {'uri': WORK_URI})
        snapshot = json.loads(work['result']['contents'][0]['text'])
        self.assertEqual({(r['id'], r['acquired_by']) for r in snapshot['resources']},
                         {(session, origin), (turn, turn_origin)})
        self.assertFalse(client.call('trae.session.release', {'session_handle': session})['result']['isError'])
        after = json.loads(client.request('resources/read', {'uri': WORK_URI})['result']['contents'][0]['text'])
        self.assertEqual(after['resources'], [])
        self.assertGreater(after['revision'], snapshot['revision'])

    def test_tool_risks_and_continuations_are_explicit(self):
        client = self.client()
        tools = {t['name']: t for t in client.request('tools/list')['result']['tools']}
        self.assertEqual(len(tools), 13)
        readonly = {name for name, tool in tools.items() if tool['annotations']['readOnlyHint']}
        contribution = self.manifest['mcp'][0]
        self.assertEqual(set(contribution['tool_requirements']), readonly)
        signature = self.package_root / contribution['vendor_execution']['signature']
        self.assertEqual(set(json.loads(signature.read_text())['tools']), tools.keys())
        self.assertTrue(all('requirements' not in tool for tool in tools.values()))
        self.assertEqual(tools['trae.permissions.respond']['_meta']['io.github.computer-mcp/risk'], 'full-shell')
        self.assertEqual(tools['trae.session.prompt']['_meta']['io.github.computer-mcp/continuation']['selectors'],
                         [{'kind': 'trae.session', 'handles': {'id': '/session_handle'}}])
        self.assertTrue(all(t['_meta']['io.github.computer-mcp/work']['uri'] == WORK_URI for t in tools.values()))

    def test_native_auth_failure_is_retained_after_cleanup(self):
        client = self.client('auth')
        handle = client.value(client.call('trae.session.open'))['session_handle']
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            result = client.call('trae.session.status', {'session_handle': handle})
            status = client.value(result)
            if status['completed']:
                break
            time.sleep(.03)
        self.assertTrue(result['result']['isError'])
        self.assertEqual(status['error'], {
            'code': 'native_error', 'native_code': -32000, 'message': 'Authentication required',
        })
        self.assertIsNone(status['native_session_id'])
        self.assertTrue(status['cleanup_confirmed'])
        self.assertFalse(client.call('trae.session.release', {'session_handle': handle})['result']['isError'])

    def test_permission_is_not_answered_until_explicit_response(self):
        client = self.client('permission')
        session = self.open(client)
        turn = client.value(client.call('trae.session.prompt', {'session_handle': session, 'prompt': 'fixture'}))['turn_id']
        requests = self.poll(client, 'trae.permissions.list', {'session_handle': session}, lambda x: bool(x['requests']))
        self.assertFalse((Path(self.directory.name) / 'permission-outcome.json').exists())
        pending = requests['requests'][0]
        self.assertEqual([option['optionId'] for option in pending['options']], ['once', 'reject'])
        args = {'session_handle': session, 'permission_id': pending['permission_id'], 'option_id': 'always'}
        self.assertTrue(client.call('trae.permissions.respond', args)['result']['isError'])
        args['option_id'] = 'reject'
        self.assertFalse(client.call('trae.permissions.respond', args)['result']['isError'])
        self.poll(client, 'trae.turn.result', {'turn_id': turn}, lambda x: x['completed'])
        outcome = wait_file(Path(self.directory.name) / 'permission-outcome.json')
        self.assertEqual(outcome['result'], {'outcome': {'outcome': 'selected', 'optionId': 'reject'}})
        page = client.value(client.call('trae.turn.events', {'turn_id': turn}))
        records = [row['event'] for row in page['events']]
        self.assertEqual(records[0]['tool_call']['title'], 'Fixture file write')
        self.assertEqual(records[-1]['kind'], 'permission_response')
        self.assertTrue(records[-1]['response_written'])
        self.assertTrue(client.call('trae.permissions.respond', args)['result']['isError'])

    def test_session_close_cancels_native_turn_and_confirms_cleanup(self):
        client = self.client('cancel')
        session = self.open(client)
        turn = client.value(client.call('trae.session.prompt', {'session_handle': session, 'prompt': 'fixture'}))['turn_id']
        deadline = time.monotonic() + 4
        while not (Path(self.directory.name) / 'prompt-started').exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        closed = client.value(client.call('trae.session.close', {'session_handle': session}, timeout=15))
        self.assertTrue(closed['cleanup_confirmed'])
        result = client.value(client.call('trae.turn.result', {'turn_id': turn}))
        self.assertEqual(result['state'], 'cancelled')
        self.assertTrue(result['completed'])
        pid = wait_file(Path(self.directory.name) / 'native-process.json')['pid']
        wait_stopped([pid])

    def test_eof_retires_owned_native_session(self):
        client = self.client('cancel')
        session = self.open(client)
        client.call('trae.session.prompt', {'session_handle': session, 'prompt': 'fixture'})
        pid = wait_file(Path(self.directory.name) / 'native-process.json')['pid']
        client.close()
        wait_stopped([pid])

    def test_invalid_arguments_and_unknown_handles_fail_before_work(self):
        client = self.client()
        for args in ({'sandbox': 'danger-full-access'}, {'operation': 'resume'},
                     {'native_session_id': 'unbound'}, {'cwd': '/'}):
            self.assertTrue(client.call('trae.session.open', args)['result']['isError'])
        self.assertTrue(client.call('trae.turn.result', {'turn_id': 'foreign'})['result']['isError'])
        self.assertEqual(client.value(client.call('trae.session.list'))['sessions'], [])

    def test_existing_session_operations_preserve_native_identity_except_for_fork(self):
        client = self.client()
        for operation in ('load', 'resume', 'fork'):
            with self.subTest(operation=operation):
                self.open(client, operation=operation, native_session_id='original-native-id')

    def test_startup_failures_are_reported_with_confirmed_cleanup(self):
        cases = [
            ('wrong-native-version', {}, 'incompatible_vendor'),
            ('wrong-version', {}, 'incompatible_vendor'),
            ('wrong-session', {}, 'invalid_vendor_response'),
            *[('missing-capabilities', {'operation': operation, 'native_session_id': 'old-session'},
               'unsupported_capability') for operation in ('load', 'resume', 'fork')],
        ]
        for scenario, args, code in cases:
            with self.subTest(scenario=scenario, args=args):
                work = self.enterContext(tempfile.TemporaryDirectory())
                client = self.start_client(work, {'TRAE_FIXTURE': scenario})
                opened = client.value(client.call('trae.session.open', args))
                status = self.poll(client, 'trae.session.status', {
                    'session_handle': opened['session_handle'],
                }, lambda value: value['completed'], may_fail=True)
                self.assertEqual(status['state'], 'failed')
                self.assertEqual(status['error']['code'], code)
                self.assertTrue(status['cleanup_confirmed'])
                if scenario == 'wrong-native-version':
                    self.assertFalse((Path(work) / 'native-process.json').exists())
                client.close()

    def test_invalid_native_exchange_fails_the_turn_and_retires_the_session(self):
        cases = [
            ('wrong-correlation', 'invalid_vendor_response'),
            ('duplicate-json', 'invalid_vendor_response'),
            ('oversized', 'frame_too_large'),
            ('bad-stop', 'invalid_vendor_response'),
            ('eof', 'connection_closed'),
            ('permission-early-result', 'invalid_vendor_response'),
            ('permission-wrong-session', 'invalid_vendor_response'),
        ]
        for scenario, code in cases:
            with self.subTest(scenario=scenario):
                client = self.client(scenario)
                session = self.open(client)
                args = {'session_handle': session}
                turn = client.value(client.call('trae.session.prompt', {
                    **args, 'prompt': 'fixture', 'timeout_seconds': 3,
                }))['turn_id']
                result = self.poll(client, 'trae.turn.result', {'turn_id': turn},
                                   lambda value: value['completed'], may_fail=True)
                self.assertEqual(result['state'], 'failed')
                self.assertEqual(result['error']['code'], code)
                status = self.poll(client, 'trae.session.status', args,
                                   lambda value: value['completed'], may_fail=True)
                self.assertTrue(status['cleanup_confirmed'])
                client.close()

    def test_unadvertised_client_method_returns_method_not_found(self):
        client = self.client('client-method')
        session = self.open(client)
        turn = client.value(client.call('trae.session.prompt', {
            'session_handle': session, 'prompt': 'fixture',
        }))['turn_id']
        self.poll(client, 'trae.turn.result', {'turn_id': turn}, lambda value: value['completed'])
        self.assertEqual(wait_file(Path(self.directory.name) / 'unsupported-outcome.json')
                         ['error']['code'], -32601)

    def test_live_session_cannot_be_released(self):
        client = self.client()
        session = self.open(client)
        self.assertTrue(client.call('trae.session.release', {'session_handle': session})['result']['isError'])
        self.assertEqual(client.value(client.call('trae.session.status', {'session_handle': session}))['state'], 'ready')

    def test_native_sessions_are_bounded_and_capacity_is_recovered_after_close(self):
        client = self.client()
        handles = [self.open(client) for _ in range(4)]
        refused = client.call('trae.session.open')
        self.assertEqual(client.value(refused)['error']['code'], 'capacity')
        client.call('trae.session.close', {'session_handle': handles[0]}, timeout=15)
        reopened = self.open(client)
        self.assertNotIn(reopened, handles)

    def test_permission_reference_cannot_cross_sessions(self):
        client = self.client('permission')
        first, second = self.open(client), self.open(client)
        client.call('trae.session.prompt', {'session_handle': first, 'prompt': 'fixture'})
        pending = self.poll(client, 'trae.permissions.list', {'session_handle': first}, lambda x: bool(x['requests']))['requests'][0]
        refused = client.call('trae.permissions.respond', {'session_handle': second,
            'permission_id': pending['permission_id'], 'option_id': 'once'})
        self.assertTrue(refused['result']['isError'])
        self.assertFalse((Path(self.directory.name) / 'permission-outcome.json').exists())

    def test_concurrent_prompt_admission_preserves_first_turn_until_deadline(self):
        client = self.client('cancel')
        session = self.open(client)
        first = client.value(client.call('trae.session.prompt', {
            'session_handle': session, 'prompt': 'first', 'timeout_seconds': 2,
        }))['turn_id']
        refused = client.call('trae.session.prompt', {'session_handle': session, 'prompt': 'second'})
        self.assertEqual(client.value(refused)['error']['code'], 'session_busy')
        self.assertEqual(client.value(client.call('trae.session.status', {'session_handle': session}))['active_turn'], first)
        self.assertTrue(client.call('trae.turn.release', {'turn_id': first})['result']['isError'])
        expired = self.poll(client, 'trae.turn.result', {'turn_id': first},
                            lambda value: value['completed'], may_fail=True)
        self.assertEqual(expired['error']['code'], 'timeout')

    def test_completed_turn_retention_evicts_only_old_results(self):
        client = self.client()
        session = self.open(client)
        turns = []
        for _ in range(9):
            turn = client.value(client.call('trae.session.prompt', {'session_handle': session, 'prompt': 'fixture'}))['turn_id']
            turns.append(turn)
            self.poll(client, 'trae.turn.result', {'turn_id': turn}, lambda x: x['completed'])
        self.assertEqual(client.value(client.call('trae.turn.result', {'turn_id': turns[0]}))['error']['code'], 'unknown_turn')
        self.assertFalse(client.call('trae.turn.result', {'turn_id': turns[1]})['result']['isError'])
        self.assertEqual(client.value(client.call('trae.session.status', {'session_handle': session}))['state'], 'ready')

    def test_unbound_work_is_never_presented_as_host_bound(self):
        client = self.client()
        self.open(client)
        work = client.request('resources/read', {'uri': WORK_URI})
        self.assertIn('error', work)

    def test_abrupt_adapter_exit_retires_its_native_process(self):
        client = self.client('cancel')
        self.open(client)
        pid = wait_file(Path(self.directory.name) / 'native-process.json')['pid']
        client.process.kill()
        client.process.wait(timeout=5)
        wait_stopped([pid])


if __name__ == '__main__':
    unittest.main()
