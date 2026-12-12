# syntax=docker/dockerfile:1

FROM debian:bookworm-slim AS telegram-bot-api-builder

# Bot API 10.5: the upstream version commit, including its pinned TDLib submodule.
ARG TELEGRAM_BOT_API_COMMIT=5df614c91dab8662cfbb24a501ec89949fdcfebb
ARG CMAKE_BUILD_PARALLEL_LEVEL=2

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        cmake \
        g++ \
        git \
        gperf \
        libssl-dev \
        make \
        zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git clone --filter=blob:none --no-checkout https://github.com/tdlib/telegram-bot-api.git \
    && git -C telegram-bot-api checkout --detach "${TELEGRAM_BOT_API_COMMIT}" \
    && test "$(git -C telegram-bot-api rev-parse HEAD)" = "${TELEGRAM_BOT_API_COMMIT}" \
    && git -C telegram-bot-api submodule update --init --recursive --depth 1 \
    && cmake -S telegram-bot-api -B telegram-bot-api/build \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX=/opt/telegram-bot-api \
    && cmake --build telegram-bot-api/build --target install \
        --parallel "${CMAKE_BUILD_PARALLEL_LEVEL}" \
    && strip /opt/telegram-bot-api/bin/telegram-bot-api

FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        libssl3 \
        libstdc++6 \
        zlib1g \
    && rm -rf /var/lib/apt/lists/*

COPY --from=telegram-bot-api-builder /opt/telegram-bot-api/bin/telegram-bot-api /usr/local/bin/telegram-bot-api

WORKDIR /app
COPY pyproject.toml /app/pyproject.toml
COPY bot /app/bot
RUN python -m pip install --no-cache-dir /app

ENTRYPOINT ["python", "-m", "bot"]
