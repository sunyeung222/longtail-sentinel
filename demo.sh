#!/usr/bin/env bash
# LongTail Sentinel demo: one live agent cycle + brief + status.
# Needs COINGECKO_API_KEY (or COINGECKO_API_KEY_FILE) in the environment.
set -euo pipefail
cd "$(dirname "$0")"
python3 sentinel.py scan
echo
python3 sentinel.py brief
echo
python3 sentinel.py status
echo
echo "Dashboard: python3 dashboard.py  ->  http://localhost:8765"
