"""The environment space markers are evaluated against."""
from __future__ import annotations

from .markers import specifier_ok

ALL_MINORS = ["2.7"] + [f"3.{i}" for i in range(0, 16)]
DEFAULT_MINORS = [f"3.{i}" for i in range(8, 15)]

PROFILES = {
    "linux-x86_64": dict(sys_platform="linux", platform_system="Linux", os_name="posix",
                         platform_machine="x86_64", implementation_name="cpython",
                         platform_python_implementation="CPython"),
    "linux-aarch64": dict(sys_platform="linux", platform_system="Linux", os_name="posix",
                          platform_machine="aarch64", implementation_name="cpython",
                          platform_python_implementation="CPython"),
    "linux-pypy": dict(sys_platform="linux", platform_system="Linux", os_name="posix",
                       platform_machine="x86_64", implementation_name="pypy",
                       platform_python_implementation="PyPy"),
    "macos-arm64": dict(sys_platform="darwin", platform_system="Darwin", os_name="posix",
                        platform_machine="arm64", implementation_name="cpython",
                        platform_python_implementation="CPython"),
    "macos-x86_64": dict(sys_platform="darwin", platform_system="Darwin", os_name="posix",
                         platform_machine="x86_64", implementation_name="cpython",
                         platform_python_implementation="CPython"),
    "windows-amd64": dict(sys_platform="win32", platform_system="Windows", os_name="nt",
                          platform_machine="AMD64", implementation_name="cpython",
                          platform_python_implementation="CPython"),
    "windows-arm64": dict(sys_platform="win32", platform_system="Windows", os_name="nt",
                          platform_machine="ARM64", implementation_name="cpython",
                          platform_python_implementation="CPython"),
    "cygwin": dict(sys_platform="cygwin", platform_system="CYGWIN_NT-10.0", os_name="posix",
                   platform_machine="x86_64", implementation_name="cpython",
                   platform_python_implementation="CPython"),
}

PROFILE_FAMILIES = {
    "linux": ["linux-x86_64", "linux-aarch64", "linux-pypy"],
    "macos": ["macos-arm64", "macos-x86_64"],
    "windows": ["windows-amd64", "windows-arm64"],
    "cygwin": ["cygwin"],
    "pypy": ["linux-pypy"],
}


def minors_from_requires_python(spec: str | None) -> list[str]:
    if not spec:
        return list(DEFAULT_MINORS)
    out = []
    for m in ALL_MINORS:
        if specifier_ok(f"{m}.0", spec) or specifier_ok(f"{m}.99", spec):
            out.append(m)
    return out


def parse_python_range(text: str) -> list[str]:
    """'3.9-3.13' or '3.10,3.12' -> minors."""
    if "-" in text:
        lo, hi = [p.strip() for p in text.split("-", 1)]
        def key(v):
            return tuple(int(x) for x in v.split("."))
        return [m for m in ALL_MINORS if key(lo) <= key(m) <= key(hi)]
    return [p.strip() for p in text.split(",") if p.strip()]


def profiles_for(names: list[str] | None) -> list[str]:
    if not names:
        return list(PROFILES)
    out = []
    for n in names:
        for p in PROFILE_FAMILIES.get(n, [n] if n in PROFILES else []):
            if p not in out:
                out.append(p)
    if not out:
        raise ValueError(f"unknown platform(s): {', '.join(names)}; use {', '.join(list(PROFILE_FAMILIES) + list(PROFILES))}")
    return out


def build_envs(minors: list[str], profiles: list[str], extra: str = "") -> list[tuple[str, str, dict]]:
    envs = []
    for m in minors:
        for patch in ("0", "99"):
            full = f"{m}.{patch}"
            for p in profiles:
                env = dict(PROFILES[p])
                env.update(python_version=m, python_full_version=full,
                           implementation_version=full, extra=extra)
                envs.append((m, p, env))
    return envs
