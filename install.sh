#!/bin/sh
set -eu

base="${AI_CLI_BASE_URL:-https://github.com/TianQian-A/ai-cli/releases/latest/download}"
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/ai"
mkdir -p "$cache_dir"
tmp_dir=$(mktemp -d "$cache_dir/install.XXXXXX")
trap 'rm -rf "$tmp_dir"' EXIT HUP INT TERM
script="$tmp_dir/ai_cli.py"

if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$base/ai_cli.py" -o "$script"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$script" "$base/ai_cli.py"
else
  echo "install-ai-cli: 需要 curl 或 wget" >&2
  exit 1
fi

python=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    python="$candidate"
    break
  fi
done
if [ -z "$python" ]; then
  echo "install-ai-cli: 需要 Python 3.11+" >&2
  exit 1
fi
if ! "$python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "install-ai-cli: 需要 Python 3.11+" >&2
  exit 1
fi

if [ -t 1 ] && ( : < /dev/tty ) 2>/dev/null; then
  "$python" "$script" install < /dev/tty
else
  "$python" "$script" install
fi
