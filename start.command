#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
if [[ ! -x "$ROOT/.venv-asr/bin/python" ]]; then
  echo '请先运行 ./setup.command'; exit 1
fi
exec "$ROOT/.venv-asr/bin/python" -B "$ROOT/deploy/manage.py" start "$@"
