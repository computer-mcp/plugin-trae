import importlib.util
from pathlib import Path
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('validate_host', ROOT / 'scripts/validate_host.py')
validate_host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_host)


class HostValidationTests(unittest.TestCase):
    def test_configuration_scopes_each_profile_to_the_selected_project(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / 'plugin package'
            project = Path(directory) / 'project "quoted"'
            for readonly in (False, True):
                with self.subTest(readonly=readonly):
                    config = tomllib.loads(validate_host.configuration(package, project, readonly=readonly))
                    selected = config['projects'][0]
                    profile = config['profiles'][0]
                    self.assertEqual(config['runtime']['project_id'], selected['id'])
                    self.assertEqual(profile['projects'], [selected['id']])
                    self.assertEqual(selected['path'], str(project))
                    self.assertEqual(len(config['projects']), 1)
                    self.assertEqual(profile['mode'], 'read-only' if readonly else 'local-full-access')
                    self.assertIs(profile['full_shell_enabled'], not readonly)
                    self.assertEqual(config['mcp']['servers'][0]['command'], str(package / 'bin/trae-mcp-adapter'))
                    self.assertNotIn('workspace_id', config['runtime'])
                    self.assertNotIn('workspaces', profile)
                    self.assertNotIn('workspaces', config)


if __name__ == '__main__':
    unittest.main()
