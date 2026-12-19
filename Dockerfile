# Second Shift Augie: one image, two services (see docker-compose.yml).
#
#   augie  (always on)  python presence.py   - status line, inbox, /augie, /music, LAN API
#   voice  (optional)   python -m voice      - /join /leave /play /health (Piper TTS in voice)
#
# Node is here for the Strudel parser that checks /music patterns (validator/) and for the
# Claude Code CLI that writes them. Python deps for both services share one venv.

FROM node:22-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# python3 + venv: both services. ffmpeg, libopus0, libsodium23: the voice helper's audio path.
# curl: health checks. tini: PID 1 so `docker stop` is clean.
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv \
        ffmpeg libopus0 libsodium23 \
        curl ca-certificates tini \
    && rm -rf /var/lib/apt/lists/*

# Claude Code CLI for /music (runs `claude -p` with every tool switched off).
RUN npm install -g @anthropic-ai/claude-code && npm cache clean --force

# Match the host operator's UID/GID (1000 on Max) so mounted files keep their ownership.
# node:22 ships a `node` user at 1000; rename it.
RUN usermod -l augie -d /home/augie -m node && groupmod -n augie node \
    && mkdir -p /home/augie/.claude /data /config /tmp/augie \
    && chown -R augie:augie /home/augie /data /tmp/augie

COPY requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install -r /tmp/requirements.txt
ENV PATH=/opt/venv/bin:$PATH

WORKDIR /app

# Strudel parser for /music (parse only, never runs the code).
COPY validator/package.json validator/package-lock.json ./validator/
RUN cd validator && npm ci --omit=dev && npm cache clean --force

COPY --chown=augie:augie . .

USER augie
ENV HOME=/home/augie \
    AUGIE_CONFIG_DIR=/config \
    AUGIE_DATA_DIR=/data \
    AUGIE_LOG_STDOUT=1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "presence.py"]
