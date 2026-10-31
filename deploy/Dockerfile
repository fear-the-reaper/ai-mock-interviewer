# syntax=docker/dockerfile:1
# AMI-53: the backend image. Built from backend/ (docker-compose.yml sets the context); only the
# files Dockerfile.dockerignore lets through reach it, so no .env, logs or tests are copied.
# Every dependency installs from a prebuilt wheel (aiortc, av with its bundled FFmpeg, pylibsrtp,
# cryptography), so the image has no compiler; `--no-build` fails the build instead of compiling.

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.8.4 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
# Runtime dependencies only, exactly as locked; the app itself is copied, not installed.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --no-build

FROM python:3.12-slim
RUN useradd --system --user-group --uid 10001 --home-dir /app --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
# The code stays root-owned and read-only for the app user; only the log directory is writable.
# BUGS.md #19: the modes are set here, whatever the clone's umask was (a 600 checkout made the
# code unreadable to the app user and the container restart-looped).
COPY app ./app
RUN chmod -R u=rwX,go=rX /app/app && mkdir -p /app/logs && chown app:app /app/logs
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ENV=production \
    LOG_DIR=/app/logs
USER app
# Fail the build, not the container: the whole app must import as the app user.
RUN ENV=development python -c "import app.main"
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
# One process: an interview's state lives in memory. Only Caddy on this host reaches 127.0.0.1;
# it sets X-Forwarded-For, which uvicorn trusts from 127.0.0.1 alone, so the logs show the
# client's address rather than Caddy's.
CMD ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1", \
     "--timeout-graceful-shutdown", "20", "--no-server-header"]
