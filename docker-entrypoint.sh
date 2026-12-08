#!/bin/sh
set -eu
mkdir -p /data/workspace /data/home
chown terminal:terminal /data /data/workspace /data/home
# Packages installed from the terminal live on the persistent volume too.
export HOME=/data/home
export PATH="$HOME/.local/bin:$PATH"
export PIP_USER=1
export PORT="${PORT:-8080}"
exec su -m -s /bin/sh terminal -c 'exec python /app/agent/terminal_agent.py --no-browser'
