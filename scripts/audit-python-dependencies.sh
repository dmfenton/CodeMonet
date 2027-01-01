#!/usr/bin/env bash
# Managed by dmfenton/platform tools/review-kit: change the canonical file there and sync; never edit this copy.
#
# Audit one uv project's locked dependencies for known vulnerabilities.
#   scripts/audit-python-dependencies.sh <uv project dir> [uv export options, e.g. --no-dev]
# The project itself, its workspace members and Platform's own libraries (git sources, audited
# in Platform) are left out; everything else in the lock is checked against its pinned hashes.
#
# Named skips (owner decision 2026-12-24, chef#598, platform#1135): <project>/pip-audit-skips.txt
# may list advisories, one per line as `<advisory id> <reason>` (`#` starts a comment). A listed
# advisory is skipped only while pip-audit reports no fixed version for it in any locked package
# (platform#1179); once a fix ships it blocks again by itself. Unlisted advisories, and listed
# ones with a fix, always block. Every skip is printed.
set -euo pipefail

if [ "$#" -lt 1 ] || [ ! -f "$1/uv.lock" ]; then
  echo "Usage: $0 <uv project dir with a uv.lock> [uv export options]" >&2
  exit 2
fi
project=$1
shift

audit_requirements=$(mktemp)
trap 'rm -f "$audit_requirements"' EXIT

uv export --project "$project" --frozen --no-emit-workspace \
  --no-emit-package fenton-platform \
  --no-emit-package fenton-communications \
  --no-emit-package fenton-identity-service \
  "$@" --output-file "$audit_requirements" >/dev/null

pip_audit=(uvx --from pip-audit==2.10.1 pip-audit
  --requirement "$audit_requirements"
  --require-hashes
  --disable-pip
  --strict
  --progress-spinner=off)

skips_file="$project/pip-audit-skips.txt"
ignore=()
if [ -f "$skips_file" ]; then
  listed=$(awk -v f="$skips_file" '
    /^[[:space:]]*(#|$)/ { next }
    NF < 2 { printf "audit: %s:%d names %s with no reason\n", f, NR, $1 > "/dev/stderr"; bad = 1; next }
    { print $1 }
    END { exit bad }' "$skips_file") || exit 2
  if [ -n "$listed" ]; then
    # A first pass in JSON learns which listed advisories still have no fixed version. Its exit
    # status is ignored (findings exit 1); the second pass below decides.
    report=$(mktemp)
    trap 'rm -f "$audit_requirements" "$report"' EXIT
    "${pip_audit[@]}" --format json --output "$report" >/dev/null 2>&1 || true
    unfixed=$(LISTED="$listed" python3 - "$report" <<'PY'
import json
import os
import sys

listed = set(os.environ["LISTED"].split())
seen = set()
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        deps = json.load(fh).get("dependencies", [])
except (OSError, ValueError):
    deps = []  # no report: skip nothing, so the second pass blocks as before
# --ignore-vuln drops an id from every package, so an id that also names a finding with a fix
# (the same advisory in a second package) is never passed on (platform#1179).
fixable = {}
for dep in deps:
    for vuln in dep.get("vulns", []):
        if vuln.get("fix_versions"):
            for name in (vuln.get("id"), *vuln.get("aliases", [])):
                fixable[name] = f"{dep['name']} {dep['version']}"
for dep in deps:
    for vuln in dep.get("vulns", []):
        names = {vuln.get("id"), *vuln.get("aliases", [])} & listed
        if not names:
            continue
        name = sorted(names)[0]
        if (name, dep["name"], dep["version"]) in seen:
            continue
        seen.add((name, dep["name"], dep["version"]))
        if vuln.get("fix_versions"):
            print(f"audit: {name} ({dep['name']} {dep['version']}) is listed but now has a fix "
                  f"({', '.join(vuln['fix_versions'])}); it blocks again", file=sys.stderr)
        elif vuln["id"] in fixable:
            print(f"audit: not skipping {name} ({dep['name']} {dep['version']}): it also affects "
                  f"{fixable[vuln['id']]}, which has a fix; update that first", file=sys.stderr)
        else:
            print(f"audit: skipping {name} ({dep['name']} {dep['version']}): no fixed version yet",
                  file=sys.stderr)
            print(vuln["id"])
PY
)
    for id in $unfixed; do ignore+=(--ignore-vuln "$id"); done
  fi
fi

# ${ignore[@]+...}: macOS Bash 3.2 treats an empty array as unbound under set -u.
"${pip_audit[@]}" ${ignore[@]+"${ignore[@]}"}
