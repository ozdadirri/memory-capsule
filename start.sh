#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

launchctl setenv OLLAMA_HOST 0.0.0.0

source .venv/bin/activate

export PYTHONPATH="$(pwd)"
python capsule/cli.py serve --host 0.0.0.0
