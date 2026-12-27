#!/usr/bin/env bash
# Offline checks: no Docker build, no GPU, no network.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
for s in scripts/*.sh; do bash -n "$s"; done
if command -v shellcheck >/dev/null; then
  shellcheck -S warning scripts/*.sh
else
  echo 'shellcheck not installed; skipped'
fi
python3 -m py_compile tests/*.py
python3 -m unittest discover -s tests -p 'test_static.py' -v
printf 'Offline checks passed; no Docker build or GPU run performed.\n'
