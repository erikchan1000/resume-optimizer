FROM mcr.microsoft.com/playwright:v1.58.0-noble

ENV DEBIAN_FRONTEND=noninteractive \
    DISPLAY=:99 \
    SCREEN_WIDTH=1280 \
    SCREEN_HEIGHT=900 \
    SCREEN_DEPTH=24 \
    TZ=America/Los_Angeles

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    novnc \
    openbox \
    socat \
    tzdata \
    websockify \
    x11vnc \
    xvfb \
    && rm -rf /var/lib/apt/lists/* \
    && ARCH="$(dpkg --print-architecture)" \
    && curl -fsSL -o /tmp/google-chrome.deb \
       "https://dl.google.com/linux/direct/google-chrome-stable_current_${ARCH}.deb" \
    && apt-get update \
    && apt-get install -y --no-install-recommends /tmp/google-chrome.deb \
    && rm -f /tmp/google-chrome.deb \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /data/chrome-profile /jobswarm/runs

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

EXPOSE 9223 6080

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
