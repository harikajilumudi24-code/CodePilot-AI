FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp

RUN groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --create-home sandbox \
    && pip install --no-cache-dir "pytest>=8.3.0,<9.0.0" \
    && mkdir -p /workspace \
    && chown -R sandbox:sandbox /workspace

WORKDIR /workspace
USER 10001:10001
