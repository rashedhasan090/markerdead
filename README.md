# markerdead

**Find dependency markers that silently never install, always install, or leave holes.**

Environment markers (`; python_version < "3.11"`, `; sys_platform == "win32"`) decide whether pip installs a
dependency at all. When one is wrong, nothing fails: the package is just quietly skipped, or quietly always
installed. Typical causes:

- `requires-python` moved to `>=3.10`, but `typing_extensions; python_version < "3.8"` is still there and never installs.
- `pywin32; sys_platform == "windows"` (the value is `win32`), so the Windows build never gets pywin32.
- `uvloop; platform_system != "windows"` (the value is `Windows`), so uvloop is also pulled in on Windows.
- `numpy>=1.26; python_version < "3.12"` plus `numpy>=2.1; python_version >= "3.13"`, so Python 3.12 gets no numpy at all.
- `rich; extra == "cli"` placed in base `dependencies`, where `extra` is never set.
- `python_version == "3.10.4"` (python_version is only `3.10`), or legacy `os.name` that current pip rejects.

`markerdead` reads `requires-python` (or `--python`), builds the real environment space (each supported Python minor,
`.0` and late patch, across Linux x86_64/aarch64/PyPy, macOS arm64/x86_64, Windows AMD64/ARM64 and Cygwin), and evaluates
every marker against it with a PEP 508 parser and three-valued logic. Offline, standard library only.

## What is new here

Linters check that marker *syntax* parses. `markerdead` checks marker *meaning* against your declared support matrix:

| code | severity | meaning |
|---|---|---|
| `never-true` | error | false on every supported Python/platform; reports which Pythons it would have matched (stale after a `requires-python` bump) or that it is a contradiction |
| `unknown-value` | error | a value no interpreter reports (`windows`, `macos`, `darwin` for `platform_system`, `CPython` for `implementation_name`), with the right spelling |
| `legacy-variable` / `unknown-variable` | error | `os.name`, `sys.platform`, `python_implementation`, or made-up variables |
| `patch-in-python_version` | error/warn | `python_version` compared to `X.Y.Z` |
| `extra-outside-extras` | error | `extra == "x"` in base deps, requirements files or dependency groups |
| `extra-mismatch` | warn | an optional-dependency group whose marker tests a different extra |
| `coverage-gap` | warn | the same package listed several times with markers, and some supported Python/platform gets none of them |
| `overlap` | warn | two entries for one package both apply on the same environment with different specifiers |
| `full-version-no-patch`, `substring-version`, `string-ordering` | warn | `python_full_version == "3.11"` (only 3.11.0), `"3.1" in python_version` (also 3.10-3.19), `<` on platform strings |
| `always-true` | info | true everywhere you support, so the marker is dead weight |

Markers that depend on things it cannot model (`platform_release`, `platform_version`) are evaluated with
"unknown" and never produce never/always findings.

Sources: `pyproject.toml` (`[project].dependencies`, `optional-dependencies`, `[dependency-groups]`, `build-system.requires`),
`setup.cfg` (`install_requires`, `extras_require`, `python_requires`), and every `*requirements*.txt|.in` / `constraints*.txt`
in the tree, following `-r` / `-c`.

## Install

```bash
pip install git+https://github.com/rashedhasan090/markerdead
# or, without installing
git clone https://github.com/rashedhasan090/markerdead && cd markerdead && python -m markerdead --help
```

Needs Python 3.11+ (uses `tomllib`). No dependencies.

## Run

```bash
markerdead                       # current project
markerdead path/to/project --format json
markerdead --python 3.9-3.13     # override requires-python
markerdead --platforms linux,macos   # only the platforms you ship (linux, macos, windows, cygwin, pypy)
markerdead --fail-on warn        # CI gate: exit 1 on warnings too (default: error; 'never' to only report)
```

Exit codes: 0 clean, 1 findings at or above `--fail-on`, 2 usage error.

## Demo

`examples/demo` is a small project with `requires-python = ">=3.10"`:

```console
$ python -m markerdead examples/demo
markerdead: 14 requirements, 12 with markers
  pythons 3.10-3.15 [>=3.10 (pyproject.toml [project].requires-python)]; platforms linux-x86_64, linux-aarch64, linux-pypy, macos-arm64, macos-x86_64, windows-amd64, windows-arm64, cygwin
pyproject.toml:7: error: [never-true] typing_extensions>=4; python_version < '3.8'
    never installs on a supported Python (3.10-3.15); it would only match Python 2.7, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7
pyproject.toml:9: error: [unknown-value] pywin32>=306; sys_platform == 'windows'
    sys_platform is never 'windows' on any real interpreter; did you mean 'win32'?
pyproject.toml:10: error: [unknown-value] uvloop; platform_system != 'windows'
    platform_system is never 'windows' on any real interpreter; did you mean 'Windows'?
pyproject.toml:13: error: [extra-outside-extras] rich; extra == 'cli'
    extra == 'cli' in deps is never true; move it to [project.optional-dependencies].cli
pyproject.toml:14: error: [patch-in-python_version] backports.zoneinfo; python_version == '3.10.4'
    python_version is only MAJOR.MINOR, so == '3.10.4' never matches; use python_full_version
requirements-dev.txt:2: error: [legacy-variable] colorama; os.name == "nt"
    'os.name' is a pre-PEP 508 name that current packaging/pip reject; use 'os_name'
requirements-dev.txt:3: error: [never-true] pyobjc; sys_platform == "darwin" and sys_platform == "linux"
    marker is false on every interpreter and platform (contradiction)
pyproject.toml:11: warn: [coverage-gap] numpy
    numpy is listed 2 times in deps with markers, but none match on Python 3.12 on every platform
pyproject.toml:19: warn: [extra-mismatch] cupy; extra == 'cuda'
    marker tests extra 'cuda' but the requirement lives in extra 'gpu', so it never installs with this extra
pyproject.toml:8: info: [always-true] importlib-metadata; python_version >= '3.6'
    marker is true everywhere this project supports; it is dead weight (often a leftover from dropped Python versions)
7 error(s), 2 warning(s), 1 info
```

## Tests

```bash
python -m unittest discover -s tests
```

The marker evaluator is cross-checked against `packaging.markers` when `packaging` is installed (the test is skipped otherwise).

## Limits

- Platform profiles are a fixed, common set; exotic platforms (AIX, z/OS, emscripten) are recognised as valid values but not simulated.
- Version comparison covers the PEP 440 forms used in markers (release segments, pre-release tags, `.*`, `~=`), not local versions.
- Poetry/PDM/uv-specific tables outside the standard `[project]` metadata are not read.

## License

MIT
