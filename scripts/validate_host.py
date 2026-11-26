"""Validate exact archive extraction with an explicit standalone host binary.

Reviewed provider authority and deterministic execution belong to validate_host_source.py.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent.parent


def require(value, message):
    if not value:
        raise AssertionError(message)


def verify_extraction(package, manifest):
    require((package / 'computer-mcp-plugin.toml').read_bytes() == manifest,
            'Manifest bytes differ after extraction')
    require(os.access(package / 'bin/trae-mcp-adapter', os.X_OK), 'Executable mode was lost')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    host, archive = args.host.resolve(strict=True), args.archive.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=False)
    manifest = tomllib.loads((ROOT / 'computer-mcp-plugin.toml').read_text())
    with tempfile.TemporaryDirectory(prefix='computer-mcp-trae-package-') as temporary:
        private = Path(temporary)
        home, project = private / 'home', private / 'project'
        home.mkdir(); project.mkdir()
        environment = {'HOME': str(home), 'TRAE_HOME': str(home / 'trae'), 'TRAE_FIXTURE': 'normal',
                       'PYTHONDONTWRITEBYTECODE': '1', 'LANG': 'en_US.UTF-8',
                       'PATH': os.pathsep.join([str(Path(sys.executable).parent), '/usr/bin', '/bin', '/usr/sbin', '/sbin'])}

        def command(argv):
            value = subprocess.run([str(host), *argv], cwd=project, env=environment,
                                   capture_output=True, timeout=90)
            require(value.returncode == 0, value.stderr.decode(errors='replace')[:4096])
            return value.stdout

        version = command(['--version']).decode().strip()
        inputs = private / 'inputs'; inputs.mkdir()
        (inputs / 'trae.zip').write_bytes(archive.read_bytes())
        archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
        (inputs / 'index.json').write_text(json.dumps([{'id': 'trae', 'version': manifest['version'],
            'archive': 'trae.zip', 'sha256': archive_hash}]))
        validated = command(['_bundle-plugins', '--index', str(inputs / 'index.json'), '--output',
                             str(private / 'packages'), '--architectures', 'arm64'])
        (args.output / 'archive-validation.json').write_bytes(validated)
        package = private / 'packages/trae'
        verify_extraction(package, (ROOT / 'computer-mcp-plugin.toml').read_bytes())
    receipt = {'evidence_class': 'exact-package-extraction', 'version': manifest['version'],
               'host_version': version, 'host_sha256': hashlib.sha256(host.read_bytes()).hexdigest(),
               'archive_sha256': archive_hash, 'provider_authority_verified': False,
               'real_model_verified': False,
               'production_host_used': False}
    (args.output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'status': 'passed', 'receipt': str(args.output / 'receipt.json')}))


if __name__ == '__main__':
    main()
