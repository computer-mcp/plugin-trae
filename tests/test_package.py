import hashlib
import importlib.util
import io
import json
from pathlib import Path
import stat
import tempfile
import tomllib
import sys
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'bin'))
spec = importlib.util.spec_from_file_location('package', ROOT / 'scripts/build_package.py')
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


class PackageTests(unittest.TestCase):
    def test_deterministic_archive_and_runtime_closure(self):
        first, manifest = package.package_bytes(ROOT)
        second, _ = package.package_bytes(ROOT)
        self.assertEqual(first, second)
        self.assertEqual(manifest['id'], 'trae')
        self.assertIs(type(manifest['plugin_api']), int)
        self.assertEqual(manifest['plugin_api'], 1)
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            self.assertEqual(archive.read('computer-mcp-plugin.toml'), (ROOT / 'computer-mcp-plugin.toml').read_bytes())
            self.assertEqual(set(archive.namelist()), {
                'computer-mcp-plugin.toml', 'trae-vendor-execution.json', 'bin/trae_vendor_execution.py',
                'bin/trae-mcp-adapter', 'bin/trae_acp.py', 'bin/trae_sessions.py',
                'bin/plugin_runtime.py', 'skills/trae/SKILL.md',
                'README.md', 'CONTRIBUTING.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md',
                'docs/README.md', 'docs/Architecture/Package.md',
                'docs/Reference/Interface.md', 'docs/Reference/Release.md',
                '.github/assets/logo/logo-light.png', '.github/assets/logo/logo-dark.png',
            })
            for name in ('README.md', 'CONTRIBUTING.md',
                         '.github/assets/logo/logo-light.png',
                         '.github/assets/logo/logo-dark.png'):
                self.assertEqual(archive.read(name), (ROOT / name).read_bytes())
            self.assertEqual(
                {name for name in archive.namelist() if name.startswith('.')},
                {'.github/assets/logo/logo-light.png', '.github/assets/logo/logo-dark.png'},
            )
            self.assertEqual(stat.S_IMODE(archive.getinfo('bin/trae-mcp-adapter').external_attr >> 16), 0o755)
            self.assertFalse(any('tests/' in name or '__pycache__' in name or name.endswith('.pyc') for name in archive.namelist()))

    def test_manifest_requirements_match_actual_adapter_catalog(self):
        from trae_sessions import Trae
        manifest = tomllib.loads((ROOT / 'computer-mcp-plugin.toml').read_text())
        self.assertEqual([(p['id'], p['access']) for p in manifest['permissions']], [('project', 'write')])
        self.assertTrue(manifest['permissions'][0]['purpose'].strip())
        self.assertNotIn('host_service_contract', manifest)
        self.assertNotIn('cli', manifest)
        self.assertEqual([skill['id'] for skill in manifest['skills']], ['trae'])
        mcp = manifest['mcp'][0]
        self.assertEqual(mcp['requirements'], {'project': 'write'})
        tools = Trae('/unused-fixture', manifest['version']).tools()
        readonly = {tool.name for tool in tools if tool.risk == 'read-only'}
        self.assertEqual(set(mcp['tool_requirements']), readonly)
        for requirement in mcp['tool_requirements'].values():
            self.assertEqual(requirement, {'project': 'read'})
        for tool in tools:
            self.assertNotIn('requirements', tool.__dict__)

    def test_shipped_network_request_matches_public_enterprise_cli(self):
        _, manifest = package.package_bytes(ROOT)
        sandbox = manifest['sandbox']
        self.assertEqual(sandbox['network'], {
            'level': 'custom',
            'hosts': [
                'console.enterprise.trae.cn',
                'lf-cdn.trae.com.cn',
                'lf-trae.toscdn.com',
                'p11-market.byteimg.com',
            ],
            'include_trusted': False,
        })
        self.assertTrue(sandbox['purpose'].strip())
        self.assertIs(sandbox.get('full_access', False), False)
        self.assertFalse(sandbox.get('read_exceptions'))

    def test_managed_signature_binds_the_packaged_adapter_and_exact_native_effects(self):
        from trae_acp import NATIVE_VERSION
        from trae_sessions import Trae
        data, manifest = package.package_bytes(ROOT)
        declaration = manifest['mcp'][0]['vendor_execution']
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(set(declaration['files']), {
                declaration['signature'], *(name for name in archive.namelist() if name.startswith('bin/')),
            })
            for path, expected in declaration['files'].items():
                self.assertEqual(hashlib.sha256(archive.read(path)).hexdigest(), expected)
            signature = json.loads(archive.read(declaration['signature']))
        self.assertEqual(signature['dependency'], declaration['dependency'])
        self.assertEqual(signature['version_stdout'], NATIVE_VERSION)
        self.assertEqual(signature['probe'], ['--version'])
        self.assertEqual(signature['workload'],
                         ['--sandbox', 'read-only', '--ask-for-approval', 'on-request',
                          '-c', 'analytics.enabled=false', 'acp', 'serve'])
        self.assertEqual(set(signature['tools']), {tool.name for tool in Trae(None, 'test').tools()})
        self.assertEqual({name: effect for name, effect in signature['tools'].items() if effect != 'observe'}, {
            'trae.session.open': 'detached_acquire', 'trae.session.prompt': 'detached_prompt',
            'trae.session.close': 'close', 'trae.permissions.respond': 'answer',
            'trae.turn.cancel': 'stop',
        })

    def test_packaging_rejects_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in package.INCLUDE:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).symlink_to(ROOT / name)
            with self.assertRaisesRegex(ValueError, 'regular files'):
                package.package_bytes(root)


if __name__ == '__main__':
    unittest.main()
