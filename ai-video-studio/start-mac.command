#!/bin/bash
# Aurum launcher for macOS: double-click in Finder.
# First run installs what's missing (Homebrew ffmpeg, a Python virtual env); later runs just start.
cd "$(dirname "$0")" || exit 1
set -e
if ! command -v python3 >/dev/null; then echo "Install Python 3 from https://www.python.org/downloads/ and run this again."; read -r; exit 1; fi
if ! command -v ffmpeg >/dev/null; then
  if command -v brew >/dev/null; then brew install ffmpeg
  else echo "Install Homebrew (https://brew.sh) or ffmpeg, then run this again."; read -r; exit 1; fi
fi
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
# captions for YouTube edits (optional): a failed install only turns that one feature off
pip install -q -r requirements-youtube.txt || echo "(Captions for YouTube edits are off: faster-whisper didn't install.)"
KEYFILE="$HOME/.studio-desk-runway-key"
if [ -z "$RUNWAYML_API_SECRET" ] && [ -f "$KEYFILE" ]; then RUNWAYML_API_SECRET="$(cat "$KEYFILE")"; fi
if [ -z "$RUNWAYML_API_SECRET" ]; then
  echo "Paste your Runway API key (starts with key_), or press Enter for offline demo mode:"
  read -rs RUNWAYML_API_SECRET
  if [ -n "$RUNWAYML_API_SECRET" ]; then umask 077; printf '%s' "$RUNWAYML_API_SECRET" > "$KEYFILE"; fi
fi
export RUNWAYML_API_SECRET
( for i in $(seq 60); do curl -s -o /dev/null http://localhost:8000 && break; sleep 1; done; open "http://localhost:8000" ) &
echo "Aurum is running at http://localhost:8000 (close this window to stop)."
exec uvicorn app.main:app --port 8000
