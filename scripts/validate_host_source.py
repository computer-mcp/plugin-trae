"""Run the deterministic TRAE companion against explicit clean source commits.

The driver exports both commits into a fresh directory outside both source checkouts
and their ancestors. It never edits input checkouts, contacts an installed App or
launches the vendor's executable.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time

FIXTURE = "TraeSourceIntegrationTests.swift"
SELECTOR = "TraeSourceIntegrationTests"
HOST_TEST_TARGET = "ComputerMCPMacOSTests"
HOST_FIXTURE_SOURCES = (
    "BuiltinToolCatalogSnapshotTests.swift",  # CatalogDiscoveryStub
    "GatewayFixedHostOperationTests.swift",  # FixedHostFixture
    "GatewayManagedHostFixture.swift",
    "PermissionTestFixtures.swift",
)
CASE_CLEANUP = {
    "declarations": "not-required",
    "caller-without-project": "confirmed",
    "read-only-caller": "confirmed",
    "provider-without-project": "confirmed",
    "plugin-use-denied": "confirmed",
    "skills-denied": "confirmed",
    "registered-skills": "confirmed",
    "container-boundaries": "confirmed",
    "native-permission": "confirmed",
    "managed-lifecycle": "confirmed",
    "scoped-revocation": "confirmed",
}
CASES = {
    "declarations", "registration", "dual-authority", "read-write", "skills",
    "boundaries", "container-persistence", "native-permission", "continuation",
    "cancellation", "early-close", "scoped-revocation", "host-removal", "cleanup",
}
INPUTS = (
    "computer-mcp-plugin.toml", "tests/Fixtures/" + FIXTURE + ".txt",
    "tests/Fixtures/acp.py", "scripts/validate_host_source.py", "scripts/build_package.py",
    "trae-vendor-execution.json", "bin/trae-mcp-adapter", "bin/trae_acp.py",
    "bin/trae_sessions.py", "bin/trae_vendor_execution.py", "bin/plugin_runtime.py",
)



def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revision(value):
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise argparse.ArgumentTypeError("Use a full lowercase 40-character commit SHA")
    return value


def absolute(value):
    path = Path(value)
    if not path.is_absolute():
        raise argparse.ArgumentTypeError("Use an absolute path")
    return path.resolve()


def output_directory(value):
    path = absolute(value)
    if Path(value).is_symlink():
        raise argparse.ArgumentTypeError("Output must be a new directory")
    return path


def git(root, *arguments):
    return subprocess.check_output(
        ["git", "-C", str(root), *arguments], text=True,
        stderr=subprocess.PIPE, timeout=15).strip()


def verify_source(root, sha):
    revision(sha)
    if not root.is_dir() or git(root, "rev-parse", "--show-toplevel") != str(root):
        raise ValueError("Source must be an existing repository root")
    if git(root, "rev-parse", "HEAD") != sha:
        raise ValueError("Source HEAD differs from its supplied commit")
    if git(root, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError("Source checkout must be clean, including untracked files")


def contains(parent, child):
    return child == parent or parent in child.parents


def contains_on_disk(parent, child):
    # A fresh path may have missing components, but its existing ancestors have identities.
    try:
        parent_stat = parent.stat()
    except FileNotFoundError:
        return False
    for path in (child, *child.parents):
        try:
            if os.path.samestat(parent_stat, path.stat()):
                return True
        except FileNotFoundError:
            continue
    return False


def validate_locations(host, plugin, output):
    if contains_on_disk(host, plugin) or contains_on_disk(plugin, host):
        raise ValueError("Host and plugin must be separate, non-nested source checkouts")
    if any(contains_on_disk(root, output) or contains_on_disk(output, root)
           for root in (host, plugin)):
        raise ValueError("Output must be outside both source checkouts and their ancestors")
    if output.exists() or output.is_symlink():
        raise ValueError("Output must be a new directory")


def run_process(command, cwd, environment, log, timeout):
    """Bound execution/output and reap the driver-owned command group on every exit."""
    with log.open("wb") as stream:
        process = subprocess.Popen(
            command, cwd=cwd, env=environment, stdout=stream,
            stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + timeout
        failure = None
        try:
            while process.poll() is None:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Command exceeded its deadline")
                if log.stat().st_size > 32 * 1024 * 1024:
                    raise RuntimeError("Command exceeded its 32 MiB output bound")
                time.sleep(0.05)
            if process.returncode:
                raise RuntimeError(f"Command exited {process.returncode}; inspect {log}")
        except BaseException as error:
            failure = error
        finally:
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                pass
            else:
                os.killpg(process.pid, signal.SIGKILL)
                if failure is None:
                    failure = RuntimeError("Command left descendants; its group was terminated")
            process.wait()
        if failure:
            raise failure
        if log.stat().st_size > 32 * 1024 * 1024:
            raise RuntimeError("Command exceeded its 32 MiB output bound")


def extract_source(archive, destination):
    """Export only bounded regular files and directories into a fresh directory."""
    if archive.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("Source archive exceeds 128 MiB")
    destination.mkdir()
    total = 0
    with tarfile.open(archive, "r:") as source:
        for index, entry in enumerate(source):
            target = destination / entry.name
            if (index >= 20000 or entry.name.startswith("/")
                    or ".." in Path(entry.name).parts or not contains(destination, target)
                    or not (entry.isdir() or entry.isfile())):
                raise ValueError("Unsafe or oversized source archive")
            total += entry.size
            if total > 128 * 1024 * 1024:
                raise ValueError("Expanded source exceeds 128 MiB")
            if entry.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(entry) as incoming, target.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                target.chmod(0o755 if entry.mode & 0o111 else 0o644)


def export_source(root, sha, destination, environment, output):
    archive = output / (destination.name + ".tar")
    run_process(
        ["git", "-C", str(root), "archive", "--format=tar", "--output", str(archive), sha],
        output, environment, output / (destination.name + "-export.log"), 30)
    try:
        extract_source(archive, destination)
    finally:
        archive.unlink(missing_ok=True)


def stage_consumer(host, plugin):
    test_directory = host / "Tests" / HOST_TEST_TARGET
    if not all((test_directory / name).is_file() for name in HOST_FIXTURE_SOURCES):
        raise ValueError("Host does not provide the required macOS test fixtures")
    with (test_directory / FIXTURE).open("xb") as destination:
        destination.write((plugin / INPUTS[1]).read_bytes())

    sources = (*HOST_FIXTURE_SOURCES, FIXTURE)
    unused = sorted(path.name for path in test_directory.glob("*.swift")
                    if path.name not in sources)
    # SwiftPM filters test execution after building the whole test product.
    # Scope the manifest in the export while retaining the Host's target settings and pins.
    with (host / "Package.swift").open("a", encoding="utf-8") as manifest:
        manifest.write(f"""
let traeTest = package.targets.first {{ $0.name == "{HOST_TEST_TARGET}" }}!
precondition(traeTest.type == .test)
traeTest.sources = {json.dumps(sources)}
traeTest.exclude += {json.dumps(unused)}
traeTest.dependencies.append("computer-mcp-execution-bootstrap")
package.products.removeAll {{ $0.name == "ComputerMCPApp" }}
package.targets.removeAll {{
  ($0.type == .test && $0 !== traeTest)
    || $0.name == "ComputerMCPApp" || $0.name == "ComputerMCPExecutionProbe"
}}
""")


def collect_evidence(directory, run_id):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Invalid consumer case evidence directory")
    records = {}
    for path in directory.iterdir():
        if (len(records) >= len(CASE_CLEANUP) or path.is_symlink() or not path.is_file()
                or path.suffix != ".json" or path.stat().st_size > 4096):
            raise ValueError("Invalid or excessive consumer case evidence")
        record = json.loads(path.read_text())
        if (not isinstance(record, dict) or set(record) != {"kind", "run_id", "case", "cleanup"}
                or record["kind"] != "deterministic" or record["run_id"] != run_id):
            raise ValueError("Invalid or stale consumer case evidence")
        case = record["case"]
        if not isinstance(case, str) or case not in CASE_CLEANUP or case in records:
            raise ValueError("Unknown or duplicate consumer case evidence")
        if record["cleanup"] != CASE_CLEANUP[case]:
            raise ValueError(f"Consumer case {case} did not confirm cleanup")
        records[case] = record["cleanup"]
    if missing := CASE_CLEANUP.keys() - records.keys():
        raise ValueError(f"Missing consumer case evidence for {', '.join(sorted(missing))}")
    return {
        "kind": "deterministic", "run_id": run_id, "tests_executed": len(records),
        "cases": sorted(CASES), "case_cleanup": records,
    }


def run(args):
    if sys.version_info < (3, 13):
        raise ValueError("The deterministic adapter requires Python 3.13 or newer")
    validate_locations(args.host_source, args.plugin_source, args.output)
    verify_source(args.host_source, args.host_sha)
    verify_source(args.plugin_source, args.plugin_sha)
    before = {name: digest(args.plugin_source / name) for name in INPUTS}
    args.output.mkdir(parents=True)
    output = args.output
    host = output / "host-source"
    plugin = output / "plugin-source"
    case_evidence = output / "case-evidence"
    case_evidence.mkdir()
    run_id = os.urandom(16).hex()
    result = {
        "host_sha": args.host_sha, "plugin_sha": args.plugin_sha,
        "inputs_sha256": before, "run_id": run_id, "kind": "deterministic",
        "native_verified": False, "status": "failed", "cleanup": "pending",
        "python_executable": str(Path(sys.executable).resolve()),
        "python_version": sys.version.split()[0],
    }
    environment = dict(os.environ)
    # No implicit TRAE source, target or evidence selection from the parent session.
    for key in list(environment):
        if key.startswith("COMPUTER_MCP_TRAE_"):
            del environment[key]
    # The Host fixture otherwise accepts a worker outside the fresh SwiftPM build.
    environment.pop("COMPUTER_MCP_TEST_GATEWAY_EXECUTABLE", None)
    environment.update({
        "COMPUTER_MCP_TRAE_PLUGIN": str(plugin),
        "COMPUTER_MCP_TRAE_CASE_EVIDENCE": str(case_evidence),
        "COMPUTER_MCP_TRAE_RUN_ID": run_id,
        "COMPUTER_MCP_TRAE_PYTHON": str(Path(sys.executable).resolve()),
    })
    try:
        export_source(args.host_source, args.host_sha, host, environment, output)
        export_source(args.plugin_source, args.plugin_sha, plugin, environment, output)
        for name, expected in before.items():
            if digest(plugin / name) != expected:
                raise ValueError("Exported plugin differs from its source commit")
        stage_consumer(host, plugin)
        packages = output / "packages"
        run_process([sys.executable, "-B", str(plugin / "scripts/build_package.py"), str(packages)],
                    plugin, environment, output / "package.log", 30)
        archive = packages / "trae.zip"
        result["archive_sha256"] = digest(archive)
        environment["COMPUTER_MCP_TRAE_ARCHIVE"] = str(archive)
        environment["COMPUTER_MCP_TRAE_ARCHIVE_SHA256"] = result["archive_sha256"]
        run_process(
            ["/usr/bin/swift", "test", "--build-system", "native", "--scratch-path",
             str(output / "build"), "--only-use-versions-from-resolved-file",
             "--disable-index-store", "--disable-xctest", "--parallel", "--filter", SELECTOR],
            host, environment, output / "swift-test.log", args.timeout)
        observed = collect_evidence(case_evidence, run_id)
        if digest(archive) != result["archive_sha256"]:
            raise ValueError("Tested archive changed during verification")
        if {name: digest(args.plugin_source / name) for name in INPUTS} != before:
            raise ValueError("Source input changed during verification")
        (output / "cases.json").write_text(json.dumps(observed, indent=2, sort_keys=True) + "\n")
        result.update(cases=observed["cases"], tests_executed=observed["tests_executed"],
                      case_cleanup=observed["case_cleanup"])
        result["status"] = "passed"
    finally:
        # Logs/case evidence survive; all exported sources and build output are owned here.
        for path in (host, plugin, output / "build"):
            if path.is_symlink():
                raise RuntimeError("Run-owned cleanup target was replaced by a symlink")
            if path.exists():
                shutil.rmtree(path)
        result["cleanup"] = ("confirmed" if result["status"] == "passed"
                             else "exports-removed; fixture-process-cleanup-unverified")
        try:
            verify_source(args.host_source, args.host_sha)
            verify_source(args.plugin_source, args.plugin_sha)
        except BaseException:
            result["status"] = "failed"
            raise
        finally:
            (output / "receipt.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"receipt": str(output / "receipt.json"), "status": "passed"}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-source", required=True, type=absolute)
    parser.add_argument("--host-sha", required=True, type=revision)
    parser.add_argument("--plugin-source", required=True, type=absolute)
    parser.add_argument("--plugin-sha", required=True, type=revision)
    parser.add_argument("--output", required=True, type=output_directory,
                        help="fresh absolute directory outside both source checkouts and their ancestors")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 1800:
        parser.error("--timeout must be between 1 and 1800 seconds")
    try:
        run(args)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Source verification failed: {error}\n")


if __name__ == "__main__":
    main()
