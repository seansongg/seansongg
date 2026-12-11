#!/bin/bash
# Aurum self-check for macOS: double-click in Finder after an update.
# Runs every automatic test offline (no Runway, no Claude, no credits) in about two minutes.
cd "$(dirname "$0")" || exit 1
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt -r requirements-dev.txt
echo "Setup:"; python -m app.setupcheck; echo
if python -m pytest -q tests; then
  echo; echo "All checks passed. Start the studio with start-mac.command."
else
  echo; echo "Some checks failed. Send this window's text to Claude before using the studio."
fi
read -r -p "Press Enter to close."
