#!/bin/bash
# Minimal HTML/CSS rendering engine (~1,400 lines of Python) for end-to-end oracle verification
# (HTML tokeniser/tree builder, CSS parser/cascade, basic layout, Pillow painting). Uses only
# resources available to the agent container.
set -euo pipefail
mkdir -p /app/submission
cp /solution/submission/render /app/submission/render
chmod 755 /app/submission/render
# smoke test: one public page through the format checker
python3 /app/check_render.py "$(head -n 1 /app/public-tests.txt)"
