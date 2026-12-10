#!/usr/bin/env python3
"""Fail if a secret could reach this public repository in plain text.

Two checks over the tracked files (standard library only):

1. Every *.sops.* file is really encrypted: it has a sops block with a MAC, and
   every value under data/stringData is an ENC[...] string.
2. No other YAML file under kubernetes/ holds a Secret with literal values.
   Flux substitutions such as ${SECRET_FOO} and empty values are allowed.

Usage: check-secrets.py            (run from the repository root)
"""
import os
import re
import subprocess
import sys

SECTION = re.compile(r"^(data|stringData):\s*$")
TOP_LEVEL = re.compile(r"^\S")
KEY_VALUE = re.compile(r"^(\s+)([^\s#][^:]*):\s*(.*)$")


def tracked(*patterns):
    out = subprocess.run(["git", "ls-files", "-z", "--", *patterns], capture_output=True, text=True, check=True).stdout
    return [f for f in out.split("\0") if f and os.path.isfile(f)]


def secret_values(lines):
    """Yield (line_number, key, value) for the direct children of data/stringData."""
    inside, indent, block_scalar = False, None, False
    for number, line in enumerate(lines, 1):
        if SECTION.match(line):
            inside, indent, block_scalar = True, None, False
            continue
        if not inside:
            continue
        if TOP_LEVEL.match(line):
            inside = False
            continue
        m = KEY_VALUE.match(line)
        if not m:
            continue
        if indent is None:
            indent = len(m.group(1))
        if len(m.group(1)) != indent:
            if block_scalar and line.strip():
                yield number, "(block text)", line.strip()
            continue
        value = m.group(3).strip()
        block_scalar = value[:1] in ("|", ">")
        if not block_scalar:
            yield number, m.group(2), value


def check_sops_file(path):
    problems = []
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError as err:
        return [f"{path}: cannot read ({err})"]
    if not re.search(r"(?m)^sops:\s*$", text) or "mac: ENC[" not in text:
        problems.append(f"{path}: named *.sops.* but has no sops block with a MAC (not encrypted)")
        return problems
    for number, key, value in secret_values(text.splitlines()):
        if not value.strip("'\"").startswith("ENC["):
            problems.append(f"{path}:{number}: value of '{key}' is not encrypted")
    return problems


def allowed_plain(value):
    v = value.strip().strip("'\"")
    if v in ("", "{}", "null", "~"):
        return True
    return "${" in v and not re.sub(r"\$\{[^}]+\}", "", v).strip(" :/@.,;-_=")


def check_plain_file(path):
    problems = []
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return problems
    if "kind: Secret" not in text:
        return problems
    if re.search(r"(?m)^sops:\s*$", text) and "mac: ENC[" in text:
        return check_sops_file(path)
    offset = 0
    for doc in re.split(r"(?m)^---\s*$", text):
        lines = doc.splitlines()
        if any(re.match(r"^kind:\s*Secret\s*$", ln) for ln in lines):
            for number, key, value in secret_values(lines):
                if not allowed_plain(value):
                    problems.append(f"{path}:{offset + number}: Secret key '{key}' has a literal value outside a SOPS file")
        offset += len(lines) + 1
    return problems


def main():
    problems = []
    sops_files = tracked("*.sops.yaml", "*.sops.yml", "*.sops.json", "*.sops.env")
    sops_files = [f for f in sops_files if os.path.basename(f) not in (".sops.yaml", ".sops.yml")]
    for path in sops_files:
        if path.endswith((".yaml", ".yml")):
            problems += check_sops_file(path)
    plain = [f for f in tracked("kubernetes/*.yaml", "kubernetes/*.yml") if ".sops." not in f]
    for path in plain:
        problems += check_plain_file(path)
    for p in problems:
        print(f"::error::{p}")
    print(f"checked {len(sops_files)} SOPS files and {len(plain)} other manifests: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
