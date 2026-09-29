"""Check the supported native ACP handshake in private, unauthenticated state."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def probe(executable):
    sys.path.insert(0, str(ROOT / 'bin'))
    from plugin_runtime import EventBuffer
    from trae_acp import ACPPeer, NativeError
    peer = ACPPeer(str(executable), os.getcwd())
    try:
        events = EventBuffer()
        negotiation = peer.initialize('0.1.0', events)
        try:
            peer.open_session('new', None, events)
        except NativeError as error:
            if error.native_code != -32000 or 'Authentication required' not in str(error):
                raise
            outcome = {'native_code': error.native_code, 'message': str(error)}
        else:
            raise RuntimeError('Private native session unexpectedly bypassed the authentication prerequisite')
    finally:
        peer.close()
    return {'evidence_class': 'native-acp-handshake', 'negotiation': negotiation,
            'session_creation': outcome, 'model_prompt_sent': False, 'authentication_attempted': False,
            'cleanup_confirmed': peer.cleanup_confirmed,
            'executable_sha256': hashlib.sha256(executable.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--executable', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--probe', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    executable = args.executable.resolve(strict=True)
    if args.probe:
        print(json.dumps(probe(executable)))
        return
    if args.output is None:
        parser.error('--output is required')
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='computer-mcp-trae-native-') as directory:
        private = Path(directory)
        for name in ('home', 'trae', 'workspace'):
            (private / name).mkdir()
        environment = {'HOME': str(private / 'home'), 'TRAE_HOME': str(private / 'trae'),
                       'PATH': os.pathsep.join([str(Path(sys.executable).parent), '/usr/bin', '/bin']),
                       'LANG': 'en_US.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--probe',
                                 '--executable', str(executable)], cwd=private / 'workspace',
                                env=environment, capture_output=True, timeout=60)
        (args.output / 'stdout.log').write_bytes(result.stdout)
        (args.output / 'stderr.log').write_bytes(result.stderr)
        if result.returncode:
            raise SystemExit('Native ACP validation failed; inspect the preserved output directory')
        receipt = json.loads(result.stdout)
        if receipt['cleanup_confirmed'] is not True:
            raise SystemExit('Native cleanup was not confirmed')
        (args.output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
        print(json.dumps({'status': 'passed', 'receipt': str(args.output / 'receipt.json')}))


if __name__ == '__main__':
    main()
