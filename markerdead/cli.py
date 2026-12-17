from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .analyze import SEVERITY, analyze, to_dict
from .envs import minors_from_requires_python, parse_python_range, profiles_for
from .sources import collect


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="markerdead",
        description="Find PEP 508 environment markers that never match, always match, "
                    "or leave gaps, given the Pythons and platforms you actually support.")
    ap.add_argument("root", nargs="?", default=".", help="project root (default: .)")
    ap.add_argument("--python", help="supported Pythons, e.g. 3.9-3.13 (default: from requires-python)")
    ap.add_argument("--platforms", help="comma list: linux,macos,windows,cygwin,pypy or profile names")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--fail-on", choices=["error", "warn", "info", "never"], default="error")
    ap.add_argument("--version", action="version", version=f"markerdead {__version__}")
    a = ap.parse_args(argv)

    reqs, rp, rp_src = collect(a.root)
    minors = parse_python_range(a.python) if a.python else minors_from_requires_python(rp)
    if not minors:
        print(f"markerdead: requires-python {rp!r} matches no known Python", file=sys.stderr)
        return 2
    try:
        profiles = profiles_for(a.platforms.split(",") if a.platforms else None)
    except ValueError as e:
        print(f"markerdead: {e}", file=sys.stderr)
        return 2
    findings = analyze(reqs, minors, profiles)
    marked = sum(1 for r in reqs if r.marker)
    if a.format == "json":
        print(json.dumps({
            "requires_python": rp, "requires_python_source": rp_src,
            "pythons": minors, "platforms": profiles,
            "requirements": len(reqs), "with_markers": marked,
            "findings": [to_dict(f) for f in findings]}, indent=2))
    else:
        src = f"{rp} ({rp_src})" if rp else ("--python" if a.python else "default, no requires-python found")
        print(f"markerdead: {len(reqs)} requirements, {marked} with markers")
        print(f"  pythons {minors[0]}-{minors[-1]} [{src}]; platforms {', '.join(profiles)}")
        for f in findings:
            print(f"{f.file}:{f.line}: {f.severity}: [{f.code}] {f.requirement}\n    {f.message}")
        counts = {s: sum(1 for f in findings if f.severity == s) for s in SEVERITY}
        print(f"{counts['error']} error(s), {counts['warn']} warning(s), {counts['info']} info")
    if a.fail_on == "never":
        return 0
    return 1 if any(SEVERITY[f.severity] >= SEVERITY[a.fail_on] for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
