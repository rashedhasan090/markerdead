"""Collect requirement strings (with markers) from a Python project."""
from __future__ import annotations

import configparser
import os
import re
import tomllib
from dataclasses import dataclass, field

_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


@dataclass
class Req:
    raw: str
    name: str
    spec: str
    marker: str | None
    file: str
    line: int
    scope: str          # "deps", "extra:<name>", "group:<name>", "req:<file>"
    extra: str = ""     # the extra this requirement lives in (for extra == checks)
    notes: list = field(default_factory=list)


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def split_req(raw: str):
    text = raw.strip()
    marker = None
    # URL requirements need a space before ';' per PEP 508
    if " @ " in text:
        idx = text.find(" ;")
        if idx != -1:
            text, marker = text[:idx], text[idx + 2:]
    elif ";" in text:
        text, marker = text.split(";", 1)
    m = _NAME.match(text)
    name = m.group(1) if m else text.strip()
    spec = text[m.end():].strip() if m else ""
    spec = re.sub(r"^\[[^\]]*\]", "", spec).strip()
    return name, spec, (marker.strip() if marker else None)


def _line_of(lines: list[str], needle: str, start: int = 0) -> int:
    for i in range(start, len(lines)):
        if needle in lines[i]:
            return i + 1
    for i, l in enumerate(lines):
        if needle in l:
            return i + 1
    return 0


def from_pyproject(path: str, rel: str):
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    lines = open(path, encoding="utf-8").read().splitlines()
    project = data.get("project", {})
    requires_python = project.get("requires-python")
    reqs = []

    def add(items, scope, extra=""):
        for raw in items or []:
            if not isinstance(raw, str):
                continue
            n, s, mk = split_req(raw)
            reqs.append(Req(raw, n, s, mk, rel, _line_of(lines, raw), scope, extra))

    add(project.get("dependencies"), "deps")
    for ex, items in (project.get("optional-dependencies") or {}).items():
        add(items, f"extra:{ex}", ex)
    for grp, items in (data.get("dependency-groups") or {}).items():
        add([i for i in items if isinstance(i, str)], f"group:{grp}")
    build = data.get("build-system", {}).get("requires")
    add(build, "build-system")
    return reqs, requires_python


def from_setup_cfg(path: str, rel: str):
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    lines = open(path, encoding="utf-8").read().splitlines()
    reqs, rp = [], None
    if cp.has_section("options"):
        rp = cp.get("options", "python_requires", fallback=None)
        for raw in cp.get("options", "install_requires", fallback="").splitlines():
            raw = raw.strip()
            if raw and not raw.startswith("#"):
                n, s, mk = split_req(raw)
                reqs.append(Req(raw, n, s, mk, rel, _line_of(lines, raw), "deps"))
    if cp.has_section("options.extras_require"):
        for ex, val in cp.items("options.extras_require"):
            for raw in val.splitlines():
                raw = raw.strip()
                if raw and not raw.startswith("#"):
                    n, s, mk = split_req(raw)
                    reqs.append(Req(raw, n, s, mk, rel, _line_of(lines, raw), f"extra:{ex}", ex))
    return reqs, rp


def from_requirements(path: str, rel: str, root: str, seen=None):
    seen = seen if seen is not None else set()
    real = os.path.realpath(path)
    if real in seen or not os.path.isfile(path):
        return []
    seen.add(real)
    reqs = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        buf, start = "", 0
        for i, line in enumerate(fh, 1):
            if not buf:
                start = i
            line = line.rstrip("\n")
            if line.endswith("\\"):
                buf += line[:-1] + " "
                continue
            line = buf + line
            buf = ""
            line = re.sub(r"(^|\s)#.*$", "", line).strip()
            if not line:
                continue
            m = re.match(r"^(-r|--requirement|-c|--constraint)\s*=?\s*(\S+)", line)
            if m:
                sub = os.path.join(os.path.dirname(path), m.group(2))
                subrel = os.path.relpath(sub, root)
                reqs += from_requirements(sub, subrel, root, seen)
                continue
            if line.startswith("-"):
                continue
            line = re.sub(r"\s--hash\S*", "", line)
            n, s, mk = split_req(line)
            reqs.append(Req(line, n, s, mk, rel, start, f"req:{rel}"))
    return reqs


def collect(root: str):
    reqs, requires_python, rp_source = [], None, None
    pp = os.path.join(root, "pyproject.toml")
    if os.path.isfile(pp):
        r, rp = from_pyproject(pp, "pyproject.toml")
        reqs += r
        if rp:
            requires_python, rp_source = rp, "pyproject.toml [project].requires-python"
    sc = os.path.join(root, "setup.cfg")
    if os.path.isfile(sc):
        r, rp = from_setup_cfg(sc, "setup.cfg")
        reqs += r
        if rp and not requires_python:
            requires_python, rp_source = rp, "setup.cfg python_requires"
    seen: set = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in
                       ("node_modules", "venv", "env", "__pycache__", "build", "dist", "site-packages")]
        for f in sorted(filenames):
            if re.match(r"^(.*requirements.*|constraints.*)\.(txt|in)$", f):
                full = os.path.join(dirpath, f)
                reqs += from_requirements(full, os.path.relpath(full, root), root, seen)
    return reqs, requires_python, rp_source
