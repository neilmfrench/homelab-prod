#!/usr/bin/env python3
"""Compare two `flate build` outputs resource by resource and write a PR comment.

Usage: render-diff.py <cluster> <base.yaml> <head.yaml> <comment.md>

The comment always starts with a hidden marker so the workflow can find and update
it. Exit status is 0 whether or not there are differences.
"""
import difflib
import re
import sys

LIMIT = 60000
NOISE = re.compile(r"^\s*(helm\.sh/chart|app\.kubernetes\.io/version|chart|checksum/[^:\s]+):")


def resources(path):
    """Map (kind, namespace, name) -> lines, for every YAML document in the file."""
    out = {}
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return out
    for doc in re.split(r"(?m)^---\s*$", text):
        lines = [ln for ln in doc.splitlines() if not NOISE.match(ln)]
        if not any(ln.strip() for ln in lines):
            continue
        kind = name = namespace = ""
        in_meta = False
        for ln in lines:
            if ln.startswith("kind:"):
                kind = ln.split(":", 1)[1].strip()
            in_meta = ln.startswith("metadata:") or (in_meta and ln.startswith(" "))
            if in_meta:
                if ln.startswith("  name:") and not name:
                    name = ln.split(":", 1)[1].strip().strip("'\"")
                elif ln.startswith("  namespace:") and not namespace:
                    namespace = ln.split(":", 1)[1].strip().strip("'\"")
        key = (kind, namespace, name)
        while key in out:
            key = (kind, namespace, key[2] + " (duplicate)")
        out[key] = lines
    return out


def label(key):
    kind, namespace, name = key
    return f"{kind} {namespace + '/' if namespace else ''}{name}"


def main():
    if len(sys.argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    cluster, base_path, head_path, out_path = sys.argv[1:]
    base, head = resources(base_path), resources(head_path)
    added = sorted(set(head) - set(base))
    removed = sorted(set(base) - set(head))
    changed = sorted(k for k in set(base) & set(head) if base[k] != head[k])

    marker = f"<!-- render-diff:{cluster} -->"
    if not (added or removed or changed):
        body = f"{marker}\n### `{cluster}`: no change in rendered manifests\n"
        open(out_path, "w", encoding="utf-8").write(body)
        print(f"{cluster}: no rendered changes")
        return 0

    parts = [
        marker,
        f"### `{cluster}`: {len(changed)} changed, {len(added)} added, {len(removed)} removed",
        "",
        "Rendered with placeholder secrets; Secrets and CRDs are not shown.",
        "",
    ]
    sections = []
    for key in removed:
        sections.append(f"- **removed** `{label(key)}`")
    for key in added:
        sections.append(f"- **added** `{label(key)}`")
    if sections:
        sections.append("")
    for key in changed:
        diff = list(difflib.unified_diff(base[key], head[key], "main", "this PR", n=3, lineterm=""))
        plus = sum(1 for d in diff[2:] if d.startswith("+"))
        minus = sum(1 for d in diff[2:] if d.startswith("-"))
        sections.append(
            f"<details><summary><code>{label(key)}</code> (+{plus} −{minus})</summary>\n\n"
            "```diff\n" + "\n".join(diff) + "\n```\n\n</details>"
        )
    body = "\n".join(parts)
    shown = 0
    for section in sections:
        if len(body) + len(section) + 200 > LIMIT:
            body += f"\n\n_{len(sections) - shown} more entries not shown (comment size limit). See the job log._"
            break
        body += "\n" + section
        shown += 1
    open(out_path, "w", encoding="utf-8").write(body + "\n")
    print(f"{cluster}: {len(changed)} changed, {len(added)} added, {len(removed)} removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
