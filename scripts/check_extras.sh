#!/usr/bin/env bash
# Install callm in throwaway venvs with one extra at a time, and check that
# `import callm` works and that the transport of the other extra stays absent.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

check() {
  local extra="$1" expect_httpx="$2"
  uv venv -q --python 3.12 "$WORK/$extra"
  VIRTUAL_ENV="$WORK/$extra" uv pip install -q "$ROOT[$extra]"
  "$WORK/$extra/bin/python" - "$expect_httpx" <<'EOF'
import importlib.util, sys
import callm, callm.transports.opencode  # the core and the stdlib-only CLI transport
has_httpx = importlib.util.find_spec("httpx") is not None
assert has_httpx == (sys.argv[1] == "yes"), f"httpx installed: {has_httpx}"
if has_httpx:
    import callm.transports.openai_compat
print("ok")
EOF
  echo "[$extra] import callm ok"
}

check api yes
check cli no
