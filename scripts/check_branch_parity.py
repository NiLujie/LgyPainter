"""Read-only check that distribution branches share identical product code/UI."""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REFS = ("main", "codex/desktop-v5.3", "creative-agent")


def shared_tree(ref: str) -> dict[str, str]:
    output = subprocess.check_output(
        ["git", "ls-tree", "-r", ref], cwd=ROOT, text=True)
    result = {}
    for line in output.splitlines():
        metadata, path = line.split("\t", 1)
        if (("/" not in path and (path.endswith(".py") or path.startswith("requirements")))
                or path.startswith(("static/", "creative_skills/", "installer/", "scripts/", "tests/"))
                or path in {"models.md", "config.desktop.example.yaml"}):
            result[path] = metadata
    if not result:
        raise ValueError(f"No shared files found in {ref}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("refs", nargs="*", default=list(DEFAULT_REFS))
    args = parser.parse_args()
    if len(args.refs) < 2:
        parser.error("provide at least two refs")
    baseline = shared_tree(args.refs[0])
    different = False
    for ref in args.refs[1:]:
        candidate = shared_tree(ref)
        mismatches = sorted(path for path in baseline.keys() | candidate.keys()
                            if baseline.get(path) != candidate.get(path))
        if mismatches:
            different = True
            print(f"DIFFERENT: {args.refs[0]} vs {ref}")
            for path in mismatches:
                print(f"  {path}")
        else:
            print(f"MATCH: {args.refs[0]} == {ref} ({len(baseline)} shared files)")
    return int(different)


if __name__ == "__main__":
    raise SystemExit(main())
