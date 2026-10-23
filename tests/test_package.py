import importlib.util
import io
from pathlib import Path
import stat
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent.parent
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
                'computer-mcp-plugin.toml',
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
