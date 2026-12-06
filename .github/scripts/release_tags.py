#!/usr/bin/env python3
"""Pick the extra image tags a version tag build publishes.

Every build publishes the tags docker/metadata-action derives from the ref
(`pr-<n>`, `main`, `latest`, the git tag's own name `vX.Y.Z`, ...). A version
tag adds:

- `X.Y.Z` (or `X.Y.Z-rc.N` for a release candidate), the version without `v`;
- `X.Y`, if this is the highest final release of the X.Y line;
- `stable`, if this is the highest final release of all.

Release candidates never move `X.Y` or `stable`. A backport release such as
v2.0.4, cut after v2.1.0, moves `2.0` but not `stable`.

Usage:

    git ls-remote --tags origin 'v*' | release_tags.py refs/tags/v2.1.0

reads the existing tags from stdin (bare names, `refs/tags/<name>` or
`git ls-remote` lines) and prints one docker/metadata-action rule per tag, for
example `type=raw,value=stable`. A ref that is not a version tag prints
nothing.
"""

import re
import sys

VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?$")


def parse(name):
    """Return (major, minor, patch, rc) for a version tag, rc None if final."""
    m = VERSION.match(name)
    if not m:
        return None
    major, minor, patch, rc = m.groups()
    return int(major), int(minor), int(patch), None if rc is None else int(rc)


def tag_name(line):
    """The tag name in a line of `git tag` or `git ls-remote --tags` output."""
    ref = line.split()[-1] if line.split() else ""
    ref = ref.removeprefix("refs/tags/")
    # ls-remote lists an annotated tag twice, the second time peeled.
    return ref.removesuffix("^{}")


def release_tags(ref, existing):
    """The extra image tags for a build of `ref`, given the existing git tags."""
    name = ref.removeprefix("refs/tags/")
    if not ref.startswith("refs/tags/"):
        return []
    version = parse(name)
    if version is None:
        return []
    major, minor, patch, rc = version
    if rc is not None:
        return [f"{major}.{minor}.{patch}-rc.{rc}"]

    finals = {v[:3] for v in map(parse, existing) if v is not None and v[3] is None}
    finals.add(version[:3])
    tags = [f"{major}.{minor}.{patch}"]
    if version[:3] == max(v for v in finals if v[:2] == (major, minor)):
        tags.append(f"{major}.{minor}")
    if version[:3] == max(finals):
        tags.append("stable")
    return tags


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    existing = [tag_name(line) for line in sys.stdin if line.strip()]
    for tag in release_tags(argv[1], existing):
        print(f"type=raw,value={tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
