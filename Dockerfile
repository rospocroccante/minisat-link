# One image with the three programs. compose.yaml starts each of them in its own container.
FROM debian:trixie-slim AS flight
RUN apt-get update && apt-get install -y --no-install-recommends cmake g++ make && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY protocol protocol
COPY flight flight
RUN cmake -S flight -B build -DWARNINGS_AS_ERRORS=ON && cmake --build build && ctest --test-dir build --output-on-failure

FROM node:24-trixie-slim AS web
WORKDIR /src
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web .
RUN npm run build

FROM python:3.12-slim-trixie
RUN pip install --no-cache-dir uv==0.13.0
WORKDIR /app
COPY ground/pyproject.toml ground/uv.lock ground/
RUN cd ground && uv sync --locked --no-install-project
COPY ground/groundstation ground/groundstation
COPY link link
COPY --from=flight /src/build/flight flight/build/flight
COPY --from=web /src/dist web/dist
RUN useradd --create-home station && install -d -o station /data
USER station
ENV PATH=/app/ground/.venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app/ground
