"""Driver checks use disposable files and mock Swift; no build or native vendor runs."""
import argparse
import importlib.util
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("validate_host_source", ROOT / "scripts/validate_host_source.py")
DRIVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DRIVER)


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="trae-driver-", dir=os.environ.get("COMPUTER_MCP_TRAE_TEST_OUTPUT"))
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.host = self.root / "host"
        self.plugin = self.root / "plugin"
        self.output = self.root / "output"
        self.host.mkdir()
        self.plugin.mkdir()
        for name in DRIVER.INPUTS:
            path = self.plugin / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / name).read_bytes())
        self.args = argparse.Namespace(host_source=self.host, plugin_source=self.plugin,
                                       host_sha="a" * 40, plugin_sha="b" * 40,
                                       output=self.output, timeout=1)

    def export(self, root, sha, destination, environment, output):
        destination.mkdir()
        if root == self.host:
            (destination / "Package.swift").write_text("// original Host manifest\n")
            directory = destination / "Tests" / DRIVER.HOST_TEST_TARGET
            directory.mkdir(parents=True)
            for name in (*DRIVER.HOST_FIXTURE_SOURCES, "UnrelatedTests.swift"):
                (directory / name).touch()
        else:
            for name in DRIVER.INPUTS:
                target = destination / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((root / name).read_bytes())

    def execute(self, command, cwd, environment, log, timeout):
        self.assertEqual(command[0], "/usr/bin/swift")
        self.assertIn("--scratch-path", command)
        self.assertIn("--parallel", command)
        self.assertIn("--only-use-versions-from-resolved-file", command)
        self.assertEqual(command[-1], DRIVER.SELECTOR)
        self.assertNotIn("COMPUTER_MCP_TEST_GATEWAY_EXECUTABLE", environment)
        archive = Path(environment["COMPUTER_MCP_TRAE_ARCHIVE"])
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),
                         environment["COMPUTER_MCP_TRAE_ARCHIVE_SHA256"])
        self.assertNotEqual(cwd, self.host)
        self.assertTrue((cwd / "Tests" / DRIVER.HOST_TEST_TARGET / DRIVER.FIXTURE).is_file())
        manifest = (cwd / "Package.swift").read_text()
        self.assertTrue(manifest.startswith("// original Host manifest\n"))
        self.assertIn(
            "traeTest.sources = " + json.dumps((*DRIVER.HOST_FIXTURE_SOURCES, DRIVER.FIXTURE)),
            manifest)
        self.assertIn('traeTest.exclude += ["UnrelatedTests.swift"]', manifest)
        self.assertIn('traeTest.dependencies.append("computer-mcp-execution-bootstrap")', manifest)
        directory = Path(environment["COMPUTER_MCP_TRAE_CASE_EVIDENCE"])
        run_id = environment["COMPUTER_MCP_TRAE_RUN_ID"]
        for case, cleanup in DRIVER.CASE_CLEANUP.items():
            self.write_case(directory / f"{case}.json", case, cleanup, run_id)
        log.write_text("mock Swift completed\n")

    @staticmethod
    def write_case(path, case, cleanup, run_id):
        path.write_text(json.dumps({
            "kind": "deterministic", "run_id": run_id, "case": case, "cleanup": cleanup,
        }))

    def run_mocked(self, execute=None):
        def dispatch(command, cwd, environment, log, timeout):
            if command[0] == "/usr/bin/swift":
                scratch = Path(command[command.index("--scratch-path") + 1])
                scratch.mkdir()
                return (execute or self.execute)(command, cwd, environment, log, timeout)
            self.assertEqual(Path(command[2]), cwd / "scripts/build_package.py")
            directory = Path(command[3])
            directory.mkdir()
            (directory / "trae.zip").write_bytes(b"mock package")
        with patch.object(DRIVER, "verify_source") as verify, \
                patch.object(DRIVER, "export_source", side_effect=self.export), \
                patch.object(DRIVER, "run_process", side_effect=dispatch):
            DRIVER.run(self.args)
            self.assertEqual(verify.call_count, 4)

    def test_requires_exact_clean_checkout(self):
        values = [str(self.host), "a" * 40, ""]
        with patch.object(DRIVER, "git", side_effect=values):
            DRIVER.verify_source(self.host, "a" * 40)
        for values in ([str(self.host), "b" * 40], [str(self.host), "a" * 40, "?? untracked"]):
            with patch.object(DRIVER, "git", side_effect=values), self.assertRaises(ValueError):
                DRIVER.verify_source(self.host, "a" * 40)
        for value in ("master", "a" * 7, "A" * 40, "0" * 41):
            with self.assertRaises(argparse.ArgumentTypeError):
                DRIVER.revision(value)

    def test_accepts_fresh_output_outside_sources(self):
        output = DRIVER.output_directory(str(self.root / "new" / "evidence"))
        DRIVER.validate_locations(self.host, self.plugin, output)
        self.assertFalse(output.exists())

    def test_output_and_sources_must_be_disjoint(self):
        for output in (self.host, self.plugin, self.host / "evidence",
                       self.plugin / "evidence", self.root):
            with self.subTest(output=output):
                with self.assertRaisesRegex(ValueError, "outside both source checkouts"):
                    DRIVER.validate_locations(self.host, self.plugin, output)
        with self.assertRaisesRegex(ValueError, "separate, non-nested"):
            DRIVER.validate_locations(self.host, self.host / "nested", self.output)

    def test_output_must_be_absolute_and_new(self):
        with self.assertRaisesRegex(argparse.ArgumentTypeError, "absolute path"):
            DRIVER.output_directory("relative-output")
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "new directory"):
            DRIVER.validate_locations(self.host, self.plugin, self.output)
        self.output.rmdir()
        self.output.symlink_to(self.root / "missing")
        with self.assertRaisesRegex(argparse.ArgumentTypeError, "new directory"):
            DRIVER.output_directory(str(self.output))

    def test_output_cannot_enter_checkout_through_symlink(self):
        alias = self.root / "alias"
        alias.symlink_to(self.plugin, target_is_directory=True)
        output = DRIVER.output_directory(str(alias / "evidence"))
        with self.assertRaisesRegex(ValueError, "outside both source checkouts"):
            DRIVER.validate_locations(self.host, self.plugin, output)

    def test_output_containment_uses_volume_case_rules(self):
        for source in (self.host, self.plugin):
            alias = source.with_name(source.name.upper())
            output = DRIVER.output_directory(str(alias / "missing" / "evidence"))
            with self.subTest(source=source):
                if alias.exists():
                    self.assertTrue(alias.samefile(source))
                    with self.assertRaisesRegex(ValueError, "outside both source checkouts"):
                        DRIVER.validate_locations(self.host, self.plugin, output)
                else:
                    DRIVER.validate_locations(self.host, self.plugin, output)
                self.assertFalse(output.parent.exists())

    def test_output_cannot_alias_checkout_ancestor(self):
        alias = self.root.with_name(self.root.name.upper())
        if not alias.exists():
            self.skipTest("Temporary directory is on a case-sensitive volume")
        self.assertTrue(alias.samefile(self.root))
        output = DRIVER.output_directory(str(alias))
        with self.assertRaisesRegex(ValueError, "outside both source checkouts"):
            DRIVER.validate_locations(self.host, self.plugin, output)

    def test_success_exports_without_editing_inputs_and_removes_owned_trees(self):
        original = {name: (self.plugin / name).read_bytes() for name in DRIVER.INPUTS}
        with patch.dict(os.environ, {"COMPUTER_MCP_TEST_GATEWAY_EXECUTABLE": "/external/worker"}):
            self.run_mocked()
        receipt = json.loads((self.output / "receipt.json").read_text())
        self.assertEqual(receipt["status"], "passed")
        self.assertEqual(receipt["cleanup"], "confirmed")
        self.assertFalse(receipt["native_verified"])
        self.assertEqual(set(receipt["cases"]), DRIVER.CASES)
        self.assertEqual(receipt["tests_executed"], len(DRIVER.CASE_CLEANUP))
        self.assertEqual(receipt["case_cleanup"], DRIVER.CASE_CLEANUP)
        evidence = json.loads((self.output / "cases.json").read_text())
        self.assertEqual(evidence["run_id"], receipt["run_id"])
        self.assertEqual(evidence["tests_executed"], len(DRIVER.CASE_CLEANUP))
        self.assertEqual(evidence["case_cleanup"], DRIVER.CASE_CLEANUP)
        self.assertEqual(len(list((self.output / "case-evidence").iterdir())),
                         len(DRIVER.CASE_CLEANUP))
        self.assertTrue((self.output / "packages/trae.zip").is_file())
        self.assertEqual(original, {name: (self.plugin / name).read_bytes() for name in DRIVER.INPUTS})
        for name in ("host-source", "plugin-source", "build"):
            self.assertFalse((self.output / name).exists())
        self.assertFalse((self.host / "Tests").exists())

    def test_requires_distinct_current_cases_with_verified_cleanup(self):
        for variant, case, cleanup, run_id, error in (
            ("missing", None, None, None, "Missing consumer case evidence for managed-lifecycle"),
            ("stale", "managed-lifecycle", "confirmed", "old-run", "stale"),
            ("duplicate", "declarations", "not-required", "this-run", "duplicate"),
            ("unknown", "unexpected", "confirmed", "this-run", "Unknown"),
            ("unconfirmed", "managed-lifecycle", "not-required", "this-run", "confirm cleanup"),
        ):
            with self.subTest(variant=variant):
                directory = self.root / variant
                directory.mkdir()
                for name, expected in DRIVER.CASE_CLEANUP.items():
                    if name != "managed-lifecycle":
                        self.write_case(directory / f"{name}.json", name, expected, "this-run")
                if case is not None:
                    self.write_case(directory / "last.json", case, cleanup, run_id)
                with self.assertRaisesRegex(ValueError, error):
                    DRIVER.collect_evidence(directory, "this-run")

    def test_evidence_rejects_links_and_oversized_records(self):
        directory = self.root / "evidence"
        directory.mkdir()
        record = directory / "record.json"
        record.symlink_to(self.root / "missing.json")
        with self.assertRaisesRegex(ValueError, "Invalid or excessive"):
            DRIVER.collect_evidence(directory, "this-run")
        record.unlink()
        record.write_bytes(b"x" * 4097)
        with self.assertRaisesRegex(ValueError, "Invalid or excessive"):
            DRIVER.collect_evidence(directory, "this-run")

    def test_no_matching_swift_test_cannot_report_success(self):
        def no_test(*arguments):
            pass
        with self.assertRaisesRegex(ValueError, "Missing consumer case evidence"):
            self.run_mocked(no_test)
        receipt = json.loads((self.output / "receipt.json").read_text())
        self.assertEqual(receipt["status"], "failed")
        self.assertIn("unverified", receipt["cleanup"])
        self.assertFalse((self.output / "host-source").exists())

    def test_command_failure_retains_logs_and_removes_exports(self):
        def failure(command, cwd, environment, log, timeout):
            log.write_text("failure evidence\n")
            directory = Path(environment["COMPUTER_MCP_TRAE_CASE_EVIDENCE"])
            self.write_case(directory / "declarations.json", "declarations", "not-required",
                            environment["COMPUTER_MCP_TRAE_RUN_ID"])
            raise RuntimeError("injected failure")
        with self.assertRaisesRegex(RuntimeError, "injected"):
            self.run_mocked(failure)
        self.assertEqual((self.output / "swift-test.log").read_text(), "failure evidence\n")
        self.assertTrue((self.output / "case-evidence/declarations.json").is_file())
        self.assertFalse((self.output / "cases.json").exists())
        self.assertFalse((self.output / "plugin-source").exists())
        self.assertFalse((self.output / "build").exists())
        self.assertEqual(json.loads((self.output / "receipt.json").read_text())["status"], "failed")

    def test_source_change_during_execution_invalidates_success(self):
        def mutate(*arguments):
            self.execute(*arguments)
            (self.plugin / "computer-mcp-plugin.toml").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.run_mocked(mutate)
        self.assertEqual(json.loads((self.output / "receipt.json").read_text())["status"], "failed")

    def test_archive_rejects_escape_and_links(self):
        for name, kind in (("../escape", tarfile.REGTYPE), ("link", tarfile.SYMTYPE)):
            archive = self.root / "source.tar"
            with tarfile.open(archive, "w") as output:
                item = tarfile.TarInfo(name)
                item.type = kind
                item.linkname = "/outside"
                output.addfile(item, io.BytesIO())
            with self.assertRaises(ValueError):
                DRIVER.extract_source(archive, self.root / ("unpack-" + str(kind)))
        self.assertFalse((self.root / "escape").exists())

    def test_archive_preserves_executable_mode_and_bytes(self):
        archive = self.root / "source.tar"
        with tarfile.open(archive, "w") as output:
            item = tarfile.TarInfo("bin/peer")
            item.mode, item.size = 0o755, 4
            output.addfile(item, io.BytesIO(b"peer"))
        unpacked = self.root / "unpacked"
        DRIVER.extract_source(archive, unpacked)
        self.assertEqual((unpacked / "bin/peer").read_bytes(), b"peer")
        self.assertEqual((unpacked / "bin/peer").stat().st_mode & 0o777, 0o755)

    def test_bounded_process_execution_and_failure(self):
        log = self.root / "command.log"
        DRIVER.run_process([sys.executable, "-B", "-c", "print('owned child')"], self.root,
                           dict(os.environ), log, 2)
        self.assertIn("owned child", log.read_text())
        with self.assertRaisesRegex(RuntimeError, "exited 3"):
            DRIVER.run_process([sys.executable, "-B", "-c", "raise SystemExit(3)"], self.root,
                               dict(os.environ), log, 2)
        with self.assertRaises(TimeoutError):
            DRIVER.run_process([sys.executable, "-B", "-c", "import time; time.sleep(10)"],
                               self.root, dict(os.environ), log, 0.1)


if __name__ == "__main__":
    unittest.main()
