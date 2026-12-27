#!/usr/bin/env bash
set -uo pipefail
# Vite bundles the entry points and copies its publicDir verbatim.
targets=(src vite.config.ts index.html data)
for target in "${targets[@]}"; do
  test -e "$target" || { echo "::error::$target not found — the secret scan had nothing to scan"; exit 1; }
done
# Require UTF-8 text without NULs before applying the identifier patterns.
# Batch paths with find so traversal and validation errors both fail the job.
if ! find "${targets[@]}" ! -type d -exec python3 -I -c '
import hashlib
import sys
from pathlib import Path

# Only the reviewed icon bytes are exempt from text validation.
icon_sha256 = "f135dc1b9d95283096eb62d755ec8190b866f3fcd862badcf3dfd9d38cd9cff3"
for name in sys.argv[1:]:
    path = Path(name)
    if path.is_symlink() or not path.is_file():
        sys.exit(1)
    try:
        data = path.read_bytes()
        if name == "src/favicon.ico" and hashlib.sha256(data).hexdigest() == icon_sha256:
            continue
        if "\0" in data.decode("utf-8"):
            sys.exit(1)
    except (OSError, UnicodeDecodeError):
        sys.exit(1)
' {} +; then
  echo "::error::site inputs must be readable UTF-8 text without NUL bytes"
  exit 1
fi
# Identifier forms (`clientSecret`, `NAVER_*_SECRET`) plus the two header forms the Naver
# APIs use: the gateway's `X-NCP-APIGW-API-KEY` and the Open API's `X-Naver-Client-Secret`,
# which no identifier pattern matches because it is hyphenated. `NAVER_SEARCH_CLIENT_ID`
# is not itself a secret — the docs guard only its paired secret — but the browser key is
# the one Naver identifier allowed here, and the `VITE_`-prefixed variant is caught as a
# substring of the same alternative.
patterns='X-NCP-APIGW-API-KEY|NCP_APIGW|X-Naver-Client-Secret|client_secret|clientSecret|NAVER_[A-Z_]*SECRET|NAVER_SEARCH_CLIENT_ID'
# Exit status is read explicitly: `grep` answers 0 for a match, 1 for a clean scan and 2+
# for a read error it could not complete. Only 1 is a pass — treating 2 as "clean" would
# turn an unreadable file into a silent green.
#
# `|| status=$?` rather than a bare call: GitHub runs this step under `bash -e`, so an
# unguarded `grep` exiting 1 — the clean scan, the case this job wants — would abort the
# step before the status is ever read.
status=0
# Suppress matching lines without grep -q, which can mask read errors.
LC_ALL=C grep -raiE "$patterns" "${targets[@]}" > /dev/null || status=$?
if [ "$status" -eq 0 ]; then
  echo "::error::credential-shaped string found — only the public browser Client ID may appear in the site inputs (AGENTS.md Golden Principle 1)"
  exit 1
elif [ "$status" -ne 1 ]; then
  echo "::error::grep could not complete the scan (exit $status)"
  exit 1
fi
echo "no credential-shaped strings in ${targets[*]}"
