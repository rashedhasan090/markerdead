"""Turn markers into findings."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, asdict

from .envs import ALL_MINORS, PROFILES, build_envs
from .markers import (LEGACY, VARIABLES, VERSION_VARS, MarkerError, comparisons,
                      evaluate, parse_marker, _norm_extra, Var)
from .sources import Req, norm

SEVERITY = {"error": 3, "warn": 2, "info": 1}

KNOWN_VALUES = {
    "sys_platform": {"linux", "win32", "darwin", "cygwin", "aix", "emscripten", "wasi",
                     "ios", "android", "sunos5", "msys", "zos"},
    "platform_system": {"Linux", "Windows", "Darwin", "Java", "FreeBSD", "OpenBSD", "NetBSD",
                        "SunOS", "AIX", "Emscripten", "iOS", "iPadOS", "Android", "DragonFly"},
    "os_name": {"posix", "nt", "java"},
    "implementation_name": {"cpython", "pypy", "ironpython", "jython", "graalpy", "micropython"},
    "platform_python_implementation": {"CPython", "PyPy", "IronPython", "Jython", "GraalVM"},
}
SUGGEST = {
    "sys_platform": {"windows": "win32", "win": "win32", "win64": "win32", "nt": "win32",
                     "macos": "darwin", "osx": "darwin", "mac": "darwin", "macosx": "darwin",
                     "Darwin": "darwin", "Linux": "linux", "linux2": "linux", "Windows": "win32"},
    "platform_system": {"windows": "Windows", "linux": "Linux", "darwin": "Darwin",
                        "macOS": "Darwin", "MacOS": "Darwin", "macos": "Darwin", "OSX": "Darwin",
                        "osx": "Darwin", "Win32": "Windows", "win32": "Windows"},
    "os_name": {"windows": "nt", "win32": "nt", "linux": "posix", "darwin": "posix",
                "mac": "posix", "unix": "posix"},
    "implementation_name": {"CPython": "cpython", "PyPy": "pypy", "Cpython": "cpython"},
    "platform_python_implementation": {"cpython": "CPython", "pypy": "PyPy", "Cpython": "CPython"},
}
PREFIX_OK = {"sys_platform": ("freebsd", "openbsd", "netbsd")}


@dataclass
class Finding:
    severity: str
    code: str
    file: str
    line: int
    requirement: str
    message: str


def _summarize(cells: set[tuple[str, str]], minors: list[str], profiles: list[str]) -> str:
    """Compact description of a set of (minor, profile) cells."""
    by_minor = defaultdict(set)
    for m, p in cells:
        by_minor[m].add(p)
    full = [m for m in minors if by_minor.get(m) == set(profiles)]
    parts = []
    if full:
        parts.append("Python " + ", ".join(full) + " on every platform")
    by_plats = defaultdict(list)
    for m in minors:
        if m in by_minor and m not in full:
            by_plats[tuple(p for p in profiles if p in by_minor[m])].append(m)
    for plats, ms in by_plats.items():
        parts.append("Python " + ", ".join(ms) + " on " + ", ".join(plats))
    return "; ".join(parts)


def _lint_comparisons(req: Req, node, findings: list):
    typo = False
    for c in comparisons(node):
        var = c.var()
        lit = c.lit()
        if var is None:
            findings.append(Finding("error", "no-variable", req.file, req.line, req.raw,
                                    f"comparison {c.left.value!r} {c.op} {c.right.value!r} compares two literals"))
            continue
        if var in LEGACY:
            findings.append(Finding("error", "legacy-variable", req.file, req.line, req.raw,
                                    f"'{var}' is a pre-PEP 508 name that current packaging/pip reject; use '{LEGACY[var]}'"))
            typo = True
            continue
        if var not in VARIABLES:
            findings.append(Finding("error", "unknown-variable", req.file, req.line, req.raw,
                                    f"'{var}' is not a PEP 508 marker variable"))
            typo = True
            continue
        if lit is None:
            continue
        if var in KNOWN_VALUES and c.op in ("==", "!=", "==="):
            if lit not in KNOWN_VALUES[var] and not lit.startswith(PREFIX_OK.get(var, ("\0",))):
                hint = SUGGEST.get(var, {}).get(lit)
                msg = f"{var} is never {lit!r} on any real interpreter"
                if hint:
                    msg += f"; did you mean {hint!r}?"
                findings.append(Finding("error", "unknown-value", req.file, req.line, req.raw, msg))
                typo = True
        if var == "python_version" and re.match(r"^\d+\.\d+\.\d+", lit):
            exact = c.op in ("==", "===")
            typo = typo or exact
            findings.append(Finding("error" if exact else "warn", "patch-in-python_version", req.file, req.line, req.raw,
                                    (f"python_version is only MAJOR.MINOR, so == {lit!r} never matches; use python_full_version"
                                     if exact else f"python_version is only MAJOR.MINOR, so comparing it to {lit!r} "
                                     f"ignores the patch level; use python_full_version")))
        if var == "python_full_version" and c.op in ("==", "!=") and re.match(r"^\d+\.\d+$", lit):
            findings.append(Finding("warn", "full-version-no-patch", req.file, req.line, req.raw,
                                    f"python_full_version {c.op} {lit!r} only matches {lit}.0, "
                                    f"not later patch releases; use python_version or {lit}.*"))
        if var in VERSION_VARS and not re.match(r"^\d", lit):
            findings.append(Finding("error", "bad-version", req.file, req.line, req.raw,
                                    f"{var} compared to non-version {lit!r}"))
        if var not in VERSION_VARS and var not in ("extra", "platform_release", "platform_version") and c.op in ("<", "<=", ">", ">=", "~="):
            findings.append(Finding("warn", "string-ordering", req.file, req.line, req.raw,
                                    f"{var} {c.op} {lit!r} orders a non-version string"))
        if var in ("python_version", "python_full_version") and c.op == "in" and isinstance(c.right, Var):
            findings.append(Finding("warn", "substring-version", req.file, req.line, req.raw,
                                    f"'{lit}' in {var} is a substring test, so '3.1' also matches 3.10-3.19"))
        if var == "extra":
            ex = _norm_extra(lit)
            if req.scope in ("deps", "build-system") or req.scope.startswith(("req:", "group:")):
                findings.append(Finding("error", "extra-outside-extras", req.file, req.line, req.raw,
                                        f"extra == {lit!r} in {req.scope} is never true; "
                                        f"move it to [project.optional-dependencies].{lit}"))
                typo = True
            elif req.extra and ex != _norm_extra(req.extra):
                findings.append(Finding("warn", "extra-mismatch", req.file, req.line, req.raw,
                                        f"marker tests extra {lit!r} but the requirement lives in extra "
                                        f"{req.extra!r}, so it never installs with this extra"))
                typo = True
    return typo


def analyze(reqs: list[Req], minors: list[str], profiles: list[str]):
    findings: list[Finding] = []
    covered = defaultdict(list)  # (scope, name) -> [(req, truth-set or None)]
    for req in reqs:
        if not req.marker:
            covered[(req.scope, norm(req.name))].append((req, None))
            continue
        try:
            node = parse_marker(req.marker)
        except MarkerError as e:
            findings.append(Finding("error", "parse-error", req.file, req.line, req.raw, str(e)))
            continue
        explained = _lint_comparisons(req, node, findings)
        explained = explained or any(c.var() == "extra" for c in comparisons(node))
        envs = build_envs(minors, profiles, extra=req.extra)
        results = [(m, p, evaluate(node, env)) for m, p, env in envs]
        true_cells = {(m, p) for m, p, r in results if r is True}
        unknown = any(r is None for _, _, r in results)
        covered[(req.scope, norm(req.name))].append((req, true_cells, unknown))
        if unknown or explained:
            continue
        if not true_cells:
            wider = build_envs(ALL_MINORS, list(PROFILES), extra=req.extra)
            outside = sorted({m for m, p, env in wider if evaluate(node, env) is True},
                             key=lambda v: tuple(map(int, v.split("."))))
            if outside:
                findings.append(Finding("error", "never-true", req.file, req.line, req.raw,
                                        f"never installs on a supported Python ({minors[0]}-{minors[-1]}); "
                                        f"it would only match Python {', '.join(outside)}"))
            else:
                findings.append(Finding("error", "never-true", req.file, req.line, req.raw,
                                        "marker is false on every interpreter and platform (contradiction)"))
        elif len(true_cells) == len(minors) * len(profiles):
            findings.append(Finding("info", "always-true", req.file, req.line, req.raw,
                                    "marker is true everywhere this project supports; it is dead weight "
                                    "(often a leftover from dropped Python versions)"))
    # coverage gaps and overlaps among repeated entries
    all_cells = {(m, p) for m in minors for p in profiles}
    for (scope, name), entries in covered.items():
        if len(entries) < 2:
            continue
        if any(e[1] is None for e in entries) or any(len(e) > 2 and e[2] for e in entries):
            continue
        union = set().union(*(e[1] for e in entries))
        first = entries[0][0]
        gap = all_cells - union
        if union and gap:
            findings.append(Finding("warn", "coverage-gap", first.file, first.line, first.name,
                                    f"{first.name} is listed {len(entries)} times in {scope} with markers, "
                                    f"but none match on {_summarize(gap, minors, profiles)}"))
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                a, b = entries[i], entries[j]
                both = a[1] & b[1]
                if both and a[0].spec != b[0].spec:
                    findings.append(Finding("warn", "overlap", b[0].file, b[0].line, b[0].raw,
                                            f"also matched by line {a[0].line} ({a[0].raw!r}) on "
                                            f"{_summarize(both, minors, profiles)}; the resolver must satisfy "
                                            f"both '{a[0].spec or '*'}' and '{b[0].spec or '*'}'"))
    findings.sort(key=lambda f: (-SEVERITY[f.severity], f.file, f.line))
    return findings


def to_dict(f: Finding) -> dict:
    return asdict(f)
