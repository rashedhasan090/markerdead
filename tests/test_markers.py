import itertools
import unittest

from markerdead.envs import PROFILES, build_envs, minors_from_requires_python, parse_python_range
from markerdead.markers import MarkerError, evaluate, parse_marker, specifier_ok, version_cmp


class TestParser(unittest.TestCase):
    def test_precedence_and_binds_tighter(self):
        n = parse_marker("sys_platform == 'win32' or sys_platform == 'linux' and python_version < '3'")
        env = {"sys_platform": "win32", "python_version": "3.12"}
        self.assertTrue(evaluate(n, env))

    def test_parens_and_not_in(self):
        n = parse_marker("(os_name == 'nt') and 'arm' not in platform_machine")
        self.assertTrue(evaluate(n, {"os_name": "nt", "platform_machine": "AMD64"}))
        self.assertFalse(evaluate(n, {"os_name": "nt", "platform_machine": "armv7l"}))

    def test_bad_marker(self):
        with self.assertRaises(MarkerError):
            parse_marker("python_version <")
        with self.assertRaises(MarkerError):
            parse_marker("python_version < '3' and")

    def test_unknown_var_is_indeterminate(self):
        n = parse_marker("platform_release >= '5'")
        self.assertIsNone(evaluate(n, {}))
        n = parse_marker("platform_release >= '5' or python_version >= '3'")
        self.assertTrue(evaluate(n, {"python_version": "3.12"}))


class TestVersions(unittest.TestCase):
    def test_zero_padding(self):
        self.assertTrue(version_cmp("3.10", "==", "3.10.0"))
        self.assertFalse(version_cmp("3.10", "==", "3.10.4"))

    def test_wildcard_and_compatible(self):
        self.assertTrue(version_cmp("3.10.2", "==", "3.10.*"))
        self.assertFalse(version_cmp("3.1", "==", "3.10.*"))
        self.assertTrue(version_cmp("3.12", "~=", "3.10"))
        self.assertFalse(version_cmp("4.0", "~=", "3.10"))

    def test_specifier_set(self):
        self.assertTrue(specifier_ok("3.11.0", ">=3.9,<4,!=3.10.*"))
        self.assertFalse(specifier_ok("3.10.5", ">=3.9,<4,!=3.10.*"))

    def test_requires_python_minors(self):
        self.assertEqual(minors_from_requires_python(">=3.12,<3.14"), ["3.12", "3.13"])
        self.assertIn("3.9", minors_from_requires_python(">=3.9.2"))
        self.assertEqual(parse_python_range("3.9-3.11"), ["3.9", "3.10", "3.11"])


class TestAgainstPackaging(unittest.TestCase):
    """Cross-check the evaluator against packaging's reference implementation when installed."""

    def test_matches_packaging(self):
        try:
            from packaging.markers import Marker
        except ImportError:
            self.skipTest("packaging not installed")
        markers = [
            "python_version < '3.11'", "python_version >= '3.8' and python_version != '3.12'",
            "python_full_version >= '3.10.3'", "sys_platform == 'win32' or platform_machine == 'arm64'",
            "platform_python_implementation == 'PyPy'", "python_version == '3.13.*'",
            "os_name != 'nt' and implementation_name == 'cpython'", "'linux' in sys_platform",
            "python_version ~= '3.10'", "platform_system == 'Darwin' and python_version < '3.12'",
        ]
        envs = build_envs(["3.8", "3.10", "3.12", "3.13"], list(PROFILES))
        for m, (_, _, env) in itertools.product(markers, envs):
            ref_env = dict(env)
            ref_env.setdefault("platform_release", "")
            ref_env.setdefault("platform_version", "")
            expected = Marker(m).evaluate(ref_env)
            self.assertEqual(evaluate(parse_marker(m), env), expected, (m, env))


if __name__ == "__main__":
    unittest.main()
