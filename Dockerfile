FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 WORKSPACE_DIR=/data/workspace \
    PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
RUN apt-get update && apt-get install -y --no-install-recommends bash curl git nodejs npm build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 terminal \
    && mkdir -p /app /data/workspace && chown -R terminal:terminal /data /app
WORKDIR /app
COPY --chown=terminal:terminal agent/terminal_agent.py /app/agent/terminal_agent.py
COPY --chown=terminal:terminal dist /app/dist
COPY docker-entrypoint.sh /usr/local/bin/terminal-entrypoint
RUN chmod +x /usr/local/bin/terminal-entrypoint
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/terminal-entrypoint"]
