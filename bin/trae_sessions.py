"""Adapter-owned session and turn lifetimes; native persistence stays with TRAE."""

from collections import OrderedDict
import os
import queue
import threading
import time
import uuid

from plugin_runtime import EventBuffer, Failure, Tool, integer_schema, schema, text_schema
from trae_acp import ACPPeer, NativeError
from trae_vendor_execution import ManagedTraeProcess


def failure_record(error):
    value = {'code': error.code, 'message': str(error)[:1024]}
    if isinstance(error, NativeError):
        value['native_code'] = error.native_code
    return value


class Turn:
    def __init__(self, session, arguments, job):
        self.id = job.work_invocation.lower() if session.managed else str(uuid.uuid4())
        self.session = session
        self.job = job
        self.origin = job.work_invocation
        self.prompt = arguments['prompt']
        self.timeout = arguments.get('timeout_seconds', 600)
        self.events = EventBuffer()
        self.cancelled = threading.Event()
        self.done = False
        self.state = 'queued'
        self.value = None
        self.error = None

    def info(self):
        return {'turn_id': self.id, 'session_handle': self.session.id, 'state': self.state,
                'completed': self.done, 'native': self.value, 'error': self.error,
                'is_error': self.error is not None or self.state == 'cancelled'
                    or self.value is not None and self.value.get('stopReason') == 'refusal'}


class Session:
    def __init__(self, executable, version, arguments, job, channel=None):
        self.id = uuid.uuid4().hex if channel else str(uuid.uuid4())
        self.executable, self.version, self.arguments = executable, version, arguments
        self.origin = job.work_invocation
        self.start_job = job
        self.close_job = None
        self.managed = ManagedTraeProcess(channel, self.id, job) if channel else None
        self.cwd = os.getcwd()
        self.lock = threading.RLock()
        self.close_requested = threading.Event()
        self.done = threading.Event()
        self.events = EventBuffer()
        self.queue = queue.Queue(maxsize=1)
        self.turns = OrderedDict()
        self.active = None
        self.peer = None
        self.processes = []
        self.state = 'starting'
        self.native_id = None
        self.negotiation = None
        self.error = None
        self.cleanup_error = None
        self.cleanup_confirmed = False
        self.worker = threading.Thread(target=self.work)

    def retain_process(self, process):
        with self.lock:
            self.processes.append(process)

    def work(self):
        retirement_job = self.start_job
        try:
            if self.managed:
                self.managed.launch(self.start_job, self.close_requested)
            self.peer = ACPPeer(self.executable, self.cwd, self.arguments.get('sandbox', 'read-only'),
                                retain_process=self.retain_process, managed=self.managed)
            negotiation = self.peer.initialize(
                self.version, self.events, self.close_requested, job=self.start_job)
            with self.lock:
                self.negotiation = negotiation
            result = self.peer.open_session(self.arguments.get('operation', 'new'),
                                           self.arguments.get('native_session_id'), self.events,
                                           self.close_requested, job=self.start_job)
            if self.managed:
                self.managed.ready(self.start_job)
                self.managed.finish(self.start_job)
            with self.lock:
                self.native_id = result['session_id']
                self.state = 'ready'
            while not self.close_requested.is_set():
                try:
                    turn = self.queue.get(timeout=.05)
                except queue.Empty:
                    if not self.managed:
                        self.peer.poll_idle(self.events)
                    elif self.managed.channel.closed.is_set():
                        raise Failure('host_execution_closed', 'Host vendor channel closed')
                    continue
                retirement_job = turn.job
                with self.lock:
                    turn.state = 'running'
                try:
                    try:
                        if self.managed:
                            value = self.peer.prompt(
                                turn.prompt, turn.events, turn.cancelled, turn.timeout, job=turn.job)
                        else:
                            value = self.peer.prompt(turn.prompt, turn.events, turn.cancelled, turn.timeout)
                    finally:
                        if self.managed and not self.peer.poisoned:
                            try:
                                self.managed.finish(turn.job)
                            except BaseException:
                                self.peer.poisoned = True
                                raise
                    with self.lock:
                        turn.value = value
                        turn.state = 'cancelled' if value['stopReason'] == 'cancelled' else 'completed'
                except Failure as error:
                    with self.lock:
                        turn.error = failure_record(error)
                        turn.state = 'cancelled' if error.code == 'cancelled' else 'failed'
                    if self.peer.poisoned:
                        raise
                finally:
                    with self.lock:
                        turn.prompt = None
                        turn.done = True
                        self.active = None
            close_job = self.close_job
            if (not self.peer.poisoned and self.peer.supports('close')
                    and (not self.managed or close_job is not None)):
                try:
                    self.peer.request('session/close', {'sessionId': self.native_id}, self.events,
                                      timeout=3, job=close_job)
                except Failure:
                    # Owned process retirement remains authoritative if native close is unavailable.
                    pass
        except Failure as error:
            with self.lock:
                if error.code != 'cancelled' or not self.close_requested.is_set():
                    self.error = failure_record(error)
        except Exception:
            with self.lock:
                self.error = {'code': 'internal_error', 'message': 'TRAE session failed; no replay was attempted'}
        finally:
            with self.lock:
                self.state = 'closing'
                if self.active is not None:
                    self.active.state = 'cancelled'
                    self.active.error = {'code': 'cancelled', 'message': 'Session closed before dispatch'}
                    self.active.prompt = None
                    self.active.done = True
                    self.active = None
            try:
                if self.managed and self.peer is None:
                    self.managed.close(self.close_job or retirement_job)
                elif self.managed:
                    self.peer.close(self.close_job or retirement_job)
                elif self.peer:
                    self.peer.close()
            except Exception as error:
                with self.lock:
                    self.cleanup_error = failure_record(error) if isinstance(error, Failure) else {
                        'code': 'cleanup_unconfirmed', 'message': 'ACP process cleanup is unconfirmed'}
            for process in self.processes:
                try:
                    process.close()
                except Exception:
                    with self.lock:
                        self.cleanup_error = {'code': 'cleanup_unconfirmed', 'message': 'Owned process cleanup is unconfirmed'}
            with self.lock:
                self.cleanup_confirmed = self.cleanup_error is None
                self.state = 'failed' if self.error or self.cleanup_error else 'closed'
            self.done.set()

    def info(self):
        with self.lock:
            return {'session_handle': self.id, 'native_session_id': self.native_id, 'state': self.state,
                    'completed': self.done.is_set(), 'negotiation': self.negotiation,
                    'active_turn': self.active.id if self.active else None,
                    'cleanup_confirmed': self.cleanup_confirmed, 'cleanup_error': self.cleanup_error,
                    'error': self.error, 'is_error': self.error is not None or self.cleanup_error is not None}

    def close(self, job=None):
        with self.lock:
            if self.close_job is None:
                self.close_job = job
            self.close_requested.set()
            if self.active:
                self.active.cancelled.set()

    def settled(self):
        return self.done.is_set() and self.cleanup_confirmed and not self.worker.is_alive()

    def work_resources(self):
        with self.lock:
            state = 'uncertain' if self.cleanup_error else 'active'
            return [{'kind': 'trae.session', 'id': self.id, 'acquired_by': self.origin, 'state': state}] + [
                {'kind': 'trae.turn', 'id': t.id, 'acquired_by': t.origin, 'state': state}
                for t in self.turns.values()]


class Trae:
    def __init__(self, executable, version, channel=None):
        self.executable, self.version = executable, version
        self.channel = channel
        self.lock = threading.RLock()
        self.sessions = OrderedDict()
        self.stopping = False

    def open(self, args, job):
        operation, native = args.get('operation', 'new'), args.get('native_session_id')
        if (operation == 'new') != (native is None):
            raise Failure('invalid_arguments', 'Existing native ID is required only for load, resume or fork')
        with self.lock:
            job.check()
            if self.stopping:
                raise Failure('connection_closed', 'Adapter is shutting down')
            if sum(not item.settled() for item in self.sessions.values()) >= 4:
                raise Failure('capacity', 'Close an active session before starting another')
            if len(self.sessions) >= 16:
                oldest = next((key for key, item in self.sessions.items() if item.settled()), None)
                if oldest is None:
                    raise Failure('capacity', 'No confirmed retired session can be evicted')
                del self.sessions[oldest]
            if self.channel and args.get('sandbox', 'read-only') != 'read-only':
                raise Failure('invalid_arguments', 'The reviewed Host launch specifies the native read-only sandbox')
            session = Session(self.executable, self.version, args, job, self.channel)
            if session.managed:
                try:
                    session.managed.detach(job)
                    # Close must be routable from the moment the handle becomes visible.
                    session.managed.bind(job)
                except BaseException:
                    session.managed.close(job)
                    raise
            self.sessions[session.id] = session
            try:
                session.worker.start()
            except BaseException:
                if session.managed:
                    try:
                        session.managed.close(job)
                    except Failure as error:
                        session.cleanup_error = failure_record(error)
                        session.state = 'failed'
                        session.done.set()
                        raise
                del self.sessions[session.id]
                raise
            return session.info()

    def session(self, handle):
        with self.lock:
            session = self.sessions.get(handle)
            if session is None:
                raise Failure('unknown_session', 'Session handle does not belong to this adapter')
            return session

    def turn(self, handle):
        with self.lock:
            for session in self.sessions.values():
                with session.lock:
                    if handle in session.turns:
                        return session.turns[handle]
        raise Failure('unknown_turn', 'Turn handle does not belong to this adapter')

    def prompt(self, args, job):
        with self.lock:
            session = self.session(args['session_handle'])
            with session.lock:
                job.check()
                if self.stopping or session.close_requested.is_set() or session.state != 'ready':
                    raise Failure('session_unavailable', 'Inspect the session before sending a prompt')
                if session.active is not None:
                    raise Failure('session_busy', 'The session already owns an active turn')
                if len(session.turns) >= 8:
                    oldest = next((key for key, item in session.turns.items() if item.done), None)
                    if oldest is None:
                        raise Failure('capacity', 'Retained turn capacity reached')
                    del session.turns[oldest]
                if session.managed:
                    session.managed.detach(job)
                turn = Turn(session, args, job)
                session.turns[turn.id] = turn
                session.active = turn
                session.queue.put_nowait(turn)
                return turn.info()

    def session_status(self, args, _job):
        return self.session(args['session_handle']).info()

    def session_list(self, _args, _job):
        with self.lock:
            return {'sessions': [session.info() for session in self.sessions.values()]}

    def session_events(self, args, _job):
        return self.session(args['session_handle']).events.page(args.get('after', 0), args.get('limit', 64))

    def turn_result(self, args, _job):
        turn = self.turn(args['turn_id'])
        with turn.session.lock:
            return turn.info()

    def turn_events(self, args, _job):
        return self.turn(args['turn_id']).events.page(args.get('after', 0), args.get('limit', 64))

    def turn_cancel(self, args, job):
        turn = self.turn(args['turn_id'])
        with turn.session.lock:
            if not turn.done and turn.session.active is turn:
                if turn.session.managed:
                    stopped = turn.session.managed.stop(job)
                    if stopped.get('turn') != turn.id:
                        return turn.info()
                turn.cancelled.set()
            return turn.info()

    def turn_release(self, args, _job):
        with self.lock:
            turn = self.turn(args['turn_id'])
            with turn.session.lock:
                if not turn.done:
                    raise Failure('turn_active', 'Cancel or finish the turn before releasing its result')
                if (turn.session.cleanup_error is not None
                        or (turn.session.close_requested.is_set()
                            or turn.session.peer is not None and turn.session.peer.poisoned)
                        and not turn.session.settled()):
                    raise Failure('cleanup_unconfirmed', 'Retain the turn while session cleanup is uncertain')
                del turn.session.turns[turn.id]
                return {'turn_id': turn.id, 'released': True}

    def session_close(self, args, job):
        session = self.session(args['session_handle'])
        was_done = session.done.is_set()
        session.close(job)
        if session.worker.ident is not None:
            session.worker.join(timeout=12)
        if session.worker.is_alive():
            raise Failure('cleanup_unconfirmed', 'Session is still retiring; retain the handle and inspect status')
        if was_done and session.managed:
            with session.lock:
                if session.cleanup_error is not None:
                    session.managed.close(job)
                    session.cleanup_error = None
                    session.cleanup_confirmed = True
                    session.state = 'failed' if session.error else 'closed'
        return session.info()

    def session_release(self, args, _job):
        with self.lock:
            session = self.session(args['session_handle'])
            with session.lock:
                if not session.settled():
                    raise Failure('session_active', 'Close the session and confirm cleanup before release')
                del self.sessions[session.id]
                return {'session_handle': session.id, 'released': True}

    def permissions(self, args, _job):
        session = self.session(args['session_handle'])
        with session.lock:
            return {'session_handle': session.id, 'requests': session.peer.permissions() if session.peer else []}

    def respond(self, args, job):
        session = self.session(args['session_handle'])
        with session.lock:
            job.check()
            if session.peer is None or session.active is None or session.close_requested.is_set():
                raise Failure('permission_unavailable', 'No active prompt owns this permission request')
            if session.managed:
                if session.active.cancelled.is_set():
                    raise Failure('permission_unavailable', 'The owning prompt is stopping')
                return session.peer.decide(args['permission_id'], args.get('option_id'),
                                           job=job, events=session.active.events)
            return session.peer.decide(args['permission_id'], args.get('option_id'))

    def work_resources(self):
        with self.lock:
            return [row for session in self.sessions.values() for row in session.work_resources()]

    def shutdown(self):
        with self.lock:
            self.stopping = True
            sessions = list(self.sessions.values())
            for session in sessions:
                session.close()
        deadline = time.monotonic() + 12
        for session in sessions:
            if session.worker.ident is not None:
                session.worker.join(timeout=max(0, deadline - time.monotonic()))

    def tools(self):
        session = {'session_handle': text_schema(1024)}
        turn = {'turn_id': text_schema(1024)}
        paging = {'after': integer_schema(0, 2**63-1, 0), 'limit': integer_schema(1, 128, 64)}
        def owned(name, description, fields, handler, risk, kind, key):
            return Tool(name, description, schema(fields, [key]), handler, risk, (kind, key))
        return [
            Tool('trae.session.open', 'Start an owned TRAE session in the host-selected workspace; poll status before prompting.', schema({
                'operation': {'type': 'string', 'enum': ['new', 'load', 'resume', 'fork'], 'default': 'new'},
                'native_session_id': text_schema(1024),
                'sandbox': {'type': 'string', 'enum': ['read-only', 'workspace-write'], 'default': 'read-only'},
            }), self.open, 'full-shell'),
            Tool('trae.session.list', 'List retained adapter session handles; native persistence remains vendor-owned.', schema({}), self.session_list, 'read-only'),
            owned('trae.session.status', 'Inspect native identity, initialization and cleanup outcome.', session, self.session_status, 'read-only', 'trae.session', 'session_handle'),
            owned('trae.session.events', 'Read a bounded page of session lifecycle updates.', {**session, **paging}, self.session_events, 'read-only', 'trae.session', 'session_handle'),
            Tool('trae.session.prompt', 'Start a native model turn; returns immediately with a retained turn_id.', schema({
                **session, 'prompt': text_schema(131072), 'timeout_seconds': integer_schema(1, 1800, 600),
            }, ['session_handle', 'prompt']), self.prompt, 'full-shell', ('trae.session', 'session_handle')),
            owned('trae.session.close', 'Cancel active work and join this owned native process; preserve saved native sessions.', session, self.session_close, 'destructive', 'trae.session', 'session_handle'),
            owned('trae.session.release', 'Release a retired session handle and its retained turn results after confirmed cleanup.', session, self.session_release, 'destructive', 'trae.session', 'session_handle'),
            owned('trae.turn.result', 'Read the retained native turn outcome; completed does not imply success.', turn, self.turn_result, 'read-only', 'trae.turn', 'turn_id'),
            owned('trae.turn.events', 'Read native streaming updates with bounded cursor pagination.', {**turn, **paging}, self.turn_events, 'read-only', 'trae.turn', 'turn_id'),
            owned('trae.turn.cancel', 'Request native cancellation; poll result to confirm the turn settled.', turn, self.turn_cancel, 'destructive', 'trae.turn', 'turn_id'),
            owned('trae.turn.release', 'Discard a completed turn result; never deletes a native conversation.', turn, self.turn_release, 'destructive', 'trae.turn', 'turn_id'),
            owned('trae.permissions.list', 'Inspect pending native permission requests and transient options.', session, self.permissions, 'read-only', 'trae.session', 'session_handle'),
            Tool('trae.permissions.respond', 'Explicitly select an offered one-time permission option; omit option_id to cancel. Host approval remains required.', schema({
                **session, 'permission_id': text_schema(1024), 'option_id': text_schema(1024),
            }, ['session_handle', 'permission_id']), self.respond, 'full-shell', ('trae.session', 'session_handle')),
        ]
