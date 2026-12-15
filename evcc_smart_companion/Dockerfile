ARG BUILD_FROM=python:3.13-slim-bookworm
FROM --platform=$BUILDPLATFORM node:24-bookworm-slim AS frontend
WORKDIR /build
RUN npm install --global pnpm@11.25.0
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM ${BUILD_FROM}
WORKDIR /opt/companion
LABEL org.opencontainers.image.title="EVCC Smart Companion" org.opencontainers.image.licenses="MIT"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 EVCCSC_DATA=/data UV_PROJECT_ENVIRONMENT=/opt/venv
COPY pyproject.toml uv.lock LICENSE ./
RUN python -m pip install --no-cache-dir uv==0.10.9 \
    && uv sync --frozen --no-dev --no-install-project --no-cache
COPY companion/ companion/
COPY migrations/ migrations/
COPY --from=frontend /build/dist frontend/dist
EXPOSE 8099
CMD ["/opt/venv/bin/python", "-m", "companion"]
