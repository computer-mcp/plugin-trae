"""Bounded client for the supported TRAE ACP stdio interface."""

from collections import OrderedDict
import threading
import time
import uuid

from plugin_runtime import Failure, Job, Process, decoded, encoded, verify_version
from trae_vendor_execution import HostVendorRefusal

NATIVE_VERSION = 'traecli 0.207.1 (public edition)\n'
ACP_AGENT = {'name': 'traecli-acp', 'version': '0.207.1-tob'}
STOP_REASONS = {'end_turn', 'max_tokens', 'max_turn_requests', 'refusal', 'cancelled'}


def identifier(value):
    return (isinstance(value, str) and 0 < len(value.encode('utf-8')) <= 1024
            and not any(ord(c) < 32 or 127 <= ord(c) < 160 for c in value))


def rpc_id(value):
    if type(value) is int and -(2**63) <= value < 2**63:
        return ('integer', value)
    if identifier(value):
        return ('string', value)
    raise Failure('invalid_vendor_response', 'ACP request ID is invalid')


class NativeError(Failure):
    def __init__(self, code, message):
        self.native_code = code
        super().__init__('native_error', message)


class ACPPeer:
    """One transaction owner; permission decisions never read or write the pipe."""

    def __init__(self, executable, cwd, sandbox='read-only', retain_process=None, managed=None):
        if sandbox not in ('read-only', 'workspace-write'):
            raise Failure('invalid_arguments', 'Unsupported native sandbox')
        self.cwd = cwd
        self.process = None
        self.cleanup_confirmed = False
        self.lock = threading.RLock()
        self.transaction = threading.Lock()
        self.serial = 0
        self.pending = OrderedDict()
        self.capabilities = None
        self.agent_info = None
        self.session_id = None
        self.observed_sessions = set()
        self.closed = False
        self.cancel_sent = False
        self.poisoned = False
        self.retain_process = retain_process
        self.managed = managed
        if managed is not None:
            self.process = managed
            return
        verify_version(executable, NATIVE_VERSION, Job(), cwd, retain_process)
        self.process = Process([
            executable, '--sandbox', sandbox, '--ask-for-approval', 'on-request',
            '-c', 'analytics.enabled=false', 'acp', 'serve',
        ], cwd)
        if retain_process:
            retain_process(self.process)

    def initialize(self, client_version, events, cancelled=None, job=None):
        value = self.request('initialize', {
            'protocolVersion': 1,
            'clientCapabilities': {},
            'clientInfo': {'name': 'computer-mcp-plugin-trae', 'version': client_version},
        }, events, timeout=15, cancelled=cancelled, job=job)
        info, capabilities = value.get('agentInfo'), value.get('agentCapabilities')
        if (len(encoded(value)) > 8192
                or type(value.get('protocolVersion')) is not int or value['protocolVersion'] != 1
                or not isinstance(info, dict) or any(info.get(k) != v for k, v in ACP_AGENT.items())
                or not isinstance(capabilities, dict)):
            self.poisoned = True
            raise Failure('incompatible_vendor', 'TRAE ACP identity or protocol differs from the supported baseline')
        self.agent_info, self.capabilities = info, capabilities
        return {'agent': info, 'capabilities': capabilities}

    def supports(self, operation):
        if self.capabilities is None:
            return False
        if operation == 'new':
            return True
        if operation == 'load':
            return self.capabilities.get('loadSession') is True
        sessions = self.capabilities.get('sessionCapabilities', {})
        return isinstance(sessions, dict) and isinstance(sessions.get(operation), dict)

    def open_session(self, operation, native_id, events, cancelled=None, job=None):
        if operation not in ('new', 'load', 'resume', 'fork'):
            raise Failure('invalid_arguments', 'Unknown session operation')
        if not self.supports(operation):
            raise Failure('unsupported_capability', f'TRAE does not advertise session {operation}')
        if (operation == 'new' and native_id is not None
                or operation != 'new' and not identifier(native_id)):
            raise Failure('invalid_arguments', 'An existing native ID is required only for load, resume or fork')
        params = {'cwd': self.cwd, 'mcpServers': []}
        if native_id is not None:
            params['sessionId'] = native_id
        if operation in ('load', 'resume'):
            self.session_id = native_id
        value = self.request('session/' + operation, params, events, timeout=30, cancelled=cancelled, job=job)
        result_id = value.get('sessionId', native_id if operation in ('load', 'resume') else None)
        if (not identifier(result_id) or operation in ('load', 'resume') and result_id != native_id
                or any(item != result_id for item in self.observed_sessions)):
            self.poisoned = True
            raise Failure('invalid_vendor_response', 'ACP session identity is missing or inconsistent')
        self.session_id = result_id
        return {'session_id': result_id, 'native': value}

    def prompt(self, text, events, cancelled, timeout=600, job=None):
        if not identifier(self.session_id):
            raise Failure('session_unavailable', 'A native session has not been established')
        value = self.request('session/prompt', {
            'sessionId': self.session_id, 'prompt': [{'type': 'text', 'text': text}],
        }, events, timeout=timeout, cancelled=cancelled, allow_permissions=True, job=job)
        if len(encoded(value)) > 65536 or value.get('stopReason') not in STOP_REASONS:
            self.poisoned = True
            raise Failure('invalid_vendor_response', 'ACP prompt has no recognized stop reason')
        return value

    def permissions(self):
        with self.lock:
            return [{k: v for k, v in item.items() if k not in ('rpc_id', 'rpc_key', 'decision', 'deadline')}
                    for item in self.pending.values()]

    def decide(self, permission_id, option_id=None, *, job=None, events=None):
        with self.lock:
            item = self.pending.get(permission_id)
            if item is None or item['decision'] is not None or time.monotonic() >= item['deadline']:
                raise Failure('permission_unavailable', 'Permission request expired or was already consumed')
            if option_id is not None and not any(option['optionId'] == option_id for option in item['options']):
                raise Failure('invalid_permission', 'Select an offered transient option or cancel')
            item['decision'] = ({'outcome': 'selected', 'optionId': option_id}
                                if option_id is not None else {'outcome': 'cancelled'})
            if self.managed:
                del self.pending[permission_id]
                try:
                    self._write_permission(item, events, job, 'answer')
                except HostVendorRefusal as error:
                    item['decision'] = None
                    self.pending[permission_id] = item
                    raise Failure('response_refused', 'Host refused the permission response before delivery') from error
                except BaseException:
                    self.poisoned = True
                    raise
                return {'permission_id': permission_id, 'state': 'delivered'}
        return {'permission_id': permission_id, 'state': 'queued'}

    def _send(self, message, deadline, job, kind, token=None):
        if self.managed:
            self.process.send(message, deadline, job, kind, token)
        else:
            self.process.send(message, deadline)

    def _write_permission(self, item, events, job, kind):
        receipt = {'kind': 'permission_response', 'permission_id': item['permission_id'],
                   'outcome': item['decision'], 'response_written': False}
        try:
            self._send({'jsonrpc': '2.0', 'id': item['rpc_id'],
                        'result': {'outcome': item['decision']}}, time.monotonic() + 2,
                       job, kind, item['permission_id'])
            receipt['response_written'] = True
        finally:
            events.append(receipt)

    def _flush_permissions(self, events, cancel=False, job=None):
        with self.lock:
            for key, item in list(self.pending.items()):
                if cancel or time.monotonic() >= item['deadline']:
                    item['decision'] = {'outcome': 'cancelled'}
                if item['decision'] is not None:
                    del self.pending[key]
                    self._write_permission(item, events, job, 'housekeeping')

    def _permission(self, message, events, allow, job=None):
        key = rpc_id(message['id'])
        params = message.get('params')
        if (not isinstance(params, dict) or params.get('sessionId') != self.session_id
                or not isinstance(params.get('toolCall'), dict)
                or not isinstance(params.get('options'), list)
                or not 1 <= len(params['options']) <= 32 or len(encoded(params)) > 65536):
            raise Failure('invalid_vendor_response', 'Malformed or unbound ACP permission request')
        options, option_ids = [], set()
        for option in params['options']:
            if (not isinstance(option, dict) or not identifier(option.get('optionId'))
                    or not isinstance(option.get('name'), str) or len(option['name']) > 1024
                    or option.get('kind') not in ('allow_once', 'allow_always', 'reject_once', 'reject_always')
                    or option['optionId'] in option_ids):
                raise Failure('invalid_vendor_response', 'Malformed ACP permission options')
            option_ids.add(option['optionId'])
            if option['kind'] in ('allow_once', 'reject_once'):
                options.append({k: option[k] for k in ('optionId', 'name', 'kind')})
        with self.lock:
            if (len(self.pending) >= 16 or any(p['rpc_key'] == key for p in self.pending.values())
                    or sum(len(encoded(p)) for p in self.pending.values()) + len(encoded(params)) > 131072):
                raise Failure('invalid_vendor_response', 'ACP permission capacity or correlation conflict')
            permission_id = uuid.uuid4().hex if self.managed else str(uuid.uuid4())
            if self.managed:
                self.managed.pending(job, permission_id)
            self.pending[permission_id] = {
                'permission_id': permission_id, 'session_id': self.session_id,
                'tool_call': params['toolCall'], 'options': options,
                'rpc_id': message['id'], 'rpc_key': key, 'deadline': time.monotonic() + 120,
                'decision': None if allow and options else {'outcome': 'cancelled'},
            }
        events.append({'kind': 'permission', 'permission_id': permission_id,
                       'session_id': self.session_id, 'tool_call': params['toolCall'], 'options': options})

    def _notification(self, message, events):
        if message['method'] != 'session/update':
            return
        params = message.get('params')
        if (not isinstance(params, dict) or not identifier(params.get('sessionId'))
                or not isinstance(params.get('update'), dict)
                or not identifier(params['update'].get('sessionUpdate'))):
            raise Failure('invalid_vendor_response', 'Malformed ACP session update')
        native_id = params['sessionId']
        if self.session_id is not None and native_id != self.session_id:
            raise Failure('invalid_vendor_response', 'ACP update belongs to another session')
        self.observed_sessions.add(native_id)
        if len(self.observed_sessions) > 1:
            raise Failure('invalid_vendor_response', 'ACP process emitted multiple session identities')
        events.append({'kind': 'update', **params})

    def request(self, method, params, events, timeout, cancelled=None, allow_permissions=False, job=None):
        if not self.transaction.acquire(blocking=False):
            raise Failure('session_busy', 'ACP session already has an active transaction')
        cancelled_before_prompt_dispatch = False
        try:
            if self.closed or self.poisoned:
                raise Failure('connection_closed', 'ACP session is unavailable; inspect its owned result')
            if cancelled is not None and cancelled.is_set():
                cancelled_before_prompt_dispatch = method == 'session/prompt'
                raise Failure('cancelled', 'Operation cancelled before native dispatch')
            self.serial += 1
            serial = self.serial
            deadline, cancel_deadline = time.monotonic() + timeout, None
            self.cancel_sent = False
            kind = {'session/prompt': 'prompt', 'session/close': 'close'}.get(method, 'setup')
            try:
                self._send({'jsonrpc': '2.0', 'id': serial, 'method': method, 'params': params},
                           min(deadline, time.monotonic() + 5), job, kind)
            except Failure as error:
                if self.managed and kind == 'prompt' and error.code == 'vendor_queued_cancelled':
                    cancelled_before_prompt_dispatch = True
                    raise Failure('cancelled', 'Host stopped the prompt before native dispatch') from error
                raise
            while True:
                if self.poisoned:
                    raise Failure('connection_closed', 'ACP stream delivery could not be confirmed')
                stopping = (cancelled is not None and cancelled.is_set()
                            or self.managed and job is not None and job.cancelled.is_set())
                if stopping and not self.cancel_sent:
                    if method != 'session/prompt':
                        raise Failure('cancelled', 'Native setup cancelled; session must be retired')
                    self.cancel_sent = True
                    cancel_deadline = time.monotonic() + 5
                    self._flush_permissions(events, cancel=True, job=job)
                    self._send({'jsonrpc': '2.0', 'method': 'session/cancel',
                                       'params': {'sessionId': self.session_id}}, time.monotonic() + 2, job, 'cancel')
                self._flush_permissions(events, cancel=self.cancel_sent, job=job)
                limit = min(deadline, cancel_deadline) if cancel_deadline else deadline
                if time.monotonic() >= limit:
                    code = 'cancellation_unsettled' if self.managed and self.cancel_sent else 'timeout'
                    raise Failure(code, 'Native ACP operation did not settle before its deadline')
                try:
                    until = min(limit, time.monotonic() + .1)
                    raw = self.process.read(until, job) if self.managed else self.process.read(until)
                except Failure as error:
                    if error.code == 'timeout':
                        continue
                    raise
                if raw is None:
                    raise Failure('connection_closed', 'TRAE ACP closed before its response')
                try:
                    message = decoded(raw)
                except (ValueError, UnicodeError, RecursionError) as error:
                    raise Failure('invalid_vendor_response', 'TRAE emitted invalid ACP JSON') from error
                if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
                    raise Failure('invalid_vendor_response', 'TRAE emitted an invalid ACP envelope')
                if 'method' in message:
                    if not isinstance(message['method'], str) or 'result' in message or 'error' in message:
                        raise Failure('invalid_vendor_response', 'ACP request envelope is inconsistent')
                    if 'id' not in message:
                        self._notification(message, events)
                    elif message['method'] == 'session/request_permission':
                        self._permission(message, events, allow_permissions and not self.cancel_sent, job)
                    else:
                        rpc_id(message['id'])
                        self._send({'jsonrpc': '2.0', 'id': message['id'],
                                    'error': {'code': -32601, 'message': 'Client method not supported'}},
                                   time.monotonic() + 2, job, 'housekeeping')
                    continue
                if rpc_id(message.get('id')) != ('integer', serial):
                    raise Failure('invalid_vendor_response', 'ACP response correlation is unknown')
                if ('result' in message) == ('error' in message):
                    raise Failure('invalid_vendor_response', 'ACP response must contain exactly one outcome')
                with self.lock:
                    outstanding = bool(self.pending)
                if outstanding:
                    self._flush_permissions(events, cancel=True, job=job)
                    raise Failure('invalid_vendor_response', 'ACP completed before its permission requests settled')
                if 'error' in message:
                    error = message['error']
                    if (not isinstance(error, dict) or type(error.get('code')) is not int
                            or not isinstance(error.get('message'), str)):
                        raise Failure('invalid_vendor_response', 'ACP error has an invalid shape')
                    raise NativeError(error['code'], error['message'][:1024])
                if not isinstance(message['result'], dict):
                    raise Failure('invalid_vendor_response', 'ACP result must be an object')
                return message['result']
        except NativeError:
            raise
        except BaseException:
            if not cancelled_before_prompt_dispatch:
                self.poisoned = True
            raise
        finally:
            self.transaction.release()

    def close(self, job=None):
        with self.lock:
            self.closed = True
        if self.process is None:
            return
        if self.managed:
            self.managed.close(job)
            self.cleanup_confirmed = True
            return
        try:
            if not self.poisoned:
                self.process.end_input()
                try:
                    self.process.finish(time.monotonic() + 2)
                except Failure:
                    pass
        finally:
            self.process.close()
            self.cleanup_confirmed = True

    def poll_idle(self, events):
        """Drain unsolicited updates between turns without creating new work."""
        if not self.transaction.acquire(blocking=False):
            raise Failure('session_busy', 'ACP transaction is already active')
        try:
            try:
                raw = self.process.read(time.monotonic() + .02)
            except Failure as error:
                if error.code == 'timeout':
                    return
                raise
            if raw is None:
                raise Failure('connection_closed', 'TRAE ACP closed its idle session')
            try:
                message = decoded(raw)
            except (ValueError, UnicodeError, RecursionError) as error:
                raise Failure('invalid_vendor_response', 'TRAE emitted invalid ACP JSON') from error
            if (not isinstance(message, dict) or message.get('jsonrpc') != '2.0'
                    or not isinstance(message.get('method'), str) or 'result' in message or 'error' in message):
                raise Failure('invalid_vendor_response', 'Unexpected ACP message without an active transaction')
            if 'id' not in message:
                self._notification(message, events)
            elif message['method'] == 'session/request_permission':
                self._permission(message, events, False)
                self._flush_permissions(events, cancel=True)
            else:
                rpc_id(message['id'])
                self.process.send({'jsonrpc': '2.0', 'id': message['id'],
                                   'error': {'code': -32601, 'message': 'Client method not supported'}},
                                  time.monotonic() + 2)
        except BaseException:
            self.poisoned = True
            raise
        finally:
            self.transaction.release()
