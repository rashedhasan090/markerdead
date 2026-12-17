import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

from markerdead.analyze import analyze
from markerdead.cli import main
from markerdead.sources import Req, collect, split_req

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(lines, minors=("3.10", "3.11", "3.12"), scope="deps", extra="",
        profiles=("linux-x86_64", "macos-arm64", "windows-amd64")):
    reqs = []
    for i, raw in enumerate(lines, 1):
        n, s, m = split_req(raw)
        reqs.append(Req(raw, n, s, m, "x", i, scope, extra))
    return analyze(reqs, list(minors), list(profiles))


def codes(findings):
    return sorted(f.code for f in findings)


class TestFindings(unittest.TestCase):
    def test_never_true_outside_support(self):
        f = run(["tomli; python_version < '3.10'"])
        self.assertEqual(codes(f), ["never-true"])
        self.assertIn("3.9", f[0].message)

    def test_contradiction(self):
        f = run(["x; sys_platform == 'linux' and os_name == 'nt'"])
        self.assertEqual(codes(f), ["never-true"])
        self.assertIn("contradiction", f[0].message)

    def test_always_true(self):
        self.assertEqual(codes(run(["x; python_version >= '3.6'"])), ["always-true"])

    def test_live_marker_is_quiet(self):
        self.assertEqual(run(["tomli; python_version < '3.11'"]), [])

    def test_typo_values(self):
        f = run(["pywin32; sys_platform == 'windows'", "a; platform_system == 'darwin'",
                 "b; implementation_name == 'CPython'", "c; os_name == 'windows'"])
        self.assertEqual(codes(f), ["unknown-value"] * 4)
        self.assertIn("win32", f[0].message)

    def test_freebsd_prefix_ok(self):
        self.assertNotIn("unknown-value", codes(run(["x; sys_platform == 'freebsd14'"])))

    def test_legacy_and_unknown_variables(self):
        self.assertEqual(codes(run(["a; os.name == 'nt'", "b; python_impl == 'x'"])),
                         ["legacy-variable", "unknown-variable"])

    def test_patch_in_python_version(self):
        f = run(["a; python_version == '3.10.4'"])
        self.assertEqual(codes(f), ["patch-in-python_version"])
        self.assertEqual(f[0].severity, "error")
        self.assertIn("patch-in-python_version", codes(run(["a; python_version < '3.11.2'"])))

    def test_full_version_without_patch(self):
        self.assertIn("full-version-no-patch", codes(run(["a; python_full_version == '3.11'"])))

    def test_substring_version(self):
        self.assertIn("substring-version", codes(run(["a; '3.1' in python_version"])))

    def test_extra_rules(self):
        self.assertEqual(codes(run(["rich; extra == 'cli'"])), ["extra-outside-extras"])
        self.assertEqual(codes(run(["cupy; extra == 'cuda'"], scope="extra:gpu", extra="gpu")),
                         ["extra-mismatch"])
        self.assertEqual(run(["cupy; extra == 'GPU'"], scope="extra:gpu", extra="gpu"), [])

    def test_coverage_gap_and_overlap(self):
        f = run(["numpy>=1.26; python_version < '3.11'", "numpy>=2; python_version >= '3.12'"])
        self.assertEqual(codes(f), ["coverage-gap"])
        self.assertIn("3.11", f[0].message)
        f = run(["numpy>=1.26; python_version <= '3.11'", "numpy>=2; python_version >= '3.11'"])
        self.assertEqual(codes(f), ["overlap"])

    def test_platform_gap(self):
        f = run(["a; sys_platform == 'linux'", "a; sys_platform == 'win32'"])
        self.assertEqual(codes(f), ["coverage-gap"])
        self.assertIn("macos-arm64", f[0].message)

    def test_unmarked_entry_suppresses_gap(self):
        self.assertEqual(run(["a", "a; sys_platform == 'win32'"]), [])

    def test_parse_error(self):
        self.assertEqual(codes(run(["a; python_version <<< '3'"])), ["parse-error"])

    def test_indeterminate_is_quiet(self):
        self.assertEqual(run(["a; platform_release >= '6'"]), [])


class TestSourcesAndCli(unittest.TestCase):
    def make(self, files):
        d = tempfile.mkdtemp()
        for name, text in files.items():
            p = os.path.join(d, name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(textwrap.dedent(text))
        return d

    def test_split_url_requirement(self):
        n, s, m = split_req("pkg @ https://x.org/a.whl ; python_version < '3.12'")
        self.assertEqual((n, m), ("pkg", "python_version < '3.12'"))

    def test_collect_all_sources(self):
        d = self.make({
            "pyproject.toml": """
                [project]
                name = "p"
                requires-python = ">=3.11"
                dependencies = ["a; python_version < '3.11'"]
                [project.optional-dependencies]
                cli = ["b; extra == 'cli'"]
            """,
            "setup.cfg": "[options]\ninstall_requires =\n    c; os_name == 'nt'\n",
            "requirements.txt": "-r more/base.txt\nd==1 ; sys_platform=='linux'  # comment\n",
            "more/base.txt": "e; python_version >= '3.0'\n",
        })
        reqs, rp, _ = collect(d)
        self.assertEqual(rp, ">=3.11")
        self.assertEqual(sorted(r.name for r in reqs), ["a", "b", "c", "d", "e"])

    def test_cli_json_and_exit(self):
        d = self.make({"pyproject.toml": """
            [project]
            name = "p"
            requires-python = ">=3.12"
            dependencies = ["tomli; python_version < '3.11'"]
        """})
        out = subprocess.run([sys.executable, "-m", "markerdead", d, "--format", "json"],
                             capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(out.returncode, 1)
        data = json.loads(out.stdout)
        self.assertEqual(data["findings"][0]["code"], "never-true")
        self.assertEqual(main([d, "--fail-on", "never", "--format", "json"]), 0)

    def test_cli_platform_filter(self):
        d = self.make({"requirements.txt": "a; sys_platform != 'win32'\n"})
        args = ["--python", "3.12", "--fail-on", "info", "--format", "json"]
        self.assertEqual(main([d, "--platforms", "linux,macos"] + args), 1)
        self.assertEqual(main([d, "--platforms", "linux,windows"] + args), 0)

    def test_demo_example(self):
        out = subprocess.run([sys.executable, "-m", "markerdead", "examples/demo", "--format", "json"],
                             capture_output=True, text=True, cwd=ROOT)
        found = {f["code"] for f in json.loads(out.stdout)["findings"]}
        for c in ("never-true", "unknown-value", "coverage-gap", "extra-mismatch", "legacy-variable"):
            self.assertIn(c, found)


if __name__ == "__main__":
    unittest.main()
