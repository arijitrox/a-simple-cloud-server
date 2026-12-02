#!/bin/bash
# Run refine.py under a GPU temperature guard.
# Any amdgpu junction >= HOT C: kill refine.py (closing its HTTP request stops
# ollama's generation), wait until all cards are < COOL C, then resume.
# refine.py skips posts already in refined/, so a restart loses only the
# post that was in flight. Added after the 2026-12-01 SW CTF poweroff.
cd "$(dirname "$0")" || exit 1
HOT=${HOT:-90}; COOL=${COOL:-70}
LOG=refined/guard.log; mkdir -p refined

maxj() {
  local m=0 t
  for f in /sys/class/drm/card*/device/hwmon/hwmon*/temp2_input; do
    t=$(( $(cat "$f") / 1000 )); [ "$t" -gt "$m" ] && m=$t
  done
  echo "$m"
}

floor_ok() {  # every amdgpu fan must be in manual (floor) mode
  for f in /sys/class/drm/card*/device/hwmon/hwmon*/pwm1_enable; do
    [ "$(cat "$f")" = 1 ] || return 1
  done
}

while :; do
  if ! floor_ok; then
    echo "$(date +%T) fan floor missing; not starting (run: sudo systemctl restart gpu-fan-floor)" >> "$LOG"
    exit 1
  fi
  python3 refine.py >> refined/run.log 2>&1 &
  pid=$!; peak=0
  while kill -0 "$pid" 2>/dev/null; do
    j=$(maxj); [ "$j" -gt "$peak" ] && peak=$j
    if [ "$j" -ge "$HOT" ]; then
      echo "$(date +%T) junction ${j}C >= ${HOT}C: stopping refine" >> "$LOG"
      kill "$pid"; wait "$pid" 2>/dev/null
      until [ "$(maxj)" -lt "$COOL" ]; do sleep 10; done
      echo "$(date +%T) cooled to $(maxj)C: resuming" >> "$LOG"
      continue 2
    fi
    sleep 2
  done
  echo "$(date +%T) refine.py exited; peak junction ${peak}C" >> "$LOG"
  grep -q '^DONE' refined/run.log && break
  sleep 30
done
echo "$(date +%T) all done" >> "$LOG"
