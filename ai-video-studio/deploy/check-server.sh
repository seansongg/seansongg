#!/usr/bin/env bash
# Does this server have what the studio needs? Run before installing, and send the output to whoever set it up.
set -u
ok=1
say() { printf '%-34s %s\n' "$1" "$2"; }
PYV="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo none)"
case "$PYV" in 3.1[1-9]) say "Python 3.11+" "OK ($PYV)";; *) say "Python 3.11+" "MISSING ($PYV): dnf install python3.12"; ok=0;; esac
if command -v ffmpeg >/dev/null; then say "ffmpeg" "OK"; else say "ffmpeg" "MISSING: not in RHEL's own repositories (EPEL/RPM Fusion or a static build)"; ok=0; fi
if command -v fc-list >/dev/null && fc-list :lang=ko | grep -q .; then say "Korean/Japanese/Chinese fonts" "OK"
else say "Korean/Japanese/Chinese fonts" "MISSING: dnf install google-noto-sans-cjk-ttc-fonts (else Korean text draws as boxes)"; ok=0; fi
for h in api.dev.runwayml.com api.anthropic.com; do
  code="$(curl -s -o /dev/null -m 10 -w '%{http_code}' "https://$h/" || true)"
  if [ "$code" != "000" ]; then say "reach $h" "OK (HTTP $code)"; else say "reach $h" "BLOCKED: allow it on the firewall/proxy"; [ "$h" = api.dev.runwayml.com ] && ok=0; fi
done
DATA="${STUDIO_DATA_DIR:-/srv/aurum/data}"
free="$(df -BG --output=avail "$(dirname "$DATA")" 2>/dev/null | tail -1 | tr -dc 0-9)"
if [ -n "$free" ] && [ "$free" -ge 50 ]; then say "disk free for data" "OK (${free} GB)"; else say "disk free for data" "LOW (${free:-?} GB): 200 GB recommended"; fi
[ "$ok" = 1 ] && echo "Ready." || { echo "Not ready: fix the lines marked MISSING or BLOCKED."; exit 1; }
