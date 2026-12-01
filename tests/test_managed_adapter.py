"""Drive the packaged adapter through a local Host carrier and real fixture ACP pipes."""

import base64
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from support import Client, PackagedAdapterTestCase, PEER, ROOT

CAPABILITY = 'io.github.computer-mcp/vendor-execution-v1'


class CarrierFixture:
    def __init__(self, directory, scenario, signature):
        self.directory = directory
        self.scenario = scenario
        self.signature = signature
        self.server, self.adapter = socket.socketpair()
        self.acquisitions = {}
        self.handles = {}
        self.effects = []
        self.refuse_answer = False
        self.withhold_retirement = False
        self.defer_prompt = False
        self.prompt_queued = threading.Event()
        self.bind_entered = threading.Event()
        self.allow_bind = threading.Event()
        self.allow_bind.set()
        self.error = None
        self.thread = threading.Thread(target=self.serve)
        self.thread.start()

    def serve(self):
        try:
            with self.server.makefile('rb') as requests:
                for line in requests:
                    request = json.loads(line)
                    reply = self.respond(request)
                    if reply is not None:
                        self.reply(request['id'], reply)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self.error = error
        finally:
            self.server.close()
            for record in self.acquisitions.values():
                self.retire(record)

    def reply(self, request_id, body):
        self.server.sendall(json.dumps({'id': request_id, **body}).encode() + b'\n')

    def respond(self, request):
        op = request['op']
        if op == 'initialize':
            assert request['capability'] == CAPABILITY
            return {'result': {'capability': CAPABILITY}}
        key, call = request['acquisition'], request['call']
        if op == 'detach' and key == call:
            assert key not in self.acquisitions
            self.acquisitions[key] = {'probe': str(uuid.uuid4()), 'workload': str(uuid.uuid4()),
                                      'process': None, 'turn': None, 'cursor': 0, 'tokens': set()}
        record = self.acquisitions[key]
        if op not in ('read', 'pending'):
            self.effects.append((key, op, request.get('kind')))
        result = {}
        if op == 'detach' and call != key:
            assert record['turn'] is None
            record['turn'] = call
        elif op == 'bind':
            self.bind_entered.set()
            if not self.allow_bind.wait(5):
                raise AssertionError('Fixture bind gate timed out')
            self.handles[request['session']] = key
            result = {name: record[name] for name in ('probe', 'workload')}
        elif op == 'probe':
            assert request['child'] == record['probe']
            probe = subprocess.run([sys.executable, str(PEER), *self.signature['probe']],
                                   capture_output=True, timeout=3, check=True)
            assert probe.stdout.decode() == self.signature['version_stdout']
            record['checked'] = True
        elif op == 'launch':
            assert record['checked'] and record['process'] is None
            record['process'] = subprocess.Popen(
                [sys.executable, str(PEER), *self.signature['workload']], cwd=self.directory,
                env={'TRAE_FIXTURE': self.scenario}, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            record['pid'] = record['process'].pid
        elif op == 'read':
            process = record['process']
            assert process is not None and request['after'] == record['cursor']
            if select.select([process.stdout], [], [], .01)[0]:
                data = os.read(process.stdout.fileno(), 65536)
                if data:
                    record['cursor'] += 1
                    return {'result': {'data': base64.b64encode(data).decode(),
                                       'cursor': record['cursor']}}
                return {'result': {'eof': True}}
            return {'result': {'eof': False}}
        elif op == 'write':
            kind, token = request['kind'], request.get('token')
            if 'frame' in request:
                data = base64.b64decode(request['data'], validate=True)
                frame, received = record.setdefault('frame', (request['frame'], bytearray()))
                assert frame == request['frame'] and request['offset'] == len(received)
                assert len(data) <= 196608
                received.extend(data)
                if not request['final']:
                    return {'result': {}}
                del record['frame']
                request['data'] = received.decode('utf-8')
            if kind == 'answer' and self.refuse_answer:
                return {'error': 'vendor_effect_denied'}
            if token is not None:
                record['tokens'].remove(token)
            if kind == 'prompt':
                assert call == record['turn']
                if self.defer_prompt:
                    self.defer_prompt = False
                    record['queued_write'] = request['id']
                    self.prompt_queued.set()
                    return None
                record['dispatched'] = True
            if kind == 'cancel':
                assert call == record['turn'] and record['stopping'] and record['dispatched']
            record['process'].stdin.write(request['data'].encode() + b'\n')
            record['process'].stdin.flush()
        elif op == 'pending':
            record['tokens'].add(request['token'])
        elif op == 'stop':
            assert record['turn'] is not None
            record['stopping'] = True
            if (request_id := record.pop('queued_write', None)) is not None:
                self.reply(request_id, {'error': 'vendor_queued_cancelled'})
            result = {'turn': record['turn'], 'dispatched': record.get('dispatched', False), 'sent': False}
        elif op == 'finish' and call != key:
            assert record['turn'] == call and not record['tokens']
            record.update(turn=None, dispatched=False, stopping=False)
        elif op == 'retire':
            self.retire(record)
            result = dict(retired=True, probe_settled=True,
                          workload_settled=not self.withhold_retirement)
        else:
            assert op in ('ready', 'detach', 'finish'), request
        return {'result': result}

    @staticmethod
    def retire(record):
        process = record.pop('process', None)
        if process is None:
            return
        try:
            process.stdin.close()
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        finally:
            process.stdout.close()
            process.stderr.close()

    def trace(self, handle):
        record = self.acquisitions[self.handles[handle]]
        data = (self.directory / f'trae-native-{record["pid"]}.jsonl').read_text()
        return [json.loads(line) for line in data.split('\n')[:-1]]

    def close(self):
        self.allow_bind.set()
        self.adapter.close()
        self.thread.join(5)
        if self.thread.is_alive():
            self.server.shutdown(socket.SHUT_RDWR)
            self.thread.join(5)
        if self.thread.is_alive():
            raise AssertionError('Fixture carrier did not stop')
        if self.error:
            raise self.error


class ManagedTraeTests(PackagedAdapterTestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def managed(self, scenario='managed'):
        declaration = self.manifest['mcp'][0]['vendor_execution']
        signature = json.loads((self.package_root / declaration['signature']).read_text())
        host = CarrierFixture(self.directory, scenario, signature)
        self.addCleanup(host.close)
        fd = host.adapter.fileno()
        bootstrap = (
            'import os,sys; fd=int(sys.argv[1]); '
            'os.dup2(fd,3); os.set_inheritable(3,True); '
            'os.close(fd) if fd!=3 else None; os.execv(sys.argv[2],sys.argv[2:])'
        )
        client = self.start_client(self.directory, {
            'COMPUTER_MCP_HOST_CONTEXT': CAPABILITY, 'COMPUTER_MCP_HOST_FD': '3',
            'TRAE_CLI_EXECUTABLE': '/unavailable/standalone/traecli',
        }, [sys.executable, '-B', '-c', bootstrap, str(fd), str(self.adapter),
            '--host-vendor-execution', '--executable', '/unavailable/standalone/traecli'],
            pass_fds=(fd,))
        host.adapter.close()
        return client, host

    def call(self, client, tool, args=None):
        return client.wait(client.begin('trae.' + tool, args or {}, str(uuid.uuid4())), timeout=15)

    def value(self, client, tool, args=None):
        response = self.call(client, tool, args)
        self.assertFalse(response['result']['isError'], response)
        return Client.value(response)

    def wait_for(self, client, tool, args, condition, seconds=8):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = Client.value(self.call(client, tool, args))
            if condition(value):
                return value
            time.sleep(.02)
        self.fail(f'{tool} did not settle: {value}')

    def open(self, client):
        handle = self.value(client, 'session.open')['session_handle']
        state = self.wait_for(client, 'session.status', {'session_handle': handle},
                              lambda value: value['state'] != 'starting')
        self.assertEqual(state['state'], 'ready', state)
        return handle

    def start(self, client, handle, prompt):
        return self.value(client, 'session.prompt',
                          {'session_handle': handle, 'prompt': prompt})['turn_id']

    def result(self, client, turn):
        return self.wait_for(client, 'turn.result', {'turn_id': turn}, lambda value: value['completed'])

    def test_authentication_required_status_is_retained_and_read_only(self):
        client, host = self.managed('auth')
        handle = self.value(client, 'session.open')['session_handle']
        args = {'session_handle': handle}
        status = self.wait_for(client, 'session.status', args, lambda value: value['completed'])
        self.assertEqual(status['state'], 'failed')
        self.assertTrue(status['cleanup_confirmed'])
        self.assertEqual(status['error'], {
            'code': 'native_error',
            'native_code': -32000,
            'message': 'Authentication required',
        })
        effects = list(host.effects)
        self.assertEqual(Client.value(self.call(client, 'session.status', args)), status)
        self.assertEqual(host.effects, effects)
        self.assertIn((host.handles[handle], 'retire', None), effects)

    def test_native_stop_settles_permission_reuses_session_and_distinguishes_retirement(self):
        client, host = self.managed()
        first, sibling = self.open(client), self.open(client)
        self.assertNotEqual(host.handles[first], host.handles[sibling])
        turn = self.start(client, first, 'permission-cancel')
        args = {'session_handle': first}
        pending = self.wait_for(client, 'permissions.list', args, lambda value: value['requests'])
        request = pending['requests'][0]
        self.assertEqual([option['kind'] for option in request['options']], ['allow_once', 'reject_once'])
        self.assertFalse(any('outcome' in str(message) for message in host.trace(first)))
        host.refuse_answer = True
        refused = self.call(client, 'permissions.respond',
                            {**args, 'permission_id': request['permission_id'], 'option_id': 'once'})
        self.assertEqual(Client.value(refused)['error']['code'], 'response_refused')
        self.value(client, 'turn.cancel', {'turn_id': turn})
        self.assertEqual(self.result(client, turn)['native'], {'stopReason': 'cancelled'})
        self.assertEqual(self.value(client, 'permissions.list', args)['requests'], [])
        self.assertEqual(self.result(client, self.start(client, first, 'hello'))['native'],
                         {'stopReason': 'end_turn'})
        trace = host.trace(first)
        self.assertEqual([message.get('method') for message in trace],
                         ['initialize', 'session/new', 'session/prompt', None, 'session/cancel', 'session/prompt'])
        self.assertEqual(trace[3]['result'], {'outcome': {'outcome': 'cancelled'}})
        self.assertNotIn((host.handles[first], 'retire', None), host.effects)
        closed = self.value(client, 'session.close', args)
        self.assertTrue(closed['cleanup_confirmed'])
        self.assertEqual(host.trace(first)[-1]['method'], 'session/close')
        self.assertEqual(host.effects.count((host.handles[first], 'retire', None)), 1)
        self.assertLess(host.effects.index((host.handles[first], 'write', 'close')),
                        host.effects.index((host.handles[first], 'retire', None)))
        large_prompt = chr(92) * 131072
        self.assertEqual(self.result(client, self.start(client, sibling, large_prompt))['native'],
                         {'stopReason': 'end_turn'})
        self.assertEqual(host.trace(sibling)[-1]['params']['prompt'][0]['text'], large_prompt)
        self.assertTrue(self.value(client, 'session.close', {'session_handle': sibling})['cleanup_confirmed'])

    def test_correlated_stop_results_and_forced_retirement_keep_sibling_usable(self):
        client, host = self.managed()
        first, sibling = self.open(client), self.open(client)
        for index, outcome in enumerate(('complete-on-cancel', 'error-on-cancel', 'ignore-cancel'), 1):
            turn = self.start(client, first, outcome)
            deadline = time.monotonic() + 5
            while sum(row.get('method') == 'session/prompt' for row in host.trace(first)) < index:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.02)
            self.value(client, 'turn.cancel', {'turn_id': turn})
            result = self.result(client, turn)
            if outcome == 'complete-on-cancel':
                self.assertEqual(result['native'], {'stopReason': 'end_turn'})
            elif outcome == 'error-on-cancel':
                self.assertEqual(result['error']['native_code'], -32001)
            else:
                self.assertEqual(result['error']['code'], 'cancellation_unsettled')

        failed = self.wait_for(client, 'session.status', {'session_handle': first},
                               lambda value: value['completed'])
        self.assertTrue(failed['cleanup_confirmed'])
        self.assertEqual(host.effects.count((host.handles[first], 'retire', None)), 1)
        self.assertNotIn((host.handles[sibling], 'retire', None), host.effects)
        self.assertEqual(self.result(client, self.start(client, sibling, 'hello'))['native'],
                         {'stopReason': 'end_turn'})
        self.assertTrue(self.value(client, 'session.close', {'session_handle': sibling})['cleanup_confirmed'])

    def test_host_pre_dispatch_cancellation_keeps_session_and_sibling_usable(self):
        client, host = self.managed()
        first, sibling = self.open(client), self.open(client)
        host.defer_prompt = True
        turn = self.start(client, first, 'cancel while queued at Host')
        self.assertTrue(host.prompt_queued.wait(5))
        self.call(client, 'turn.cancel', {'turn_id': turn})
        cancelled = self.result(client, turn)
        self.assertEqual(cancelled['state'], 'cancelled')
        self.assertEqual(cancelled['error']['code'], 'cancelled')
        self.assertIsNone(cancelled['native'])
        self.assertEqual([row.get('method') for row in host.trace(first)],
                         ['initialize', 'session/new'])
        for handle in (first, sibling):
            self.assertEqual(self.result(client, self.start(client, handle, 'hello'))['native'],
                             {'stopReason': 'end_turn'})
            self.assertTrue(self.value(client, 'session.close', {
                'session_handle': handle,
            })['cleanup_confirmed'])

    def test_unconfirmed_host_retirement_retains_work_and_occupies_capacity(self):
        client, host = self.managed()
        host.withhold_retirement = True
        work_ids = set()
        for _ in range(4):
            handle = self.open(client)
            turn = self.start(client, handle, 'hello')
            self.assertEqual(self.result(client, turn)['native'], {'stopReason': 'end_turn'})
            args = {'session_handle': handle}
            status = Client.value(self.call(client, 'session.close', args))
            self.assertFalse(status['cleanup_confirmed'])
            self.assertEqual(status['cleanup_error']['code'], 'cleanup_unconfirmed')
            for tool, target, code in (
                ('session.release', args, 'session_active'),
                ('turn.release', {'turn_id': turn}, 'cleanup_unconfirmed'),
            ):
                refused = self.call(client, tool, target)
                self.assertTrue(refused['result']['isError'])
                self.assertEqual(Client.value(refused)['error']['code'], code)
            work_ids.update((handle, turn))
        capacity = Client.value(self.call(client, 'session.open'))
        self.assertEqual(capacity['error']['code'], 'capacity')
        reply = client.request('resources/read', {'uri': 'computer-mcp://runtime/work/v1'})
        resources = json.loads(reply['result']['contents'][0]['text'])['resources']
        self.assertEqual({row['id'] for row in resources}, work_ids)
        self.assertEqual({row['state'] for row in resources}, {'uncertain'})

        host.withhold_retirement = False
        self.assertTrue(self.value(client, 'session.close', args)['cleanup_confirmed'])
        self.assertTrue(self.value(client, 'session.release', args)['released'])
        self.assertNotIn(self.open(client), work_ids)

    def test_open_returns_a_bound_handle_that_can_be_closed_immediately(self):
        client, host = self.managed()
        sibling = self.open(client)
        host.bind_entered.clear()
        host.allow_bind.clear()
        opening = client.begin('trae.session.open', {}, str(uuid.uuid4()))
        try:
            self.assertTrue(host.bind_entered.wait(5))
            with self.assertRaisesRegex(AssertionError, 'response deadline exceeded'):
                client.wait(opening, timeout=.5)
        finally:
            host.allow_bind.set()
        opened = client.wait(opening, timeout=5)
        self.assertFalse(opened['result']['isError'], opened)
        handle = Client.value(opened)['session_handle']
        self.assertIn(handle, host.handles)
        args = {'session_handle': handle}
        closed = self.value(client, 'session.close', args)
        self.assertTrue(closed['cleanup_confirmed'])
        self.assertTrue(self.value(client, 'session.release', args)['released'])
        self.assertEqual(host.effects.count((host.handles[handle], 'retire', None)), 1)
        self.assertNotIn((host.handles[sibling], 'retire', None), host.effects)
        self.assertEqual(self.result(client, self.start(client, sibling, 'hello'))['native'],
                         {'stopReason': 'end_turn'})
        self.assertTrue(self.value(client, 'session.close', {'session_handle': sibling})['cleanup_confirmed'])

    def test_packaged_managed_discovery_requires_a_host_channel(self):
        missing = subprocess.run(
            [sys.executable, '-B', str(self.adapter), '--host-vendor-execution', '--executable', str(PEER)],
            env={'HOME': str(self.directory)}, capture_output=True, timeout=5)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn(b'Managed TRAE requires the Host vendor channel', missing.stderr)
        self.assertFalse((self.directory / 'native-process.json').exists())
        client, host = self.managed()
        self.assertEqual(client.initialized['capabilities']['experimental'], {CAPABILITY: True})
        fixture = json.loads((ROOT / 'tests/Fixtures/host-smoke.json').read_text())
        call = fixture['call']
        self.assertEqual(call['component'], self.manifest['mcp'][0]['id'])
        response = client.call(call['tool'], call['arguments'])['result']
        expected = fixture['expected']['structuredContent']['result']
        self.assertEqual(response['isError'], expected['isError'])
        self.assertEqual(response['structuredContent'], expected['structuredContent'])
        self.assertEqual(host.effects, [])
        self.assertFalse((self.directory / 'native-process.json').exists())
