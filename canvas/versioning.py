"""Small version helpers used for compatibility checks (no external packages needed)."""

import re

_VERSION_RE = re.compile(r"^\d+(\.\d+){0,2}$")
_SPEC_RE = re.compile(r"^(>=|<=|==|>|<)\s*(\d+(?:\.\d+){0,2})$")


def parse(version: str) -> tuple:
    version = str(version).strip()
    if not _VERSION_RE.match(version):
        raise ValueError(f"not a version number: {version!r}")
    parts = [int(p) for p in version.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def satisfies(version: str, spec: str) -> bool:
    """Check a version against a spec such as ">=0.1.0" or ">=0.1, <1.0".

    An empty spec always matches. Raises ValueError for a malformed spec.
    """
    current = parse(version)
    for clause in filter(None, (c.strip() for c in str(spec).split(","))):
        match = _SPEC_RE.match(clause)
        if not match:
            raise ValueError(f"not a version requirement: {clause!r}")
        op, target = match.group(1), parse(match.group(2))
        ok = {
            ">=": current >= target,
            "<=": current <= target,
            "==": current == target,
            ">": current > target,
            "<": current < target,
        }[op]
        if not ok:
            return False
    return True
