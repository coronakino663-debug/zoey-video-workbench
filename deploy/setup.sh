#!/bin/bash
# Installation orchestration only. Never patch the application's Python or JS.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ "${1:-}" == '--plan' ]]; then
  cat "$ROOT/deploy/PLAN.txt"
  exit 0
fi
if [[ "${1:-}" != '' && "${1:-}" != '--no-start' ]]; then
  echo '用法：./setup.command [--plan | --no-start]'; exit 2
fi
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo '此版本要求 Apple Silicon Mac 原生终端；不支持 Intel 或 Rosetta 终端。'; exit 2
fi
MAJOR="$(/usr/bin/sw_vers -productVersion | cut -d. -f1)"
if (( MAJOR < 14 )); then echo '需要 macOS 14 或更新版本。'; exit 2; fi
if [[ -f "$ROOT/data/workbench.sqlite3" && ! -f "$ROOT/.deploy/managed.json" ]]; then
  echo '检测到原有工作台：为保护环境，禁止在此目录自动安装。请克隆到新目录。'; exit 2
fi
if [[ -d "$ROOT/.venv-asr" && ! -f "$ROOT/.deploy/managed.json" ]]; then
  echo '检测到未由本安装器创建的 Python 环境，请在全新克隆目录部署。'; exit 2
fi
FREE_KIB="$(df -Pk "$ROOT" | awk 'NR==2 {print $4}')"
if [[ ! -f "$ROOT/.deploy/managed.json" && "$FREE_KIB" -lt 20971520 ]]; then
  echo '首次安装请至少预留 20 GiB 磁盘；不会自动清理你的文件。'; exit 2
fi
mkdir -p "$ROOT/.deploy"
if ! mkdir "$ROOT/.deploy/install.lock" 2>/dev/null; then
  echo '此目录已有安装锁。请确认没有安装进程后再移除 .deploy/install.lock。'; exit 2
fi
BREW_TEMP=''
trap 'rmdir "$ROOT/.deploy/install.lock" 2>/dev/null || true; [[ -z "$BREW_TEMP" ]] || rm -f "$BREW_TEMP"' EXIT
if [[ -f "$ROOT/.deploy/workbench.pid.json" ]]; then
  echo '此目录曾启动后台服务。请先确认服务已退出，再移除 .deploy/workbench.pid.json 后安装。'; exit 2
fi
if ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
  echo '需要 Apple Command Line Tools。正在打开系统安装窗口，完成后重新运行本命令。'
  /usr/bin/xcode-select --install || true
  exit 2
fi
if ! command -v brew >/dev/null 2>&1; then
  source "$ROOT/deploy/bootstrap.lock.env"
  BREW_TEMP="$(mktemp -t zoey-homebrew)"
  curl --fail --location --proto '=https' --tlsv1.2 "$HOMEBREW_INSTALL_URL" -o "$BREW_TEMP"
  ACTUAL="$(shasum -a 256 "$BREW_TEMP" | cut -d' ' -f1)"
  if [[ "$ACTUAL" != "$HOMEBREW_INSTALL_SHA256" ]]; then echo 'Homebrew 安装脚本校验失败'; exit 2; fi
  echo '准备安装官方 Homebrew；若需要系统权限，请由电脑所有者在终端授权。'
  /bin/bash "$BREW_TEMP"
  if ! command -v brew >/dev/null 2>&1; then echo 'Homebrew 未安装完成，请处理系统提示后重试。'; exit 2; fi
fi
for package in uv ffmpeg; do
  if ! command -v "$package" >/dev/null 2>&1; then brew install "$package"; fi
done
uv python install 3.12.14
mkdir -p "$ROOT/.deploy"
if [[ ! -f "$ROOT/.deploy/managed.json" ]]; then
  printf '%s\n' '{"schema":1,"installer":"zoey-video-workbench"}' > "$ROOT/.deploy/managed.json"
fi
if [[ ! -x "$ROOT/.venv-asr/bin/python" ]]; then
  uv venv --python 3.12.14 "$ROOT/.venv-asr"
fi
uv pip sync --python "$ROOT/.venv-asr/bin/python" "$ROOT/deploy/app.requirements.lock"
"$ROOT/.venv-asr/bin/python" -B "$ROOT/deploy/manage.py" install
"$ROOT/.venv-asr/bin/python" -B "$ROOT/deploy/manage.py" resources
STATUS=0
"$ROOT/.venv-asr/bin/python" -B "$ROOT/deploy/manage.py" doctor || STATUS=$?
if (( STATUS != 0 )); then
  echo '安装步骤已结束，但诊断尚未全部通过。按上方报告处理后重跑，无需删除目录。'
  echo '可单独执行 ./start.command 打开网页；这不表示 03/04 已可完整使用。'
  exit "$STATUS"
fi
if [[ "${1:-}" != '--no-start' ]]; then "$ROOT/start.command"; fi
