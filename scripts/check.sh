#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
for s in scripts/*.sh; do bash -n "$s"; done
python3 -m unittest discover -s tests -p 'test_static.py' -v
printf 'Offline checks finished; no Docker build/GPU run performed.\n'
