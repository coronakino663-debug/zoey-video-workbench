#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/.venv-asr/bin/python"
[[ -x "$PYTHON" ]] || PYTHON="$(command -v python3 || true)"
if [[ -z "$PYTHON" ]]; then echo '尚未安装 Python，请运行 ./setup.command'; exit 1; fi
exec "$PYTHON" -B "$ROOT/deploy/manage.py" doctor "$@"
