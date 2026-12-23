#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3,12), "Python 3.12 or later is required"'
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -c requirements-lock.txt
.venv/bin/python scripts/hooks/install-hooks.py
[ -f .env.providers.json ] || cp model-settings.json .env.providers.json
cd frontend
npx --yes pnpm@11.25.0 install --frozen-lockfile --ignore-scripts
node node_modules/vite/bin/vite.js build
echo 'Setup complete. Run bash scripts/start.sh and open http://127.0.0.1:8765'
