import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('validate_host', ROOT / 'scripts/validate_host.py')
validate_host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_host)


class HostValidationTests(unittest.TestCase):
    def test_extraction_preserves_exact_manifest_and_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory)
            (package / 'bin').mkdir()
            adapter = package / 'bin/trae-mcp-adapter'
            adapter.write_text('fixture')
            adapter.chmod(0o755)
            manifest = package / 'computer-mcp-plugin.toml'
            manifest.write_bytes(b'exact manifest')
            validate_host.verify_extraction(package, b'exact manifest')
            with self.assertRaisesRegex(AssertionError, 'Manifest'):
                validate_host.verify_extraction(package, b'other manifest')
            adapter.chmod(0o644)
            with self.assertRaisesRegex(AssertionError, 'Executable'):
                validate_host.verify_extraction(package, b'exact manifest')


if __name__ == '__main__':
    unittest.main()
