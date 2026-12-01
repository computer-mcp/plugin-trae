"""Bounded MCP fixture client. No vendor account or model is used."""
import io
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from build_package import package_bytes

PEER = ROOT / 'tests/Fixtures/acp.py'


class PackagedAdapterTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.archive = (Path(os.environ['TRAE_TEST_ARCHIVE']).read_bytes()
                       if 'TRAE_TEST_ARCHIVE' in os.environ else package_bytes(ROOT)[0])
        cls.package_root = root / 'package'
        with zipfile.ZipFile(io.BytesIO(cls.archive)) as archive:
            archive.extractall(cls.package_root)
            for entry in archive.infolist():
                (cls.package_root / entry.filename).chmod((entry.external_attr >> 16) & 0o777)
        cls.manifest = tomllib.loads((cls.package_root / 'computer-mcp-plugin.toml').read_text())
        cls.adapter = cls.package_root / cls.manifest['mcp'][0]['executable']['path']
        dependencies = root / 'dependencies'
        dependencies.mkdir()
        (dependencies / 'python3').symlink_to(sys.executable)
        (dependencies / 'traecli').symlink_to(PEER)
        cls.path = f'{dependencies}:/usr/bin:/bin'

    def environment(self, directory, **variables):
        return {'PATH': self.path, 'HOME': str(directory), 'PYTHONDONTWRITEBYTECODE': '1',
                **variables}

    def start_client(self, directory, environment=None, command=None, *, pass_fds=()):
        client = Client(directory, self.environment(directory, **(environment or {})),
                        command or [str(self.adapter)], pass_fds=pass_fds)
        self.addCleanup(client.close)
        return client


class Client:
    def __init__(self, directory, environment, command, *, pass_fds=()):
        self.process = subprocess.Popen(
            command, cwd=directory, env=environment, pass_fds=pass_fds,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.buffer = bytearray()
        self.serial = 1
        self.saved = {}
        try:
            response = self.request('initialize', {
                'protocolVersion': '2025-06-18',
                'capabilities': {},
                'clientInfo': {'name': 'fixture', 'version': '1'},
            })
            self.initialized = response['result']
            self.send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        except BaseException:
            self.close()
            raise
    def send(self, value):
        self.process.stdin.write(json.dumps(value).encode()+b'\n');self.process.stdin.flush()
    def receive(self, timeout=10):
        deadline = time.monotonic()+timeout
        with selectors.DefaultSelector() as s:
            s.register(self.process.stdout,selectors.EVENT_READ)
            while b'\n' not in self.buffer:
                remaining = deadline-time.monotonic()
                if remaining<=0 or not s.select(remaining):raise AssertionError('MCP response deadline exceeded')
                part = os.read(self.process.stdout.fileno(),65536)
                if not part:raise AssertionError('MCP closed without a response')
                self.buffer.extend(part)
                if len(self.buffer)>2*1048576:raise AssertionError('MCP response exceeds test bound')
        line,rest = self.buffer.split(b'\n',1);self.buffer=bytearray(rest)
        return json.loads(line)
    def begin(self, name, arguments, origin=None):
        self.serial += 1
        params = {'name':name,'arguments':arguments}
        if origin is not None: params['_meta'] = {'io.github.computer-mcp/work-invocation':origin}
        self.send({'jsonrpc':'2.0','id':self.serial,'method':'tools/call','params':params})
        return self.serial
    def wait(self, identifier, timeout=10):
        if identifier in self.saved:return self.saved.pop(identifier)
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            response = self.receive(max(.001,deadline-time.monotonic()))
            if response.get('id')==identifier:return response
            self.saved[response.get('id')] = response
        raise AssertionError('MCP request deadline exceeded')
    def call(self,name,arguments=None,timeout=10):return self.wait(self.begin(name,arguments or {}),timeout)
    def request(self,method,params=None):
        self.serial+=1
        self.send({'jsonrpc':'2.0','id':self.serial,'method':method,'params':params or {}})
        return self.wait(self.serial)
    @staticmethod
    def value(response):return response['result']['structuredContent']['result']
    def close(self):
        if not self.process.stdin.closed:self.process.stdin.close()
        try:
            try:
                self.process.wait(timeout=6)
            except subprocess.TimeoutExpired as error:
                self.process.kill()
                self.process.wait(timeout=2)
                raise AssertionError('MCP peer required forced shutdown') from error
        finally:
            for stream in (self.process.stdout,self.process.stderr):
                stream.close()


def wait_file(path, seconds=8):
    end = time.monotonic()+seconds
    while time.monotonic()<end:
        if Path(path).exists():
            try:return json.loads(Path(path).read_text())
            except (ValueError,OSError):pass
        time.sleep(.02)
    raise AssertionError('Fixture did not reach its execution checkpoint')


def process_alive(pid):
    r=subprocess.run(['/bin/ps','-p',str(pid),'-o','stat='],capture_output=True,text=True,timeout=1)
    if r.stderr.strip() or r.returncode not in (0,1):
        raise AssertionError('Cannot verify owned process state: '+r.stderr.strip())
    return bool(r.stdout.strip()) and not r.stdout.strip().startswith('Z')


def wait_stopped(pids, seconds=6):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if not any(process_alive(pid) for pid in pids):return
        time.sleep(.05)
    raise AssertionError('Owned fixture processes survived cleanup')
