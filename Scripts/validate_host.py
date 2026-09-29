"""Accept an exact archive through an isolated Computer MCP host using fixtures."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'Tests'))
from support import Client, wait_stopped


def require(value, message):
    if not value:
        raise AssertionError(message)


def checked(client, name, arguments=None):
    result = client.call(name, arguments or {}, timeout=20)
    require('error' not in result and not result['result'].get('isError'), 'Tool failed: ' + name + ' ' + json.dumps(result)[:4096])
    return Client.value(result)


def wait_for(operation, predicate):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        value = operation()
        if predicate(value):
            return value
        time.sleep(.03)
    raise AssertionError('Host did not reach the expected owned state')


def configuration(package, workspace, readonly=False):
    q = json.dumps
    return f'''schema_version = 1
[server]
name = "trae-package-acceptance"
[runtime]
caller = "local-mcp"
profile = "validation"
workspace_id = "primary"
[policy]
default_timeout_ms = 20000
max_output_bytes = 1048576
shell_enabled = false
[[profiles]]
id = "validation"
mode = "{'read-only' if readonly else 'local-full-access'}"
confirmation_policy = "never"
capabilities = ["*"]
workspaces = ["primary"]
allowed_callers = ["local-mcp"]
full_shell_enabled = {'false' if readonly else 'true'}
[[workspaces]]
id = "primary"
display_name = "Isolated ACP fixture"
path = {q(str(workspace))}
[[mcp.servers]]
id = "trae-adapter"
transport = "stdio"
command = {q(str(package / 'bin/trae-mcp-adapter'))}
args = ["--executable", {q(str(ROOT / 'Tests/Fixtures/acp.py'))}]
exposure = "reexport"
prefix = ""
allow_any_tool = true
capabilities = ["tools", "resources"]
startup_timeout_ms = 10000
request_timeout_ms = 20000
[skills]
enabled = false
[builtin]
enabled = []
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    host, archive = args.host.resolve(strict=True), args.archive.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=False)
    manifest = tomllib.loads((ROOT / 'computer-mcp-plugin.toml').read_text())
    checks = {}
    with tempfile.TemporaryDirectory(prefix='computer-mcp-trae-package-') as temporary:
        private = Path(temporary)
        home, workspace = private / 'home', private / 'workspace'
        home.mkdir(); workspace.mkdir()
        environment = {'HOME': str(home), 'TRAE_HOME': str(home / 'trae'), 'TRAE_FIXTURE': 'permission',
                       'PYTHONDONTWRITEBYTECODE': '1', 'LANG': 'en_US.UTF-8',
                       'PATH': os.pathsep.join([str(Path(sys.executable).parent), '/usr/bin', '/bin', '/usr/sbin', '/sbin'])}

        def command(argv):
            value = subprocess.run([str(host), *argv], cwd=workspace, env=environment,
                                   capture_output=True, timeout=90)
            require(value.returncode == 0, value.stderr.decode(errors='replace')[:4096])
            return value.stdout

        version = command(['--version']).decode().strip()
        require(version.startswith('1.3.0 '), 'This acceptance requires the reviewed 1.3.0 host')
        inputs = private / 'inputs'; inputs.mkdir()
        (inputs / 'trae.zip').write_bytes(archive.read_bytes())
        archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
        (inputs / 'index.json').write_text(json.dumps([{'id': 'trae', 'version': manifest['version'],
            'archive': 'trae.zip', 'sha256': archive_hash}]))
        validated = command(['_bundle-plugins', '--index', str(inputs / 'index.json'), '--output',
                             str(private / 'packages'), '--architectures', 'arm64'])
        (args.output / 'archive-validation.json').write_bytes(validated)
        package = private / 'packages/trae'
        require((package / 'computer-mcp-plugin.toml').read_bytes() == (ROOT / 'computer-mcp-plugin.toml').read_bytes(),
                'Manifest bytes differ after extraction')
        require(os.access(package / 'bin/trae-mcp-adapter', os.X_OK), 'Executable mode was lost')
        config = private / 'gateway.toml'
        config.write_text(configuration(package, workspace))
        (args.output / 'configuration.txt').write_bytes(command(['config', 'validate', '--config', str(config)]))
        client = Client(str(workspace), environment, [str(host), 'serve', 'stdio', '--config', str(config)])
        try:
            catalog = client.request('tools/list')['result']['tools']
            native = [t for t in catalog if t['name'].startswith('trae.')]
            require(len(native) == 13, 'Host did not expose the complete adapter tool inventory')
            require(all('io.github.computer-mcp/work' not in t.get('_meta', {}) for t in native),
                    'Connection-local work declaration escaped through gateway reexport')
            (args.output / 'catalog.json').write_text(json.dumps(native, indent=2) + '\n')

            def ownership(count):
                return wait_for(lambda: checked(client, 'mcp.servers.status', {'server': 'trae-adapter'})['servers'][0]['connection']['provider_work'],
                    lambda value: value['resource_count'] == count and value['unsettled_invocation_count'] == 0 and not value['observation_pending'])

            session = checked(client, 'trae.session.open')['session_handle']
            wait_for(lambda: checked(client, 'trae.session.status', {'session_handle': session}), lambda value: value['state'] == 'ready')
            turn = checked(client, 'trae.session.prompt', {'session_handle': session, 'prompt': 'fixture'})['turn_id']
            permission = wait_for(lambda: checked(client, 'trae.permissions.list', {'session_handle': session}),
                                  lambda value: bool(value['requests']))['requests'][0]
            require(not (workspace / 'permission-outcome.json').exists(), 'Native permission was answered implicitly')
            checked(client, 'trae.permissions.respond', {'session_handle': session, 'permission_id': permission['permission_id'], 'option_id': 'reject'})
            result = wait_for(lambda: checked(client, 'trae.turn.result', {'turn_id': turn}), lambda value: value['completed'])
            require(result['native']['stopReason'] == 'end_turn', 'Native turn did not settle')
            checks['retained_work'] = ownership(2)
            closed = checked(client, 'trae.session.close', {'session_handle': session})
            require(closed['cleanup_confirmed'], 'Native cleanup was not confirmed')
            checked(client, 'trae.session.release', {'session_handle': session})
            checks['released_work'] = ownership(0)
            pid = json.loads((workspace / 'native-process.json').read_text())['pid']
            wait_stopped([pid])
        finally:
            client.close()
        readonly_workspace = private / 'readonly'; readonly_workspace.mkdir()
        config.write_text(configuration(package, readonly_workspace, readonly=True))
        client = Client(str(readonly_workspace), environment, [str(host), 'serve', 'stdio', '--config', str(config)])
        try:
            result = client.call('trae.session.open')
            require('error' in result or result['result'].get('isError'), 'Read-only host admitted native execution')
            require(not (readonly_workspace / 'native-process.json').exists(), 'Denied execution started the native process')
            checks['host_risk_floor'] = 'passed'
        finally:
            client.close()
    receipt = {'evidence_class': 'exact-package-isolated-host-fixture', 'version': manifest['version'],
               'host_version': version, 'host_sha256': hashlib.sha256(host.read_bytes()).hexdigest(),
               'archive_sha256': archive_hash, 'checks': checks, 'real_model_verified': False,
               'production_host_used': False}
    (args.output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'status': 'passed', 'receipt': str(args.output / 'receipt.json')}))


if __name__ == '__main__':
    main()
