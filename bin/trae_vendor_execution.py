"""TRAE's private channel to the Host-owned version and ACP children."""

import base64
import os
import queue
import socket
import threading
import time
import uuid

from plugin_runtime import Failure, LineReader, MAX_FRAME, decoded, encoded, write_bytes


CAPABILITY = 'io.github.computer-mcp/vendor-execution-v1'


class HostVendorRefusal(Failure):
    """A definitive Host reply that the operation failed before delivery."""


class VendorChannel:
    def __init__(self):
        if (os.environ.get('COMPUTER_MCP_HOST_CONTEXT') != CAPABILITY
                or os.environ.get('COMPUTER_MCP_HOST_FD') != '3'):
            raise Failure('host_execution_required', 'Managed TRAE requires the Host vendor channel')
        try:
            self.socket = socket.socket(fileno=3)
        except OSError as error:
            raise Failure('host_execution_required', 'Managed TRAE requires the Host vendor channel') from error
        os.set_inheritable(3, False)
        self.socket.setblocking(False)
        self.reader = LineReader(self.socket)
        self.lock, self.writer = threading.Lock(), threading.Lock()
        self.pending = {}
        self.sequence = 0
        self.closed = threading.Event()
        threading.Thread(target=self._receive, daemon=True).start()
        try:
            if self.call('initialize', capability=CAPABILITY).get('capability') != CAPABILITY:
                raise Failure('host_execution_required', 'Host did not negotiate TRAE vendor execution')
        except BaseException:
            self.close()
            raise

    def _receive(self):
        try:
            while not self.closed.is_set():
                try:
                    raw = self.reader.next(time.monotonic() + .1)
                except Failure as error:
                    if error.code == 'timeout':
                        continue
                    raise
                if raw is None:
                    break
                result = decoded(raw)
                with self.lock:
                    pending = self.pending.get(result['id'])
                    if pending is not None:
                        pending.put_nowait(result)
        except (Failure, ValueError, KeyError, TypeError, queue.Full):
            pass
        finally:
            self.closed.set()

    def begin(self, op, deadline, **fields):
        pending = queue.Queue(maxsize=1)
        with self.lock:
            if self.closed.is_set() or len(self.pending) >= 16:
                raise Failure('host_execution_closed', 'TRAE vendor channel is unavailable')
            self.sequence += 1
            request = self.sequence
            self.pending[request] = pending
        try:
            data = encoded({'id': request, 'op': op, **fields}) + b'\n'
            if len(data) > MAX_FRAME:
                raise Failure('frame_too_large', 'TRAE vendor channel frame exceeds its bound')
            with self.writer:
                try:
                    write_bytes(self.socket.fileno(), data, deadline, self.closed)
                except Failure:
                    self.close()
                    raise
            return request, pending
        except BaseException:
            self.discard(request)
            raise

    def discard(self, request):
        with self.lock:
            self.pending.pop(request, None)

    def wait(self, handle, deadline, *, keep_pending=False):
        request, pending = handle
        while not self.closed.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if not keep_pending:
                    self.discard(request)
                raise Failure('timeout', 'Host vendor operation did not confirm its result')
            try:
                reply = pending.get(timeout=min(.05, remaining))
            except queue.Empty:
                continue
            self.discard(request)
            if 'error' in reply:
                code = reply['error']
                if 'result' not in reply and code in ('vendor_effect_denied', 'vendor_effect_stale'):
                    raise HostVendorRefusal(code, 'Host did not dispatch the TRAE vendor effect')
                if 'result' not in reply and isinstance(code, str):
                    raise Failure(code, 'Host could not settle the TRAE vendor effect')
                raise Failure('invalid_host_reply', 'Host returned an invalid TRAE vendor reply')
            if not isinstance(reply.get('result'), dict):
                raise Failure('invalid_host_reply', 'Host returned an invalid TRAE vendor result')
            return reply['result']
        self.discard(request)
        raise Failure('host_execution_closed', 'TRAE vendor channel closed')

    def call(self, op, *, timeout=10, **fields):
        deadline = time.monotonic() + timeout
        return self.wait(self.begin(op, deadline, **fields), deadline)

    def close(self):
        self.closed.set()
        self.reader.close()
        self.socket.close()


class ManagedTraeProcess:
    """Owns adapter-side correlation only. The Host owns both child generations."""

    def __init__(self, channel, session, job):
        if job.work_invocation is None:
            raise Failure('host_execution_required', 'Host did not correlate the TRAE acquisition')
        self.channel = channel
        self.session = session
        self.acquisition = job.work_invocation
        self.probe = None
        self.workload = None
        self.output = bytearray()
        self.output_cursor = 0
        self.read_handle = None

    def _call(self, op, job, *, child=None, **fields):
        if job is None or job.work_invocation is None:
            raise Failure('host_execution_required', 'Host did not correlate the TRAE effect')
        return self.channel.call(op, call=job.work_invocation, acquisition=self.acquisition,
                                 child=child or self.workload, **fields)

    def bind(self, job):
        job.check()
        bound = self._call('bind', job, session=self.session)
        probe, workload = bound.get('probe'), bound.get('workload')
        if not all(isinstance(child, str) and child for child in (probe, workload)) or probe == workload:
            raise Failure('invalid_host_reply', 'Host did not identify distinct TRAE child reservations')
        self.probe, self.workload = probe, workload

    def launch(self, job, cancelled):
        def check():
            job.check()
            if cancelled.is_set():
                raise Failure('cancelled', 'TRAE startup stopped before workload dispatch')

        check()
        self._call('probe', job, child=self.probe)
        check()
        try:
            self._call('launch', job)
        except Failure as error:
            if error.code == 'timeout':
                # A lost reply can establish ownership through the receipt, never by replay.
                self._call('receipt', job)
            raise

    def ready(self, job):
        self._call('ready', job)

    def send(self, value, deadline, job, kind, token=None):
        data = encoded(value)
        if len(data) >= MAX_FRAME:
            raise Failure('frame_too_large', 'TRAE vendor frame exceeds its bound')

        def write(**fields):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Failure('timeout', 'TRAE operation exceeded its deadline')
            self._call('write', job, kind=kind, token=token, timeout=min(10, remaining), **fields)

        chunk_size = 196608
        if len(data) <= chunk_size:
            write(data=data.decode('utf-8'))
            return
        frame = str(uuid.uuid4())
        for offset in range(0, len(data), chunk_size):
            chunk = data[offset:offset + chunk_size]
            write(frame=frame, offset=offset, final=offset + len(chunk) == len(data),
                  data=base64.b64encode(chunk).decode('ascii'))

    def read(self, deadline, job):
        while time.monotonic() < deadline:
            newline = self.output.find(b'\n')
            if newline >= 0:
                line = bytes(self.output[:newline+1])
                del self.output[:newline+1]
                return line
            # A short local wait leaves at most one Host read in flight for this child.
            handle = self.read_handle
            if handle is None:
                handle = self.channel.begin(
                    'read', time.monotonic() + 1, call=job.work_invocation,
                    acquisition=self.acquisition, child=self.workload, after=self.output_cursor)
                self.read_handle = handle
            try:
                reply = self.channel.wait(handle, deadline, keep_pending=True)
            except Failure as error:
                if error.code != 'timeout':
                    self.read_handle = None
                raise
            self.read_handle = None
            if 'data' in reply:
                cursor = reply.get('cursor')
                if type(cursor) is not int or cursor != self.output_cursor + 1:
                    raise Failure('invalid_vendor_response', 'Host returned an unexpected TRAE output cursor')
                try:
                    self.output.extend(base64.b64decode(reply['data'], validate=True))
                except (TypeError, ValueError) as error:
                    raise Failure('invalid_host_reply', 'Host returned invalid TRAE output bytes') from error
                if len(self.output) > MAX_FRAME:
                    raise Failure('frame_too_large', 'TRAE emitted an oversized frame')
                self.output_cursor = cursor
            elif reply.get('eof'):
                return None
            else:
                time.sleep(.01)
        raise Failure('timeout', 'TRAE operation exceeded its deadline')

    def pending(self, job, token):
        self._call('pending', job, token=token)

    def stop(self, job):
        return self._call('stop', job)

    def detach(self, job):
        self._call('detach', job)

    def finish(self, job):
        self._call('finish', job)

    def close(self, job):
        if self.read_handle is not None:
            self.channel.discard(self.read_handle[0])
            self.read_handle = None
        try:
            receipt = self._call('retire', job)
        except Failure as error:
            if error.code not in ('timeout', 'vendor_effect_stale', 'vendor_effect_denied'):
                raise
            receipt = self._call('receipt', job)
        if not all(receipt.get(flag) is True for flag in ('retired', 'probe_settled', 'workload_settled')):
            raise Failure('cleanup_unconfirmed', 'Host could not confirm both TRAE child receipts')
