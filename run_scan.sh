#!/usr/bin/env bash
# Run one scan on Mac/Linux:  ./run_scan.sh      (extra options are passed through)
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
.venv/bin/python -m scanner "$@"
