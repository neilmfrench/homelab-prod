#!/usr/bin/env python3
"""Write placeholder inputs for flate.

CI cannot decrypt SOPS files, so every ${SECRET_*} substitution would be empty and
charts that need a string there would fail to render. This reads only the variable
NAMES from a cluster's cluster-secrets.sops.yaml (names are not encrypted) and writes
a Secret with a harmless placeholder for each one. No real value is read or written.

Usage: flate-supply.py <cluster> <output-file>
"""
import re
import sys
from pathlib import Path

RULES = [
    ({"CIDR"}, "192.0.2.0/24"),
    ({"IP"}, "192.0.2.10"),
    ({"DOMAIN"}, "example.com"),
    ({"EMAIL", "MAIL"}, "ci@example.com"),
    ({"ENDPOINT", "URL", "WEBHOOK"}, "https://example.com"),
    ({"HOST", "DNS", "SERVER", "TARGET"}, "host.example.com"),
    ({"PORT"}, "443"),
    ({"LAT", "LNG"}, "0.0"),
]
DEFAULT = "0123456789abcdef0123456789abcdef"
SKIP = {"CA"}


def placeholder(name: str):
    words = set(name.split("_"))
    if words & SKIP:
        return None
    for keys, value in RULES:
        if words & keys:
            return value
    return DEFAULT


def variable_names(text: str):
    names, inside = [], False
    for line in text.splitlines():
        if re.match(r"^(stringData|data):\s*$", line):
            inside = True
            continue
        if inside and re.match(r"^\S", line):
            inside = False
        if inside:
            m = re.match(r"^\s+([A-Za-z0-9_.-]+):\s", line)
            if m:
                names.append(m.group(1))
    return names


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    cluster, out = sys.argv[1], Path(sys.argv[2])
    src = Path("kubernetes/flux/vars") / cluster / "cluster-secrets.sops.yaml"
    names = variable_names(src.read_text())
    if not names:
        print(f"no variable names found in {src}", file=sys.stderr)
        return 1
    lines = [
        "---",
        "apiVersion: v1",
        "kind: Secret",
        "metadata:",
        "  name: cluster-secrets",
        "  namespace: flux-system",
        "stringData:",
    ]
    skipped = 0
    for n in names:
        value = placeholder(n)
        if value is None:
            skipped += 1
            continue
        lines.append(f'  {n}: "{value}"')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    print(f"{src}: {len(names) - skipped} placeholder variables ({skipped} left undefined) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
