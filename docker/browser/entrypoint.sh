#!/usr/bin/env bash
set -euo pipefail

export DISPLAY="${DISPLAY:-:99}"
SCREEN_W="${SCREEN_WIDTH:-1280}"
SCREEN_H="${SCREEN_HEIGHT:-900}"
SCREEN_D="${SCREEN_DEPTH:-24}"
PROFILE_DIR="${CHROME_PROFILE_DIR:-/data/chrome-profile}"

mkdir -p "${PROFILE_DIR}"
rm -f /tmp/.X99-lock /tmp/.X11-unix/X99

# Prefer real Google Chrome: Playwright's bundled Chromium (Chrome/145) is
# escalated to an image challenge by reCAPTCHA Enterprise, while Google Chrome
# passes the invisible gate (token in ~0.3s).
CHROME_BIN=""
for candidate in \
  /opt/google/chrome/google-chrome \
  /usr/bin/google-chrome \
  /ms-playwright/chromium-*/chrome-linux/chrome \
  /ms-playwright/chromium-*/chrome-linux64/chrome \
  /usr/bin/chromium \
  /usr/bin/chromium-browser; do
  if [ -x "${candidate}" ]; then
    CHROME_BIN="${candidate}"
    break
  fi
done

if [ -z "${CHROME_BIN}" ]; then
  echo "ERROR: No Chromium/Chrome binary found in container." >&2
  exit 1
fi

echo "[jobswarm-browser] Using binary: ${CHROME_BIN}"
echo "[jobswarm-browser] Starting Xvfb ${DISPLAY} (${SCREEN_W}x${SCREEN_H}x${SCREEN_D})"
Xvfb "${DISPLAY}" -screen 0 "${SCREEN_W}x${SCREEN_H}x${SCREEN_D}" -ac +extension GLX +render -noreset &
XVFB_PID=$!

for _ in $(seq 1 30); do
  if [ -S /tmp/.X11-unix/X99 ]; then
    break
  fi
  sleep 0.2
done

openbox &
x11vnc -display "${DISPLAY}" -forever -shared -nopw -rfbport 5900 -listen 127.0.0.1 -quiet &
websockify --web /usr/share/novnc 0.0.0.0:6080 127.0.0.1:5900 >/dev/null 2>&1 &

CDP_PORT="${JOBSWARM_CDP_PORT:-9224}"

# Chromium binds --remote-debugging-port=${CDP_PORT} on 127.0.0.1.
# socat exposes 0.0.0.0:9223 -> 127.0.0.1:${CDP_PORT}, and docker-compose maps host 127.0.0.1:${CDP_PORT} -> container 9223.
# This keeps the Host header and advertised ws://127.0.0.1:${CDP_PORT}/... URLs identical on the macOS host.
socat "TCP-LISTEN:9223,bind=0.0.0.0,fork,reuseaddr" "TCP:127.0.0.1:${CDP_PORT}" &

echo "[jobswarm-browser] Launching headful Chromium on ${DISPLAY} (CDP :${CDP_PORT}, noVNC :6080)"
exec "${CHROME_BIN}" \
  --remote-debugging-port="${CDP_PORT}" \
  --user-data-dir="${PROFILE_DIR}" \
  --window-position=0,0 \
  --window-size="${SCREEN_W},${SCREEN_H}" \
  --start-maximized \
  --no-sandbox \
  --disable-dev-shm-usage \
  --no-first-run \
  --no-default-browser-check \
  --disable-background-timer-throttling \
  --disable-backgrounding-occluded-windows \
  --disable-renderer-backgrounding \
  --disable-blink-features=AutomationControlled \
  --lang=en-US \
  about:blank
